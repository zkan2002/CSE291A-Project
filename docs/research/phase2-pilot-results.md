# Phase 2 simulator pilot: results

Results of the pre-registered pilot in [`phase2-pilot-plan.md`](phase2-pilot-plan.md) §4–§7
(issue #15, parent #13). Terms follow [`GLOSSARY.md`](../../GLOSSARY.md). The configs, scorer and
selection rule were not changed. Only `split = "dev"` workloads (dev seeds 1–5, default mix) were
used.

**Result: `SELECT: INCONCLUSIVE`.** Neither footprint policy goes to the GPU, and the GPU
evaluation stays blocked. Strict footprint admission (B) removed every pool failure. But its
pooled paired 95% CI for SLO-goodput over FIFO includes 0, so it does not qualify under D4.

## 1. Run

- **Command:** `bash scripts/phase2-sim-pilot.sh /c/CSE291A/project/results/phase2-sim-pilot/run1`, from a clean tree.
- **Run directory:** `C:/CSE291A/project/results/phase2-sim-pilot/run1` (gitignored, kept).
- **Commit (`commit.txt`):** `235932d0a72474da5a2cd32a7270230739ae368e`. No `dirty.txt` was written:
  `src`, `configs` and `scripts` had no uncommitted changes.
- **Runner exit code: 0.** The gate passed, and all 90 sweep runs completed and were scored:
  30 of 30 in each of `pilot/`, `pilot-default-timing/` and `pilot-delay10/`. No run was missing,
  and no attempt failed or was interrupted. This is the only invocation; nothing was rerun or patched.
- **Pressure gate** (`pressure/`, request-level FIFO alone, calibrated timing, 1 s):

  ```
  GATE rate 0.025: pool failures on 3/5 seeds, 23.2% of tasks -> PASS
  GATE rate 0.05: pool failures on 5/5 seeds, 29.4% of tasks -> PASS
  ```

  run1 predates `gate.txt`: the runner printed these lines to stdout only, and later runs also
  tee them into `$OUT/gate.txt`. Re-scoring the kept pressure sweep reproduces them exactly
  (stdout only, exit code 0):
  `python -m uv run python scripts/phase2_pilot_score.py C:/CSE291A/project/results/phase2-sim-pilot/run1/pressure --gate`.

  The pool failures are 13/56 and 37/126, the same as plan §2. The pilot's arm A reproduces them
  run for run.

## 2. Selection (calibrated timing, 1 s median tool delay)

Verbatim from `score.txt`:

```
budget enforcement (footprint_fifo - request_level_fifo): pooled +0.250 [95% CI -0.149, +0.649] over n=5 seed averages; per rate 0.025/s +0.325, 0.05/s +0.175
queue order (footprint_bypass1 - footprint_fifo): pooled +0.087 [95% CI -0.053, +0.228] over n=5 seed averages; per rate 0.025/s +0.000, 0.05/s +0.175
  [FAIL] strict: CI of strict - FIFO above 0
  [pass] strict: strict - FIFO mean >= 0 at each rate
  [FAIL] bypass: bypass - strict pooled mean >= 0.125
  [FAIL] bypass: CI of bypass - strict above 0
  [pass] bypass: bypass - strict mean >= 0 at each rate
  [pass] bypass: long-task completions (summed over seeds) under bypass >= strict at each rate
SELECT: INCONCLUSIVE (hold the GPU run)
```

**Why inconclusive.** Strict (B) fails the first check: its pooled CI of B − A,
[−0.149, +0.649] tasks/min, includes 0. The mean gain is positive at both rates (+0.325 and +0.175),
but it is not consistent across seeds:
- seed 4 ties at both rates;
- seed 5 regresses by −0.875 at 0.05/s and pulls its seed average to −0.0625.

Since B does not qualify, bypass (C) cannot be chosen (§6 step 3). C would also have failed on its
own: its pooled gain over B is +0.087, under δ = 0.125, and its CI includes 0.

**What the B − A loss comes from.** The plan names cache loss and queueing as the causes to check
first, and both show up at 0.05 tasks/s.
- **Late instead of failed.** B turns A's 37 pool failures into 0 pool failures (1 timeout, seed
  4), but 29 of its agent tasks finish late, against 0 late in A.
