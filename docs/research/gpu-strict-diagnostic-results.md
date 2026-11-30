# GPU strict-footprint diagnostic: results

Result of the pre-registered diagnostic in [`gpu-strict-diagnostic-plan.md`](gpu-strict-diagnostic-plan.md)
(parent #13, after #18), run once on 2026-11-29/30. It is a development-workload diagnostic of one
operating point, not a selection: #18's `SELECT: INCONCLUSIVE` stands, #16 stays blocked, and no
evaluation seeds were used (every run `split = "dev"`, checked).

## 1. Run record

- **Pod:** `0roz45z91n6tux` (machine C, RTX 2000 Ada, EUR-IS-1, driver 595.112.07). This is the pod
  that ran #17, using its pinned llama-server b11606 (`/workspace/artifacts-cu128`) and
  Llama-3.2-3B-Instruct Q4_K_M.
- **#17 before launch:**
  - #17 finished at 22:14:21Z with every check PASS: Stage C EQUIVALENT, 5/5 Stage C runs,
    100/100 sweep runs, and its backup VERIFIED.
  - Archive `retune-n-d10-0roz45z91n6tux-20261129T221407Z.tar.gz`, sha256
    `b34b32ed4ae8709f94e4021a5b2430d127de1431cb9cd99c4f40761983c92c3a`. It was re-verified on the pod
    before launch, and pulled and verified on the desktop.
- **Handoff:**
  - #17's `TERMINATE_POD=1` call was caught by the `curl` shim and deferred (record in
    `meta/r17-deferred-shutdown.txt`).
  - The pod was terminated by the diagnostic job at about 02:18Z, after the diagnostic archive was
    verified and pulled.
  - Network volume `9ujewm26uh` keeps both archives.
- **Commits:**
  - Pre-registration `4b5f804`.
  - The runs used `46ed145`. The only changes since the pre-registration are to the gate's #17
    process check: a test hook, and a bug fix (see the last bullet).
- **Sweep:**
  - 23:24:34Z → 02:11:54Z (2 h 47 min). 10/10 runs in the first pass, with no failed or
    interrupted attempts (0 `.partial`).
  - Simulator counterpart 10/10. #18's scorer and the frozen analysis both exit 0.
- **GPU time:** about 2.8 h of diagnostic work, about 6 min of analysis and pull, and **about 70 min idle**.
  - The idle time came from a bug in the queue's "#17 still running" check: an unanchored `pgrep -f`
    also matched the tmux server, which keeps #17's launch command line.
  - It was fixed in `46ed145`. The job had never started, so nothing ran twice.
- **Estimate:** updated from the first pair, at 12.7 min per run plus about 10 min of unloaded
  measurement per seed. The final total, about 3.0 h with the analysis, was inside the 3–4 h budget.
- **Archive:** `gpu-strict-diag-0roz45z91n6tux-20261130T021223Z.tar.gz`, sha256
  **`a6e1ec0a5bddc806678e60377b046cc4c8c5f0e8eabaa019d583a6bae5b6831a`**, 225 files.
  - It is on the volume (`/workspace/backups`) and on the desktop (`results/gpu-strict-diag/`).
  - The pod read it back and checked it file by file against its manifest, and the desktop checked
    it again after the pull.
  - It contains the job log (`meta/job.log`), the frozen `analysis.txt`, #18's scorer output, and
    the #17 gate evidence.
- **Replay:** reproduces `analysis.txt` byte for byte.

  ```sh
  mkdir extracted && tar -xzf gpu-strict-diag-0roz45z91n6tux-20261130T021223Z.tar.gz -C extracted
  python -m uv run python scripts/gpu_strict_diagnostic.py extracted/run1/sweep extracted/run1/sim
  ```

## 2. Outcomes per seed (0.05 tasks/s, 16k, N = 8 on 8 slots, resident, 1 s delay)

Measured agent tasks = within SLO + late + timed out + pool-exhausted (no other failures occurred).

| seed | GPU FIFO within / late / timeout / pool | GPU strict within / late / timeout / pool | GPU B − A tasks/min (within) | sim B − A tasks/min (within) | direction |
|---|---|---|---|---|---|
| 6 | 13 / 0 / 0 / 10 | 0 / 12 / 9 / 2 | −1.625 (−13) | −2.125 (−17) | agree |
| 7 | 22 / 0 / 0 / 6 | 18 / 10 / 0 / 0 | −0.500 (−4) | +0.500 (+4) | **reverse** |
| 8 | 10 / 0 / 0 / 17 | 5 / 14 / 4 / 4 | −0.625 (−5) | +0.500 (+4) | **reverse** |
| 9 | 22 / 0 / 0 / 4 | 21 / 5 / 0 / 0 | −0.125 (−1) | +0.750 (+6) | **reverse** |
| 10 | 12 / 0 / 0 / 10 | 4 / 12 / 6 / 0 | −1.000 (−8) | +0.250 (+2) | **reverse** |
| **total** | **79 / 0 / 0 / 47** of 126 | **48 / 53 / 19 / 6** of 126 | mean **−0.775** [95% CI −1.481, −0.069] | mean −0.025 [−1.499, +1.449] | 1 agree, 4 reverse, 0 ties |

