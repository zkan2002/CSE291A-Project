# Phase 2 strict-only re-screen: results

Results of the pre-registered pilot in [`phase2-strict-pilot-plan.md`](phase2-strict-pilot-plan.md)
(issue #18, parent #13). It is the follow-up to the inconclusive #15 pilot
([`phase2-pilot-results.md`](phase2-pilot-results.md)). Terms follow [`GLOSSARY.md`](../../GLOSSARY.md).
- **Unchanged since pre-registration:** the configs, scorer and rule.
- **Workloads:** only `split = "dev"` workloads on fresh dev seeds 6–35 were used.

**Result: `SELECT: INCONCLUSIVE`.** Strict footprint admission (B) does not go to the GPU, and the
GPU evaluation (#16) stays blocked. With 30 seeds the pooled B − A estimate is **−0.069
[−0.234, +0.097] tasks/min**: it does not merely miss the CI check, its mean is now below 0. B
fails both checks.
- **At 0.025/s,** B gains +0.188 ± 0.119, which is significant.
- **At 0.05/s,** B *loses* −0.325 ± 0.368. It regresses on 14 of 30 seeds and times out 91 agent
  tasks.

Per the pre-registered stopping rule (plan §7), strict vs FIFO is not re-screened with more seeds.

## 1. Run

- **Command:** `bash scripts/phase2-strict-pilot.sh /c/CSE291A/project/results/phase2-strict-pilot/run1`,
  from a clean worktree.
- **Run directory:** `C:/CSE291A/project/results/phase2-strict-pilot/run1` (gitignored, kept).
  The runner's log is `results/phase2-strict-pilot-run1.log`.
- **Commit (`commit.txt`):** `2a87d2e14dcdc49fdc7eaa0f9d8804ae5dbdbccb`. This is the
  pre-registration commit, which was pushed before the run. No `dirty.txt` was written.
- **Runner exit code: 0.**
  - Gate: 60/60 runs.
  - Primary sweep, `pilot/`: 120/120 runs.
  - Default-timing copy, `pilot-default-timing/`: 120/120 runs.
  - 10 s copy, `pilot-delay10/`: 120/120 runs.
  - No run is missing, and no attempt failed or was interrupted. This is the only invocation.
- **Pressure gate** (`gate.txt`, request-level FIFO alone, calibrated timing, 1 s):

  ```
  GATE rate 0.025: pool failures on 14/30 seeds, 17.4% of tasks -> PASS
  GATE rate 0.05: pool failures on 24/30 seeds, 31.5% of tasks -> PASS
  ```

  The pilot's arm A reproduces these runs: 67/386 and 241/764 pool failures. In #15 the figures
  were 23.2% and 29.4% over seeds 1–5.

## 2. Selection (calibrated timing, 1 s median tool delay)

Verbatim from `score.txt`:

```
budget enforcement (footprint_fifo - request_level_fifo): pooled -0.069 [95% CI -0.234, +0.097] over n=30 seed averages; per rate 0.025/s +0.188, 0.05/s -0.325
  [FAIL] strict: CI of strict - FIFO above 0
  [FAIL] strict: strict - FIFO mean >= 0 at each rate
SELECT: INCONCLUSIVE (hold the GPU run)
```

- **Mean SLO-goodput over the 60 matched runs** (`PRIMARY`): A 1.7542, B 1.6854 tasks/min.
- **Per rate (paired B − A, mean ± 95% CI half-width over 30 seeds):**
  - **0.025/s:** +0.188 ± 0.119. 12 gains, 16 ties, 2 regressions.
  - **0.05/s:** −0.325 ± 0.368. 10 gains, 6 ties, 14 regressions.
- **Spread vs plan:** the SD of the 30 seed averages is 0.443, against the planning SD of 0.32.
  - At that SD, the smallest mean that could have qualified is 2.045 · 0.443 / √30 = 0.165.
  - The observed mean, −0.069, is far from it on the wrong side, so the miss is not a power
    shortfall.
- **Beside #15 (context only, not pooled):**
  - #15 over seeds 1–5 had +0.250 [−0.149, +0.649], +0.325 at 0.025/s and +0.175 at 0.05/s.
  - The 0.025/s gain replicates in sign.
  - The 0.05/s gain does not. Seeds 1–5 had 1 regression in 5 at 0.05/s; seeds 6–35 have 14
    in 30.
  - The two seed sets have the same load: 25.2 and 25.5 agent tasks per seed at 0.05/s.

## 3. Per-seed B − A (primary sweep)

SLO-goodput in tasks/min, paired within a (rate, seed) block.
- **Labels:** `tie` is an exact 0 and `REGRESSION` a negative difference.
- **Last columns:** B's timeouts, mean queueing and `cached_token_fraction` at 0.05/s.

| seed | 0.025/s: A | B | B − A | 0.05/s: A | B | B − A | B timeouts | B queue s | B cached | seed average |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 6 | 1.000 | 1.375 | +0.375 | 2.125 | 0.000 | −2.125 REGRESSION | 5 | 14.10 | 0.082 | −0.8750 |
| 7 | 1.500 | 1.750 | +0.250 | 2.875 | 3.375 | +0.500 | 0 | 0.71 | 0.618 | +0.3750 |
| 8 | 0.750 | 1.250 | +0.500 | 1.250 | 1.750 | +0.500 | 1 | 8.68 | 0.266 | +0.5000 |
| 9 | 1.250 | 1.625 | +0.375 | 2.500 | 3.250 | +0.750 | 0 | 0.23 | 0.756 | +0.5625 |
| 10 | 1.250 | 1.250 | +0.000 tie | 1.500 | 1.750 | +0.250 | 0 | 4.45 | 0.391 | +0.1250 |
| 11 | 0.875 | 1.125 | +0.250 | 2.125 | 1.625 | −0.500 REGRESSION | 1 | 4.66 | 0.453 | −0.1250 |
| 12 | 0.875 | 0.875 | +0.000 tie | 2.625 | 2.625 | +0.000 tie | 0 | 0.00 | 0.859 | +0.0000 |
| 13 | 1.375 | 2.000 | +0.625 | 1.875 | 3.125 | +1.250 | 0 | 1.28 | 0.629 | +0.9375 |
| 14 | 1.375 | 1.375 | +0.000 tie | 2.250 | 2.125 | −0.125 REGRESSION | 0 | 0.96 | 0.687 | −0.0625 |
| 15 | 1.250 | 1.125 | −0.125 REGRESSION | 1.625 | 0.375 | −1.250 REGRESSION | 13 | 22.10 | 0.084 | −0.6875 |
| 16 | 1.750 | 1.750 | +0.000 tie | 2.000 | 1.875 | −0.125 REGRESSION | 1 | 5.95 | 0.298 | −0.0625 |
| 17 | 1.250 | 1.250 | +0.000 tie | 2.000 | 2.250 | +0.250 | 0 | 1.01 | 0.595 | +0.1250 |
| 18 | 1.375 | 1.375 | +0.000 tie | 2.750 | 2.750 | +0.000 tie | 0 | 0.00 | 0.844 | +0.0000 |
| 19 | 1.625 | 1.875 | +0.250 | 1.750 | 0.625 | −1.125 REGRESSION | 8 | 17.04 | 0.082 | −0.4375 |
| 20 | 1.125 | 2.500 | +1.375 | 2.500 | 0.000 | −2.500 REGRESSION | 13 | 28.87 | 0.068 | −0.5625 |
| 21 | 1.375 | 1.375 | +0.000 tie | 2.375 | 1.875 | −0.500 REGRESSION | 1 | 5.92 | 0.402 | −0.2500 |
| 22 | 1.500 | 1.375 | −0.125 REGRESSION | 1.750 | 0.875 | −0.875 REGRESSION | 3 | 10.79 | 0.087 | −0.5000 |
| 23 | 0.625 | 0.625 | +0.000 tie | 1.625 | 1.625 | +0.000 tie | 0 | 0.00 | 0.791 | +0.0000 |
| 24 | 1.000 | 1.000 | +0.000 tie | 2.625 | 2.625 | +0.000 tie | 0 | 0.00 | 0.814 | +0.0000 |
| 25 | 1.250 | 1.750 | +0.500 | 1.875 | 1.125 | −0.750 REGRESSION | 5 | 19.86 | 0.208 | −0.1250 |
| 26 | 1.250 | 1.250 | +0.000 tie | 2.125 | 2.125 | +0.000 tie | 0 | 0.00 | 0.853 | +0.0000 |
| 27 | 0.750 | 1.250 | +0.500 | 1.750 | 0.250 | −1.500 REGRESSION | 12 | 20.47 | 0.048 | −0.5000 |
| 28 | 1.625 | 1.625 | +0.000 tie | 3.000 | 3.000 | +0.000 tie | 0 | 0.00 | 0.836 | +0.0000 |
| 29 | 1.250 | 1.250 | +0.000 tie | 1.625 | 2.125 | +0.500 | 0 | 0.31 | 0.808 | +0.2500 |
| 30 | 1.625 | 1.625 | +0.000 tie | 3.000 | 3.375 | +0.375 | 0 | 0.76 | 0.766 | +0.1875 |
| 31 | 1.375 | 1.375 | +0.000 tie | 2.000 | 1.875 | −0.125 REGRESSION | 2 | 7.03 | 0.319 | −0.0625 |
| 32 | 2.000 | 2.000 | +0.000 tie | 2.625 | 2.875 | +0.250 | 0 | 1.44 | 0.604 | +0.1250 |
| 33 | 1.750 | 2.375 | +0.625 | 3.000 | 0.500 | −2.500 REGRESSION | 13 | 32.05 | 0.060 | −0.9375 |
| 34 | 2.625 | 2.875 | +0.250 | 2.625 | 1.000 | −1.625 REGRESSION | 13 | 21.37 | 0.071 | −0.6875 |
| 35 | 1.250 | 1.250 | +0.000 tie | 1.625 | 2.875 | +1.250 | 0 | 0.17 | 0.805 | +0.6250 |
| mean | 1.329 | 1.517 | +0.188 ± 0.119 | 2.179 | 1.854 | −0.325 ± 0.368 | 91 | 7.67 | 0.473 | **−0.069 [−0.234, +0.097]** |

## 4. Failures, accounting and long tasks (primary sweep)

Totals over the 30 seeds. Every measured agent task is within SLO, late, or failed.

| arm | rate | tasks = within + late + failed | pool failures | timeouts | long tasks completed / arrived | mean queueing s | completion p50 / p95 s |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A `request_level_fifo` | 0.025 | 386 = 319 + 0 + 67 | 67 | 0 | 55 / 99 | 0.00 | 18.3 / 67.5 |
| B `footprint_fifo` | 0.025 | 386 = 364 + 22 + 0 | 0 | 0 | 99 / 99 | 0.68 | 30.3 / 99.3 |
| A `request_level_fifo` | 0.05 | 764 = 523 + 0 + 241 | 241 | 0 | 62 / 194 | 0.00 | 18.4 / 63.6 |
| B `footprint_fifo` | 0.05 | 764 = 445 + 228 + 91 | 0 | 91 | 194 / 194 | 7.67 | 76.4 / 237.9 |

- **What B changes at 0.05/s.** B turns A's 241 pool failures into 0 pool failures, but adds 91
  timeouts and 228 late agent tasks. A has 0 of each. B completes every long agent task (194/194,
  against 62/194), but late.
- **Latency.** The p50 and p95 completion latencies are means over seeds from `agentserve report`
  (`pilot/report/metrics.md`), and cover completed agent tasks only. A's are lower partly because
  its long agent tasks mostly fail and drop out of them.
- **The gate held.** B's in-flight footprint peaked at 16,350 ≤ 16,384 tokens, in every B run of
  all three sweeps. A's reached 22,850, and 30,350 at 10 s.
  - The report's "peak admitted KV tokens" for B (31,272 ± 4,492 at 0.05/s) is in-flight plus
    retained context.
  - Under D1, retained context is deliberately not counted, so that figure is not a gate
    violation.

## 5. Where B loses (exploratory, post hoc; not pre-registered)

At 0.05/s the regressions are not spread evenly. They sit on the busy seeds, where B queues:

| 0.05/s blocks | seeds | mean agent tasks | mean A pool failures | B mean queueing s | B `cached_token_fraction` | B timeouts |
| --- | --- | --- | --- | --- | --- | --- |
| B regresses | 14 | 28.8 | 11.8 | 15.08 | 0.210 | 90 |
| B ties or gains | 16 | 22.6 | 4.8 | 1.19 | 0.702 | 1 |

- **Correlations over 30 blocks:** B − A correlates with B's mean queueing at −0.88, and with
  the block's agent-task count at −0.58.
- **The worst blocks:**
  - seeds 20 and 33: −2.5 each;
  - seed 6: −2.125, where B completes no agent task within SLO.

  In these blocks B's mean queueing is 14–32 s. Its cached fraction is 0.06–0.08, and 82–92% of
  later steps lost their retained context.

**Hypothesis (not tested here): a recompute–queueing feedback loop.** This is the cost of D1 at
its worst.
1. The in-flight-only gate admits requests whose footprint fits, while idle retained context
   still occupies the pool.
2. The runtime then purges that idle context, and the next steps of those agent tasks recompute
   their whole prefix.
3. Recomputation lengthens prefill and keeps each request in flight longer, so the queue at the
   gate grows. Waiting longer while idle makes the next purge more likely.
4. Under calibrated (slower) timing at 0.05/s the loop runs away on the busiest seeds.

In #15 only seed 5 reached this regime, so five seeds understated how often it happens.

## 6. The cost of D1: cached tokens and lost retained context

- **`cached_token_fraction`:** the mean over seeds.
- **Lost:** successful step ≥ 1 model requests whose cached tokens fall short of the previous
  step's prompt + output − 64. It is summed over seeds and given as lost / later steps.

| arm | 1 s, 0.025/s | 1 s, 0.05/s | 10 s, 0.025/s | 10 s, 0.05/s |
| --- | --- | --- | --- | --- |
| A | 0.830; 3/1734 | 0.819; 7/2952 | 0.749; 95/1426 | 0.669; 303/2192 |
| B | 0.749; 260/2055 | 0.473; 1741/3824 | 0.561; 806/2055 | 0.241; 2999/4088 |

At default timing (1 s):
- **0.025/s:** A 0.838 (4/1943); B 0.820 (63/2055).
- **0.05/s:** A 0.835 (10/3361); B 0.698 (742/4091).

**Reading.**
- **At 1 s, 0.05/s:** B loses the retained context of 46% of later steps (1741/3824), against
  33% (211/647) over seeds 1–5 in #15.
- **At 10 s:** it loses 73% (2999/4088).
- **Same direction as #15, larger:** this matches #15 §5 at a larger scale, and it is the cost
  #13 names as the trigger for reconsidering a count of retained context.

## 7. Sensitivity copies and sign changes

Neither copy enters the selection. Verbatim from `score.txt`:

```
sensitivity default-timing: primary (this sweep) vs default-timing
  strict - FIFO pooled: primary -0.069, default-timing +0.281  SIGN CHANGE: depends on default-timing
  strict - FIFO 0.025/s: primary +0.188, default-timing +0.100
  strict - FIFO 0.05/s: primary -0.325, default-timing +0.463  SIGN CHANGE: depends on default-timing

sensitivity delay-10s: primary (this sweep) vs delay-10s
  strict - FIFO pooled: primary -0.069, delay-10s +0.667  SIGN CHANGE: depends on delay-10s
  strict - FIFO 0.025/s: primary +0.188, delay-10s +0.525
  strict - FIFO 0.05/s: primary -0.325, delay-10s +0.808  SIGN CHANGE: depends on delay-10s
```

- **SIGN CHANGE, pooled and at 0.05/s: depends on the simulator's timing.**
  - At default (faster) timing, B − A is positive at both rates: +0.100 and +0.463.
  - At 0.05/s it has 0 regressions in 30 and 1 timeout, against 91 at calibrated timing.
- **SIGN CHANGE, pooled and at 0.05/s: depends on the 10 s tool delay.**
  - At 10 s, A loses far more agent tasks to pool failures: 131/386 and 375/764.
  - B − A is +0.525 and +0.808, with 4 regressions in 30 at 0.05/s and 4 timeouts.
  - A likely contributor (not tested): the timeout and SLO are multiples of the unloaded time,
    which includes tool waits. They give more absolute slack at 10 s, so B's queueing turns into
    lateness rather than timeouts.

**Strict at the copies (exploratory, post hoc; not pre-registered).** The same pooled-CI
computation, applied to the copies, puts strict − FIFO above 0 in both:
- default timing: +0.281 [+0.180, +0.382];
- 10 s: +0.667 [+0.519, +0.814].

As in #15, these do not change `SELECT`, which is taken from the primary sweep only.

**Reading.** Whether strict helps depends on the operating point:
- **It helps** where service is fast (default timing) or where FIFO's overflow losses are large
  (10 s).
- **It hurts** at calibrated timing and 0.05/s, the operating point pre-registered as closest to
  machine B, because there the purge–recompute cost compounds into queueing (§5).

#15's hypothesis was that the inconclusive result was "specific to calibrated timing at a 1 s
delay". It is consistent with this, and the effect is stronger than #15 suggested: at that
operating point B is not merely unproven but worse at the higher rate.

## 8. Sanity checks

| check | result |
| --- | --- |
| 0 overtakes for A and B | holds: 0 in all 360 runs of the three sweeps |
| 0 pool failures for B, by construction | holds: 0 in all 180 B runs |
| the gate holds (B in-flight footprint ≤ budget) | holds: max 16,350 ≤ 16,384 in all 180 B runs |
| `tasks = within + late + failed` in every run | holds: the scorer asserts it per run, and all 360 runs scored without an assertion failure |
| no evaluation seed or held-out mix | holds: every config is `split = "dev"`, and the scorer refuses any other split |
| scorer change did not alter #15 | holds: re-scoring #15 run1 reproduces its `score.txt` byte for byte |

## 9. Consequence

- **Status:** **inconclusive.** Strict footprint admission under D1 is not sent to the GPU, and
  #16 stays blocked.
- **Stopping rule:** strict vs FIFO is not re-screened with more seeds (plan §7).
- **What the data point to:** D1's cost. Purged retained context is recomputed, and at calibrated
  timing and 0.05/s that compounds into queueing and timeouts (§5, §6).
- **For the researcher to decide:**
  1. Whether to change D1: count retained context in the gate, perhaps with a TTL, as #13's
     Out of Scope anticipates. That would be a new policy, screened by a new pre-registered pilot.
  2. Whether the calibrated-timing operating point, where B loses, or the copies, where B wins,
     should weigh more for #16. This is a simulator-fidelity question that the simulator cannot
     settle.