- **Seed 5 at 0.05/s is the extreme case.** B's mean queueing is 4.97 s there, against 0.00 in A,
  and its `cached_token_fraction` is 0.226 against 0.812. 91 of 145 later steps lost their
  retained context, and 14 of 29 agent tasks were late.

Per the plan this is the cost of D1: the in-flight-only gate admits into memory that the runtime
must purge, and the purged prefixes are recomputed.

Mean SLO-goodput over the 10 matched runs (`PRIMARY`): A 1.6500, B 1.9000, C 1.9875 tasks/min.

## 3. Per-seed contrasts (primary sweep)

SLO-goodput in tasks/min. Differences are paired within a (rate, seed) block. `tie` means an exact
0 difference and `REGRESSION` a negative one.

### B − A: budget enforcement (`footprint_fifo` − `request_level_fifo`)

| seed | 0.025/s: A | B | B − A | 0.05/s: A | B | B − A | seed average |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 1.000 | 1.000 | +0.000 tie | 2.125 | 2.375 | +0.250 | +0.125 |
| 2 | 1.000 | 1.625 | +0.625 | 2.875 | 3.500 | +0.625 | +0.625 |
| 3 | 1.000 | 1.250 | +0.250 | 1.625 | 2.500 | +0.875 | +0.5625 |
| 4 | 1.000 | 1.000 | +0.000 tie | 1.750 | 1.750 | +0.000 tie | +0.000 |
| 5 | 1.375 | 2.125 | +0.750 | 2.750 | 1.875 | −0.875 REGRESSION | −0.0625 |
| mean ± 95% CI | 1.075 | 1.400 | +0.325 ± 0.433 | 2.225 | 2.400 | +0.175 ± 0.840 | **+0.250 [−0.149, +0.649]** |

- **0.025/s:** 2 ties, 0 regressions.
- **0.05/s:** 1 tie, 1 regression.

### C − B: queue order (`footprint_bypass1` − `footprint_fifo`)

The C − B differences are C's and B's goodputs from `score.txt`, subtracted per seed. The
overtakes column is C's count in that block.
- A **structural tie** is a block with 0 overtakes, where C ≡ B exactly.
- A **non-structural tie**: C did bypass, but it made no difference to the within-SLO count.

| seed | 0.025/s: B | C | C − B | C overtakes | 0.05/s: B | C | C − B | C overtakes | seed average |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 1.000 | 1.000 | +0.000 tie (structural) | 0 | 2.375 | 2.625 | +0.250 | 4 | +0.125 |
| 2 | 1.625 | 1.625 | +0.000 tie | 1 | 3.500 | 3.625 | +0.125 | 13 | +0.0625 |
| 3 | 1.250 | 1.250 | +0.000 tie (structural) | 0 | 2.500 | 2.625 | +0.125 | 10 | +0.0625 |
| 4 | 1.000 | 1.000 | +0.000 tie (structural) | 0 | 1.750 | 1.625 | −0.125 REGRESSION | 19 | −0.0625 |
| 5 | 2.125 | 2.125 | +0.000 tie | 1 | 1.875 | 2.375 | +0.500 | 34 | +0.250 |
| mean | 1.400 | 1.400 | +0.000 | | 2.400 | 2.575 | +0.175 | | **+0.087 [−0.053, +0.228]** |

- **0.025/s:** 5 ties, of which 3 are structural. 0 regressions.
- **0.05/s:** 0 ties, 1 regression (seed 4).

## 4. Failures, accounting and long tasks (primary sweep)

Totals over the five seeds. Every measured agent task is within SLO, late, or failed.