The simulator totals for the same agent tasks are FIFO 82 / 0 / 0 / 44 and strict 81 / 39 / 6 / 0.

## 3. Readings under the pre-registered rules

- **Q1, pool failures: strict reduces them** (47 → 6), and is ≤ FIFO in every seed. It does **not**
  eliminate them on the GPU, although the simulator has 0. That is a finding for H1 (section 5).
- **Q1, within SLO: strict lowers within-SLO agent tasks at this operating point**, in 5 of 5 pairs
  (79 → 48).
  - The mean B − A is −0.775 tasks/min. Its CI excludes 0, which is descriptive only at n = 5.
  - Strict trades 41 pool failures for 53 late agent tasks and 19 timeouts.
- **Q3: the GPU does not agree with the simulator.** 1 of 5 directions agree and 4 reverse.
  - The simulator predicts strict ≈ FIFO (−0.025). On the GPU, strict is worse on every seed.
  - The gap is almost entirely in the strict arm: within SLO, the simulator has 81 and the GPU 48. In
    the FIFO arm the two agree closely, 82 against 79.
- **Q2: the explanation is supported on the GPU.** M1, M2 and M3 all hold, and M4 holds too.

## 4. Mechanism check (returning requests; queued = admission wait > 1.0 s)

| | GPU strict | sim strict | GPU FIFO | sim FIFO |
|---|---|---|---|---|
| returning requests | 515 | 598 | 406 | 423 |
| queued (> 1 s) | 271 | 290 | 0 | 0 |
| **M1** loss rate, queued vs not queued | **235/271 (87%) vs 9/244 (4%)** | 251/290 (87%) vs 12/308 (4%) | — | — |
| losses, in place / slot reassigned | 228 / 16 | 249 / 14 | 1 / 0 | 0 / 0 |
| **M2** median `prompt_s` queued > not queued | **5 of 5 seeds** (queued 3.3–4.8 s) | 5 of 5 (2.1–2.8 s) | — | — |
| **M3** loss rate strict > FIFO | **5 of 5 seeds** (47% vs 0.2%) | 5 of 5 (44% vs 0%) | | |
| **M4** mean returning `prompt_s` strict > FIFO | **5 of 5 seeds** (0.47–4.99 s vs 0.10–0.17 s) | 5 of 5 (0.29–2.08 s vs 0.096 s) | | |
| mean admission wait, worst seed (s6) | 26.1 s | 13.6 s | 0 s | 0 s |

The descriptive loss rate by wait bin (GPU strict) climbs with the wait:

| Admission wait | Lost / returning |
|---|---|
| (0, 0.1] s | 6/240 (2%) |
| (0.1, 1] s | 3/4 |
| (1, 5] s | 28/40 (70%) |
| > 5 s | 207/231 (90%) |

- **The mechanism has the same shape on both runtimes**: queued returning requests lose their
  context, almost always in place, and then re-prefill thousands of tokens.
- **On the GPU it is stronger.** Lost-context prefill takes about 1.8× the simulator's (median of
  per-seed medians 4.18 s against 2.38 s), and queueing roughly doubles at the busiest seed.
- **Hypothesis, not tested here:** the simulator's prefill cost (0.00048 s per uncached token, fixed,
  calibrated on FIFO runs) underestimates long re-prefills on a continuously batched server. That
  would weaken the purge → recompute → queueing feedback in the simulator, and explain why #15 and
  #18 favoured strict more than the GPU does.

## 5. Post hoc: the 6 GPU pool failures under strict

Exploratory, not pre-registered. The check reads `kv.jsonl` at each failure.

- **All 6 happened with the proxy's in-flight footprint within budget.** The run's maximum was
  16,300 of 16,384 tokens, and the failing requests overflowed at in-flight totals of 11,050–16,300.
- **Idle context was also in the pool.** 8,850–13,850 tokens of retained context sat in idle slots
  at the time.
- **So the gate kept its own contract, but llama-server still overflowed.** This is the first
  under-budget abort seen: #12 found none in 164, all under FIFO.
- **The cause cannot be told from these records** (gap 7 below). It could be idle context not purged
  in time, pool fragmentation, or an accounting difference.

## 6. Telemetry gaps

These are gaps 1–6 of the plan (section 5), all still apply, plus one found here:

7. **The real runtime records no KV occupancy.** `runtime_kv_tokens` is None or 0 in `kv.jsonl` on
   the `llama_server` path. So the server's actual pool use at an abort cannot be compared with the
   proxy's accounting.

The analysis found no returning request without `prompt_s`. Every successful GPU request has it, and
no failed one does.

## 7. What this does and does not support

- **Supported, for this operating point:**
  - On the real runtime, strict footprint admission cuts pool failures but loses within-SLO agent tasks
    on every seed.
  - It does so through the queued-request context-loss and re-prefill loop that #18 hypothesised.
  - The simulator, as calibrated, gets the sign wrong on 4 of 5 seeds.
- **Not supported:** anything about other rates, budgets or delays, held-out workloads, or other
  policies. Five pairs give a diagnostic conclusion at one operating point, not an evaluation.
- **For the researcher to decide:** whether to recalibrate the simulator's prefill model before any
  further simulator screen, and whether to instrument the server's KV occupancy on the real path
  (gap 7) before #16.
