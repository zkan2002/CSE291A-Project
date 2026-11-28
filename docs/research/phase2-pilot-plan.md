# Phase 2 simulator pilot: footprint admission, strict FIFO vs. bounded bypass

Kickoff plan, 2026-11-26. Companion to [`phase2-techniques.md`](phase2-techniques.md)
(primary-source technique comparison). Terms follow [`GLOSSARY.md`](../../GLOSSARY.md).
Status: **designed, gated, not yet run**; arms B and C are not implemented.
- **D1–D5** were settled on 2026-11-26 ([ADR-0005](../adr/0005-footprint-admission-and-bounded-bypass.md)).
- **D6–D9** were settled on 2026-11-27 after the tool-delay sweep
  ([`tool-delay-review.md`](tool-delay-review.md)).
- All are listed in [§8](#8-decisions-d1d5-settled-2026-11-26-d6d9-2026-11-27-after-the-tool-delay-sweep).

## 1. Question

Phase 1 (report §3) chose footprint-based admission: hold a model request when its in-flight
footprint (prompt + `n_predict`), added to that of every model request in flight, would exceed
the memory budget. Gating on the budget creates a new choice that FIFO by slot count never had:
**when the head of the queue cannot fit, may a later, smaller request pass it?**

The pilot separates two effects:

- **Budget enforcement** (B − A): the effect of holding requests that would overflow, with
  queue order fixed at FIFO.
- **Queue order** (C − B): the effect of letting one later request pass a blocked head, with the
  budget rule fixed.

## 2. Pressure check (done): the FIFO control does overflow in the simulator

Request-level FIFO, N = 8 on 8 slots, 16k, resident, 1 s median tool delay, dev seeds 1–5,
Phase 1 run protocol (60 s warm-up, 8-min measured window, drain). Pool failures = agent tasks
failed with `pool_exhausted`, over agent tasks measured. The workloads are identical across rows
(task counts match seed for seed).

| | 0.025 tasks/s: pool failures (seeds hit) | 0.05 tasks/s: pool failures (seeds hit) | timeouts | mean goodput /min (0.025, 0.05) |
| --- | --- | --- | --- | --- |
| Simulator, default timing (0.01 s/output token, 0.0002 s/prompt token) | 4 / 56 = 7% (2/5) | 30 / 126 = 24% (5/5) | 0 | 1.300, 2.400 |
| Simulator, **calibrated** timing (0.017, 0.00048) | 13 / 56 = 23% (3/5) | 37 / 126 = 29% (5/5) | 0 | 1.075, 2.225 |
| Real GPU, machine B (Phase 1 Stage A2) | 12 / 56 = 21% (3/5) | 41 / 126 = 33% (5/5) | 0 | — |

- **Calibration.** Machine B's matched runs have median decode 0.0171 s per output token
  (p90 0.023) and median prefill 0.00048 s per uncached prompt token (requests with more than
  1,000 uncached tokens). The simulator's defaults are 1.7× and 2.4× faster than that. Faster
  service leaves fewer model requests in flight together, so the defaults understate pool
  pressure, most of all at 0.025 tasks/s. The pilot uses the calibrated timing (decision D5).
- **Gate.** `scripts/phase2_pilot_score.py --gate` passes when, at each rate, the control has a
  pool failure on at least 2 of its 5 seeds and loses at least 5% of its agent tasks to pool
  failures. Both timings pass.
- **Determinism.** Rerunning the calibrated check gave byte-identical `tasks.jsonl`,
  `requests.jsonl` and `kv.jsonl` for all 10 runs. One run per (arm, rate, seed) is therefore
  exact, and `runs_per_experiment = 1`.
- **No queueing in the control.** Mean queueing is 0.00 s: at these rates 8 slots never all fill,
  so every goodput loss in A is an overflow abort. Queue order can only matter in B and C, where
  the gate makes requests wait.
- **Few tasks at the low rate.** At 0.025 tasks/s, seeds 1 and 4 have no pool failures. If the
  gate causes no queueing harm there, B − A will be an exact tie on those seeds, and power at
  this rate is low. Ties are kept and counted.

## 3. Arms

All three arms run at concurrency N = 8 on 8 slots, with request-level admission. Each uses
`RequestLevelFifo`'s `id_slot` pinning unchanged: the task's previous slot if free, else a slot
no other task under way was last on, else any free slot. Only the admission test differs.

| Arm | Policy name | Admits the next pending model request (arrival order) when |
| --- | --- | --- |
| **A** (matched control) | `request_level_fifo` | fewer than N in flight |
| **B** (strict footprint) | `footprint_fifo` | fewer than N in flight **and** in-flight footprint + its prompt + `n_predict` ≤ budget; the first request that fails stops the scan |
| **C** (bounded bypass) | `footprint_bypass1` | as B; while the head is blocked by the footprint test, the **first later request in arrival order** that fits may be admitted, **at most once per blocked head**; after that, nothing passes the head until it is admitted |

Facts that bound what the pilot can show:

- **Every model request fits alone.** The largest final context in the default mix is about
  10,600 + 400 tokens, under 16,384, so a blocked head always admits once enough in-flight
  requests finish. B cannot deadlock, and in C the head waits at most until the requests in flight
  plus one bypasser have drained.
- **No pool failures in B or C, by construction, in the simulator.** The simulated pool aborts
  only when the running requests' KV, after every idle slot is purged, exceeds the pool. Running
  KV never exceeds prompt + `n_predict`. So B and C must show 0 pool failures. A nonzero count is
  an implementation bug, not a finding. Whether the gate prevents aborts on llama-server is a GPU
  question (Phase 1 report: "consistency, not prevention").
- **Retained context is not counted** in B or C (decision D1). Idle retained context stays in the
  pool until the runtime purges it to make room. That trades overflow aborts for recomputed
  prefixes, and `cached_token_fraction` measures the cost.
- **Implementation.** B and C are not in `policy.py` yet. They are written test-first before the
  pilot (§7, step 1).

## 4. Design

- **Experimental unit / block.** One (rate, seed) development workload: 2 × 5 = 10 blocks. Every
  arm runs on every block, on identical agent tasks (common random numbers), so comparisons are
  **paired within a block**. The replicate is the seed. Agent tasks within a run are not
  independent replicates, because an overflow abort fails several together, so CIs are never
  taken over tasks.
- **Run-order nuisance: none.** The simulator is deterministic and keeps no state between runs.
  Each sweep run gets a fresh runtime on a virtual clock, so the order of runs within an
  invocation cannot matter.
- **Not a 2×2 factorial, by necessity.** Queue order has no meaning without the budget gate.
  Under A, a request is held only when all N slots are busy, and then every pending request is
  equally blocked, so "A + bypass" ≡ A. The design is a **nested ablation**: B − A
  estimates budget enforcement under FIFO order, and C − B estimates order under the gate. An
  interaction is not estimable, and the report must not claim one.
- **Structural ties.** In a block where C makes no bypass (`overtakes` = 0), C ≡ B exactly. The
  scorer prints overtakes per run and the report gives the number of structural ties beside the
  C − B estimate. A and B must have 0 overtakes, which checks the implementation.
- **Held fixed.** Slot count (8), N (8), workloads (dev mix, dev seeds 1–5), output lengths
  (exact `n_predict`), tool delays (1 s median, σ 0.5), budget (16k), cache policy (resident),
  SLO (3× unloaded time on the reference runtime: 32k, resident, measured once per task and
  shared by all arms via `unloaded-cache/`), hard timeout (10×), simulator timing (calibrated).
- **Sensitivity copies (run every time, never used for selection).** The same 30 runs under one
  changed condition each.
  - **Default timing (D5):** the simulator's default timing instead of the calibrated one.
  - **10 s median tool delay (D6):** calibrated timing.
    - *Why this delay:* the tool-delay sweep (#12, `tool-delay-review.md`) found 0.25 s and 4 s
      indistinguishable from 1 s. At 10 s, the GPU control's pool failures rose from 41 to
      60/126 and long-task completions fell to 3/37.
    - *Simulator fidelity:* the calibrated simulator reproduced that control (53/126, 2/37;
      review §3a).

  A contrast whose sign differs between the primary sweep and a copy is reported as depending on
  that condition.
- **Held out.** Every run uses `split = "dev"`, and the scorer exits on any other split.
  Evaluation seeds and the held-out mix are not touched until the GPU evaluation of the selected
  policy.

## 5. Metrics and accounting

From `scripts/phase2_pilot_score.py` (the scorer; fixed for the pilot and never in an
autoresearch scope):

- **Primary:** mean SLO-goodput (agent tasks completed within their task SLO per minute of the
  8-min window), per arm over its 10 matched runs. Also per rate.
- **Contrasts:** per-seed paired differences vs the control, labelled `tie` / `REGRESSION`,
  each with its mean and t-based 95% CI (n = 5 per rate). The pooled B − A and C − B use the
  five seed averages of the two rates' differences (§6).
- **Secondary, per run:** pool failures, timeouts, other failures; long-task completion
  (`*-long_out-many_steps` classes: completed / arrived); long-task mean wait (admission minus
  arrival, per model request); mean queueing; overtakes.
- **The cost of D1, per run and per delay:**
  - `cached_token_fraction`;
  - **retained context lost**: successful step ≥ 1 model requests whose cached tokens fall
    short of the previous step's prompt + output − 64 (the survey's P3.1 definition, as in
    `tool-delay-review.md`).

  The 1 s sweep and the 10 s copy both report them. On the GPU control the lost share rose from
  0/446 at 1 s to 44/352 at 10 s. The in-flight-only gate admits into memory that the runtime
  must purge, so B may raise it further.
- **Long-task counts, not only rates.** At 10 s only 2–8 of 37 long agent tasks complete per
  arm, so the scorer prints completed / arrived counts. The report must give the counts behind
  every long-task comparison.
- From `agentserve report`: completion-latency p50/p95, which cover completed tasks only.
- **Accounting:** every measured agent task is exactly one of within SLO, late, or failed. The
  scorer asserts `tasks = within + late + failed` per run. It lists missing sweep runs and
  failed or interrupted attempts, and exits 1 if there are any, so a partial comparison is never
  reported as complete.

## 6. Pre-registered selection rule (decided: D4)

The pilot is a screen on development workloads and selects at most one policy for the GPU
evaluation. `scripts/phase2_pilot_score.py --select` applies the rule and prints
`SELECT: <arm>` or `SELECT: INCONCLUSIVE`. `tests/test_phase2_pilot_score.py` tests every branch.

- **Pooled CI.** Within each seed, average the two rates' paired SLO-goodput differences. The
  pooled estimate is the mean and t-based 95% CI (4 degrees of freedom) over those five seed
  averages. Runs are never pooled as n = 10.
- **Order of the tests.**
  1. **Strict footprint (B) qualifies** if the pooled CI of B − A is above 0 and the mean
     B − A is ≥ 0 at each rate.
  2. **Bypass (C) is chosen** only if B qualified and C − B meets all four checks below.
     Otherwise B is kept, and the measured C − B is reported as the reason to keep the simpler
     scheduler.
  3. **If B does not qualify,** neither policy goes to the GPU. The GPU run is held and the pilot
     is reported as inconclusive. Likely causes to examine first: cache loss from purged retained
     context, or queueing.
- **Checks on C − B:**
  - its pooled mean is ≥ δ = 0.125 SLO-met tasks/min (one agent task per 8-min run);
  - its pooled 95% CI is above 0;
  - its mean is ≥ 0 at each rate;
  - long-task completion is preserved at each rate: completed `*-long_out-many_steps` agent
    tasks, summed over the five seeds, are at least as many under C as under B.
- **Incomplete pilot.** If any arm lacks five complete seeds at both rates, selection is refused.
- **Nothing dropped.** Ties, regressions, failed and missing runs are reported in full, whatever
  is selected.
- **Sensitivity (D5, D6).** The same contrasts are recomputed for each copy:
  `--sensitivity default-timing=DIR` and `--sensitivity delay-10s=DIR`.
  - Every pooled or per-rate contrast whose sign differs from the primary sweep is printed as
    `SIGN CHANGE: depends on <label>`, and must be reported that way.
  - Neither copy enters the selection.
  - The 10 s long-task counts are reported, not tested: they are too few for the inequality to
    carry weight.

## 7. Commands

From a clean worktree on a branch off `main`:

1. Implement the two arms test-first (`/mattpocock-skills:tdd`): `FootprintFifo` and
   `FootprintBypass` in `src/agentserve/policy.py`, registered in `build_policy` as
   `footprint_fifo` and `footprint_bypass1`. Tests must cover:
   - never admitting past the budget;
   - B never admitting behind a blocked head;
   - C admitting at most one bypasser per head, the allowance staying spent after the bypasser
     finishes, and the first fitting request in arrival order;
   - pinning identical to `RequestLevelFifo`;
   - B ≡ A whenever nothing is blocked.

   Commit.
2. Benchmark (the whole pilot; a few minutes on the simulator):

   ```sh
   bash scripts/phase2-sim-pilot.sh results/phase2-sim-pilot/run1
   ```

   - **Runs:** the pressure gate, then 30 sweep runs each of:
     - `configs/phase2-sim-pilot.toml` (calibrated timing, 1 s; used for selection);
     - `configs/phase2-sim-pilot-default-timing.toml` (D5);
     - `configs/phase2-sim-pilot-delay10.toml` (D6).
   - **Writes:**
     - `score.txt`: per-seed tables, the `SELECT:` line and both sign checks;
     - `score-default-timing.txt` and `score-delay10.txt`: the full per-seed tables of the
       copies;
     - the `agentserve report`.
   - **Output directory:** it refuses one that already exists.
   Exit 0 means every run completed and was scored; 2 means the gate failed; 1 means some sweep
   run failed or is missing (listed).
3. Optional `/autoresearch` wrapper: [`phase2-autoresearch.json`](phase2-autoresearch.json).
   - **In scope:** only `configs/phase2-sim-arm.txt`, which names the arm whose mean goodput is
     logged.
   - **Experiments:** 0 (baseline) `request_level_fifo`, 1 `footprint_fifo`,
     2 `footprint_bypass1`; `max_experiments = 2`. Seed `session.md`'s Ideas Backlog with exactly
     those two items and no others.
   - **What each experiment runs:** the full three-arm sweep into a fresh directory, so every row
     of `results.tsv` carries the complete comparison in its `score.txt`.
   - **Scorer and policies:** out of scope, so they cannot change during the loop.
   - **Validation:** `pytest`.
   - **Failures:** a crash (failed or missing run) is logged as a `crash` row, not dropped.

   **Keep/discard is not the selection rule:** under autoresearch's strict ">" a tie is logged as
   `discard`. The selection is made by §6 from `score.txt`. Autoresearch adds only a bounded,
   append-only log here, and step 2 alone is sufficient.

**Not in this pilot: the GPU evaluation.** It covers only the selected policy, and runs on held-out
evaluation seeds and mix. A sustained-capacity measurement and the machine equivalence check come
first. Its grid includes the 10 s median tool delay beside 1 s (D6).

**Resident vs offload is closed (D7).** The tool-delay sweep found no detectable difference at
any delay, for either baseline. Every paired goodput CI includes 0, and 3–5 of 5 seeds tie
exactly. Offload used 1.3–3.3 GB more host RAM. Resident is therefore the fixed cache policy
that Phase 2 compares against.

## 8. Decisions (D1–D5 settled 2026-11-26; D6–D9 2026-11-27, after the tool-delay sweep)

| | Decision | Settled |
| --- | --- | --- |
| D1 | What "cannot fit" counts | In-flight model requests only, each reserving prompt + `n_predict`. Idle context is reclaimable by the runtime, and counting it could leave the head waiting on a continuation queued behind it. ([ADR-0005](../adr/0005-footprint-admission-and-bounded-bypass.md)) |
| D2 | What "one bypass per blocked head" counts | One in total; the allowance stays spent when the bypassing request finishes, so a stream of small requests cannot keep passing the same head. The bypass policy is therefore stateful (ADR-0005). |
| D3 | Which later request bypasses | The first later request, in arrival order, that fits. Smallest-first would introduce a second scheduling policy. |
| D4 | Selection rule | §6: strict qualifies on a pooled CI above 0 and no negative rate; bypass also needs ≥ 0.125 tasks/min over strict, the same CI and per-rate checks, and long-task completion preserved at each rate. If neither qualifies, hold the GPU run and treat the pilot as inconclusive. |
| D5 | Simulator timing | Calibrated timing for selection (at 0.025/s the calibrated FIFO control loses 13/56 agent tasks to pool failures, against 12/56 on machine B and 4/56 at default timing). Default timing is a sensitivity check; any sign change is reported as depending on timing. |
| D6 | Tool delay | 1 s for selection, as pre-registered. A 10 s copy of the pilot is a sensitivity check with a sign check. It is the only swept delay that changed outcomes on the GPU, and the calibrated simulator reproduces it. 10 s also joins the GPU evaluation. 0.25 s and 4 s add nothing detectable. D1 still holds at every delay: 0 of 164 GPU aborts had in-flight footprint under budget. |
| D8 | Best fixed N at 10 s | Re-tuned on development workloads, not carried over from 1 s. The rule is Phase 1's (`agentserve.best_n`: rate 0.1, resident, highest mean goodput, ties to the smaller N). It covers both baselines × N {1, 2, 4, 8, 16} × 16k and 32k (`configs/phase2-retune-n-delay10.toml`, 100 runs). It runs on the GPU in parallel with the simulator pilot, because it involves only the FIFO baselines. |
| D9 | GPU evaluation grid | Not cut. Every configuration of the evaluation grid runs with 5 seeds. |
| D7 | Fixed cache policy | Resident. The long-delay resident vs offload comparison is closed as "no detectable difference with 5 seeds" (`tool-delay-review.md` §2.4). |