| arm | rate | tasks = within + late + failed | pool failures | timeouts | long tasks completed / arrived | mean queueing s | completion p50 / p95 s |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A `request_level_fifo` | 0.025 | 56 = 43 + 0 + 13 | 13 | 0 | 9 / 17 | 0.00 | 16.1 / 76.2 |
| B `footprint_fifo` | 0.025 | 56 = 56 + 0 + 0 | 0 | 0 | 17 / 17 | 0.18 | 19.7 / 94.8 |
| C `footprint_bypass1` | 0.025 | 56 = 56 + 0 + 0 | 0 | 0 | 17 / 17 | 0.16 | 19.7 / 94.7 |
| A `request_level_fifo` | 0.05 | 126 = 89 + 0 + 37 | 37 | 0 | 13 / 37 | 0.00 | 18.3 / 81.8 |
| B `footprint_fifo` | 0.05 | 126 = 96 + 29 + 1 | 0 | 1 | 37 / 37 | 2.84 | 46.3 / 171.7 |
| C `footprint_bypass1` | 0.05 | 126 = 103 + 23 + 0 | 0 | 0 | 37 / 37 | 2.57 | 44.3 / 167.8 |

- **Timeouts.** B's single failure at 0.05/s is a timeout (seed 4). There are no other timeouts
  and no other failure causes in any arm or sweep.
- **Latency.** The p50 and p95 completion latencies are means over seeds from `agentserve report`
  (`pilot/report/metrics.md`), and cover completed agent tasks only. A's are lower because its
  long agent tasks mostly fail and so drop out of them.
- **Long tasks in the 10 s copy** (§6) are reported, not tested:

  | arm | 0.025/s | 0.05/s |
  | --- | --- | --- |
  | A | 9/17 | 2/37 |
  | B | 17/17 | 37/37 |
  | C | 17/17 | 37/37 |

## 5. The cost of D1: cached tokens and lost retained context

- **`cached_token_fraction`:** the mean over seeds.
- **Lost:** successful step ≥ 1 model requests of measured agent tasks whose cached tokens fall
  short of the previous step's prompt + output − 64. It is summed over seeds and given as lost /
  later steps.

| arm | 1 s, 0.025/s | 1 s, 0.05/s | 10 s, 0.025/s | 10 s, 0.05/s |
| --- | --- | --- | --- | --- |
| A | 0.848; 0/268 | 0.819; 1/457 | 0.826; 4/253 | 0.711; 31/374 |
| B | 0.807; 14/312 | 0.518; 211/647 | 0.736; 44/312 | 0.234; 445/648 |
| C | 0.805; 15/312 | 0.535; 199/648 | 0.738; 41/312 | 0.231; 444/648 |

At default timing (1 s) the cost is much smaller:
- **0.025/s:** A 0.861 (0/302); B and C 0.856 (2/312).
- **0.05/s:** A 0.843 (0/525); B 0.738 (69/648); C 0.733 (74/648).

