# GPU strict-footprint diagnostic: plan (pre-registered)

Written and committed on 2026-11-29, before any GPU data for it was collected. Parent #13, following
the inconclusive simulator screens (#15, #18). Terms follow [`GLOSSARY.md`](../../GLOSSARY.md).

## 1. What this is, and what it is not

- **A development-workload diagnostic on the real runtime.** It asks what strict footprint admission
  does on the pinned llama-server at #18's high-load operating point, and tests #18's proposed
  explanation for strict's losses there.
- **Not a selection and not the Phase 2 evaluation.** #18's `SELECT: INCONCLUSIVE` stands. #16 stays
  blocked, and evaluation seeds and the held-out mix stay unused (`split = "dev"`, enforced).
- **Questions.**
  - **Q1:** At 0.05 tasks/s, does strict admission reduce GPU KV-pool failures (`pool_exhausted`)?
    What happens to the number of agent tasks within SLO?
  - **Q2 (mechanism, #18's post-hoc hypothesis):** do returning requests that queue lose their
    retained context more often and spend longer in prefill?
  - **Q3:** do the GPU's directions agree with the simulator's on the same agent tasks?

## 2. Design (fixed)

- **Arms:** A `request_level_fifo` and B `footprint_fifo` (strict). Both use N = 8 on 8 slots with the
  same `id_slot` pinning, a 16,384-token KV pool and resident caching.
- **Workload:** 0.05 tasks/s Poisson, default mix, 1 s median tool delay (σ 0.5), 200-token tool
  results, `n_predict` exact.
- **Run protocol:**
  - 60 s warm-up, then a 540 s run, measuring agent tasks that arrive in [60, 540) s;
  - drain until every agent task finishes or hits its hard timeout;
  - task SLO 3× and hard timeout 10× the unloaded time on the reference runtime.
  All of this is identical to #18.
- **Seeds:** dev seeds 6, 7, 8, 9 and 10, the first five consecutive seeds of #18's 30. All five are
  used and every pair is shown.
- **Runtime:** the real `llama_server` path. #17's pinned machine-C build: llama-server b11606 under
  `/workspace/artifacts-cu128` and Llama-3.2-3B-Instruct Q4_K_M. The base config is machine B's,
  unchanged.
- **Runs:** `configs/gpu-strict-diagnostic.toml`, 10 sweep runs (dry run verified: exactly 10).
  - Each seed's pair runs back to back.
  - Order alternates A-B, B-A, A-B, B-A, A-B, to balance drift on the pod.
- **Unloaded times:** measured fresh on this pod into the diagnostic's own output directory, and
  shared by both arms through the sweep's unloaded cache.
  - Nothing is reused from #17: its unloaded measurements are for other agent tasks (seeds 1–5 at a
    10 s delay, and Stage C at rate 0.1).
  - Task SLOs therefore come from this pod's own measurements, as the run protocol requires.
- **Simulator counterpart:** `configs/gpu-strict-diagnostic-sim.toml`, #18's own config restricted
  to these 10 runs.
  - **Reproduction:** checked on 2026-11-29. Every record matches #18's archived runs, with floats
    within 1e-9 relative, and #18's scorer gives identical per-run outcomes.
  - **Float noise:** unloaded times differ from #18's by about 1e-13 s. That is virtual-clock
    rounding, which depends on the unloaded cache's history.
  - **What it adds:** the runtime's own `prompt_s`/`decode_s`. It is re-run on the pod after the GPU
    runs.

## 3. Outcomes and reading rules (fixed)

All counts come from #18's fixed scorer (`scripts/phase2_pilot_score.py score_run`). Measured agent
tasks = within SLO + late + failed, where failures are timeout, pool_exhausted or other. SLO-goodput is
tasks within SLO per minute of the 480 s measured window.

- **Per seed:** FIFO and strict counts of tasks within SLO, late, timed out, pool-exhausted and other
  failures. Then the paired strict − FIFO SLO-goodput, beside the same seed's simulator B − A.
- **Q1, pool failures:** strict "reduces GPU pool failures" if two things hold: its total over the 5
  seeds is below FIFO's, and it is ≤ FIFO's in every seed where FIFO had any. By design strict should
  have 0, and any non-zero count is reported as a finding (H1).
- **Q1, within SLO:** strict "lowers" (or "raises") within-SLO tasks at this point on the GPU if at
  least 4 of the 5 pairs have that sign; ties count against. Otherwise the result is "mixed". The mean
  B − A with a t-based 95% CI (4 df, 2.776) is descriptive only: n = 5 has little power, and it decides
  nothing.
- **Q3, directions:** for each seed, the GPU B − A and simulator B − A **agree**, **reverse**, or
  **tie** (either difference exactly 0). The GPU "agrees with the simulator" if at least 4 of the 5
  directions agree; ties are not agreements.
- **Simulator expectation**, frozen from the counterpart:

  | Seed | B − A within SLO | B − A tasks/min |
  |---|---|---|
  | 6 | −17 | −2.125 |
  | 7 | +4 | +0.500 |
  | 8 | +4 | +0.500 |
  | 9 | +6 | +0.750 |
  | 10 | +2 | +0.250 |

  The mean is −0.025 tasks/min. Simulator pool failures are FIFO 44, strict 0.

## 4. Mechanism check (frozen definitions)

- **Returning request:** a successful model request at step ≥ 1 of a measured agent task whose
  previous step succeeded. This is #18's "later steps".
- **Queue wait:** `admitted_s − arrived_s`, the time the request waited in the proxy for admission
  after its tool delay ended.
- **Queued:** queue wait **> 1.0 s**, one median tool delay. The descriptive wait bins are
  (0, 0.1], (0.1, 1], (1, 5] and (5, ∞) s.
- **Cache loss (#18's P3.1):** `n_cached_tokens < previous step's n_prompt_tokens + n_output_tokens − 64`.
  `n_cached_tokens` is llama-server's `timings.cache_n`.
  - A loss is **in place** if the request kept its previous step's slot and no other agent task used
    that slot in between.
  - Otherwise it is **slot reassigned**.
- **Prefill time:** primary is the runtime's own `prompt_s`, llama-server's `timings.prompt_ms`.
  Secondary is the proxy-observed admission-to-first-token time, `first_token_s − admitted_s`.
  - This diagnostic adds `prompt_s`/`decode_s` to `requests.jsonl`, an additive field with no change in
    behaviour: the full test suite passes, and the simulator counterpart reproduces #18.
  - Before it, only the secondary measure was recorded.
- **Predictions**, each reported with every denominator:
  - **M1:** in the strict arm, pooled over seeds, the loss rate of queued returning requests is higher
    than that of not-queued ones.
  - **M2:** in the strict arm, the median `prompt_s` of queued returning requests is higher than that
    of not-queued ones, in at least 4 of the seeds that have both groups.
  - **M3:** strict's per-seed loss rate over returning requests is higher than FIFO's, in at least 4 of
    5 seeds.
  - **M4:** strict's mean returning-request `prompt_s` is higher than FIFO's, in at least 4 of 5 seeds.
  - FIFO at N = 8 on 8 slots never queues for admission, so M1 and M2 are comparisons within strict.
- **Reading rule:** the explanation is "supported on the GPU" if M1, M2 and M3 all hold; "partly
  supported" if some do; "not supported" if none do. M4 is reported beside them.
- **Simulator expectation:**
  - **M1:** 251/290 (87%) of queued requests lost their context, against 12/308 (4%) of not-queued.
  - **M2:** holds in 5 of 5 seeds.
  - **M3:** holds in 5 of 5 seeds. Strict lost 263/598, of which 249 in place and 14 reassigned;
    FIFO lost 0/423.
  - **M4:** holds in 5 of 5 seeds. Strict's mean ranges 0.29–2.08 s, FIFO's is 0.096 s.

## 5. Telemetry gaps (known before the run)

1. **Purges are not recorded.** llama-server does not report when it evicts an idle slot's context,
   so a loss is inferred from `cache_n` at the next step. It cannot be timed: during the tool delay,
   or while queued.
2. **`prompt_s` is wall time inside a continuously batched server.** A prefill that shares the GPU with
   other sequences' decode takes longer than prefill alone, so a longer `prompt_s` mixes uncached
   tokens and concurrent load. Uncached-token medians are reported beside it.
3. **The admission-to-first-token time includes HTTP and in-server waiting** as well as prefill. It
   is secondary only.
4. **#18's archived simulator runs lack `prompt_s`.** This is covered by the re-run counterpart,
   which reproduces #18.
5. **The simulator's `prompt_s`** is uncached tokens × the calibrated 0.00048 s per token, with no
   contention, so its prefill times are a model, not a measurement.
6. Anything the analysis finds missing in the GPU records, such as a returning request without
   `prompt_s`, is listed in its section 5.

## 6. Procedure

- **The pod:** the one that runs #17 (machine C, `0roz45z91n6tux`). A replacement pod needs the
  researcher's approval.
- **Handoff:** #17's launcher runs with `TERMINATE_POD=1`, and would terminate the pod right after
  verifying its archive. A `curl` shim in `/root/.local/bin`, first on the launcher's `PATH`, defers
  that call.
  - It intercepts only `podTerminate`/`podStop`.
  - It records the request in `/workspace/handoff/deferred-shutdown.txt`, without the API key.
  - #17's sweep, checks and backup are untouched.
- **Job:** `scripts/gpu-strict-diagnostic.sh queue`, in tmux session `diag`, run from the diagnostic's
  own clone (`/workspace/diag-gpu/repo`).
- **Launch conditions.** Before the GPU launch the job requires:
  - the same pod ID;
  - #17's launcher has exited;
  - #17's `checks.txt` has no FAIL, and has PASS for Stage C EQUIVALENT, 5/5 Stage C runs, 100/100
    runs, sweep-until-done exit 0 and backup VERIFIED;
  - #17's archive re-verifies here, by SHA-256 and file by file against its manifest;
  - the GPU is released: no llama-server, no compute process, under 1000 MiB used, port 8094 free.
- **If #17 fails:** the job stays queued as BLOCKED, keeps polling, and never launches.
- **Exactly once:**
  - `STATE/started` is created atomically, and the output directory must be new.
  - Failed runs are retried by `sweep-until-done.sh`, with every attempt kept.
  - `resume` continues after a crash of the job itself.
- **After the runs:**
  - the simulator counterpart, #18's scorer and this analysis (`scripts/gpu_strict_diagnostic.py`);
  - then the checks, and an archive in `/workspace/backups` that is read back and verified;
  - then a pull to the desktop, with up to 60 min allowed for it.
- **Shutdown:** #17's setting is then honoured. If #17 requested termination, every diagnostic check
  passed and the archive is verified, the pod is terminated. Otherwise it is left running, as #17's
  own launcher would.
- **Budget:** about 3–4 GPU-hours, 10 runs at about 13 min plus about 1 h of unloaded measurement.
  The estimate is updated from the first completed pair (`STATE/progress.txt`).

## 7. What is reported

A short results note, `docs/research/gpu-strict-diagnostic-results.md`, covering:
- the per-seed tables and the paired B − A beside the simulator;
- the Q1–Q3 readings under the rules above;
- the mechanism table with denominators, and the telemetry gaps;
- every failed or interrupted attempt;
- the pod ID, the archive and its SHA-256, and the replay command.