**Reading.** Not counting retained context costs little at 0.025/s. At 0.05/s, B purges and
recomputes about a third of later steps' prefixes at 1 s, and about two thirds at 10 s. On the
GPU control the lost share was 0/446 at 1 s and 44/352 at 10 s. The issue (#13, Out of Scope)
reconsiders a TTL count only "if B's cache loss at 10 s turns out large". In the simulator it is
445/648 lost, with a cached fraction of 0.234. **Proposal, for the researcher to decide:** treat
this as meeting that trigger. Whether a simulator figure counts as "large" for #13, or the GPU
figure is needed, is not settled here.

## 6. Overtakes (sanity check)

**Counts.** The scorer counts overtakes per run: model requests admitted while an earlier-arrived
one waited.
- **A and B: 0 overtakes in every run of all three sweeps.**
- **C, per sweep:**
  - 1 s: 0.025/s 0, 1, 0, 0, 1 and 0.05/s 4, 13, 10, 19, 34 (seeds 1–5);
  - default timing: 0 at 0.025/s, and 0, 0, 4, 5, 5 at 0.05/s;
  - 10 s: 0, 0, 0, 0, 3 at 0.025/s and 2, 21, 27, 19, 32 at 0.05/s.

**Per blocked head.** `scripts/phase2_overtakes_per_head.py` checks "at most one per blocked
head". It is a helper outside the scorer that uses the scorer's overtake definition, and charges
each overtake to the earliest-arrived model request waiting at that admission.
- Its totals match the scorer's in every run.
- In every C run, each overtaken head was passed exactly once: `max_per_head = 1`, with heads =
  overtakes.
- **The maximum over all 90 runs is 1.**

## 7. Sanity checks

| check | result |
| --- | --- |
| 0 overtakes for A and B | holds: 0 in all 60 A/B runs of the three sweeps |
| at most one overtake per blocked head for C | holds: max 1 over all 30 C runs (§6) |
| 0 pool failures for B and C, by construction | holds: 0 in all 60 B/C runs of the three sweeps |
| `tasks = within + late + failed` in every run | holds: the scorer asserts it per run, and all 90 runs scored without an assertion failure |
| no evaluation seed or held-out mix | holds: every config is `split = "dev"`, and the scorer refuses any other split |

## 8. Sensitivity copies and sign changes

Neither copy enters the selection. Verbatim from `score.txt`:

```
sensitivity default-timing: primary (this sweep) vs default-timing
  strict - FIFO pooled: primary +0.250, default-timing +0.412
  strict - FIFO 0.025/s: primary +0.325, default-timing +0.100
  strict - FIFO 0.05/s: primary +0.175, default-timing +0.725
  bypass - strict pooled: primary +0.087, default-timing +0.013
  bypass - strict 0.025/s: primary +0.000, default-timing +0.000
  bypass - strict 0.05/s: primary +0.175, default-timing +0.025

sensitivity delay-10s: primary (this sweep) vs delay-10s
  strict - FIFO pooled: primary +0.250, delay-10s +0.750
  strict - FIFO 0.025/s: primary +0.325, delay-10s +0.250
  strict - FIFO 0.05/s: primary +0.175, delay-10s +1.250
  bypass - strict pooled: primary +0.087, delay-10s +0.000  SIGN CHANGE: depends on delay-10s
  bypass - strict 0.025/s: primary +0.000, delay-10s +0.000
  bypass - strict 0.05/s: primary +0.175, delay-10s +0.000  SIGN CHANGE: depends on delay-10s
```

- **SIGN CHANGE, pooled bypass − strict: depends on the 10 s tool delay.** At 1 s it is +0.087; at
  10 s it is exactly 0.
- **SIGN CHANGE, bypass − strict at 0.05/s: depends on the 10 s tool delay.** At 1 s it is +0.175;
  at 10 s it is exactly 0.
  - At 10 s, C's goodput equals B's in every one of the 10 blocks.
  - C still bypassed in 6 of them (2–32 overtakes; §6), so only 4 of these ties are structural.
  - So the small 1 s benefit of bypass is absent at 10 s.
- **Default timing:** no sign change. B − A is larger, and C − B is smaller but still not negative.

**Strict at the copies (exploratory, post hoc; not pre-registered).** These CIs were not planned.
Plan §6 pre-registers only a sign check for each copy and says "Neither copy enters the
selection", and #13 (story 8) asks for a fixed rule rather than judgement after seeing the data.
They were computed after the result was known, by applying the same pooled-CI computation to the
copies' seed averages. They put strict − FIFO above 0 in both copies:
- default timing: +0.412 [+0.090, +0.735];
- 10 s: +0.750 [+0.560, +0.940], with no tie or regression at 0.05/s.

**Hypothesis for later work:** the inconclusive result may be specific to calibrated timing at a
1 s delay, where it rests mainly on seed 5 at 0.05/s. These post-hoc CIs do not test that, and
they do not change `SELECT`, which is taken from the primary sweep only.

## 9. Consequence

- **Status:** per §6 step 3 and D4, the pilot is **inconclusive** and the GPU evaluation of a
  footprint policy is held. That ticket stays blocked.
- **Next to examine, as the plan names them:** cache loss from purged retained context, and
  queueing.
  - At 0.05/s, B's lost-context share (211/647 at 1 s, 445/648 at 10 s) and its late agent tasks
    are where its goodput goes.
  - Proposal, for the researcher to decide (§5): treat this as the trigger #13 set for
    reconsidering a TTL count of retained context.
