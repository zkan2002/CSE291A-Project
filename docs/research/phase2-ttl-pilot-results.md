# Phase 2 TTL-retained pilot: results

Result of the pre-registered pilot in [`phase2-ttl-pilot-plan.md`](phase2-ttl-pilot-plan.md)
(parents #13, #15, #18), run once on 2026-11-27. Terms follow [`GLOSSARY.md`](../../GLOSSARY.md).

## 1. Run record

- **Directory:** `results/phase2-ttl-pilot/run1` (gitignored, kept in the main checkout).
- **Commit:** `commit.txt` is 9e5247a, the pre-registration commit, pushed before the run. No
  `dirty.txt`.
- **Runner:** `scripts/phase2-ttl-pilot.sh`, exit 0, 1 min 29 s.
- **Gate:** passed. FIFO alone lost agent tasks to pool failures on 12/30 seeds (12.8% of agent
  tasks) at 0.025/s and on 27/30 (28.7%) at 0.05/s.
- **Sweeps:** 540/540 runs completed and scored (3 × 180), with no failed or interrupted attempts.

## 2. Result

**`SELECT: INCONCLUSIVE (hold the GPU run)`**

```
budget enforcement with TTL-counted retained context (footprint_ttl_fifo - request_level_fifo): pooled +0.037 [95% CI -0.110, +0.185] over n=30 seed averages; per rate 0.025/s +0.087, 0.05/s -0.013
retention accounting (footprint_ttl_fifo - footprint_fifo), reported, not a check: pooled -0.065 [95% CI -0.101, -0.028] over n=30 seed averages; per rate 0.025/s +0.000, 0.05/s -0.129
  P4.2 at 0.025/s: mean queueing s strict 0.72, ttl 0.85; cached fraction strict 0.771, ttl 0.776 (+0.4 points)
  P4.2 at 0.05/s: mean queueing s strict 3.80, ttl 4.63; cached fraction strict 0.542, ttl 0.546 (+0.4 points)
  [FAIL] ttl: CI of ttl - FIFO above 0
  [FAIL] ttl: ttl - FIFO mean >= 0 at each rate
SELECT: INCONCLUSIVE (hold the GPU run)
```

| contrast (SLO-goodput, tasks/min) | pooled [95% CI], n = 30 | 0.025/s mean ± hw | 0.05/s mean ± hw |
| --- | --- | --- | --- |
| **D − A** (selection) | **+0.037 [−0.110, +0.185]** | +0.087 ± 0.093 (3 reg., 18 ties) | −0.013 ± 0.257 (13 reg., 4 ties) |
| **D − B** (P4.2, reported) | **−0.065 [−0.101, −0.028]** | +0.000 ± 0.017 (2 reg., 26 ties) | −0.129 ± 0.068 (14 reg., 15 ties) |
| B − A (descriptive only, §4 of the plan) | +0.102 [−0.045, +0.249] | +0.087 ± 0.103 | +0.117 ± 0.241 |

- **D fails both checks.** The CI includes 0, and the mean at 0.05/s is negative.
- **D is worse than B, with a CI that excludes 0.** At 0.025/s they tie on 26 of 30 seeds. At
  0.05/s D loses on 14 seeds and gains on 1.
- **The miss is not a power shortfall.** The seed-average SD of D − A is 0.40, so the smallest
  qualifying mean was 2.045 · 0.40 / √30 = 0.15. The observed mean is 0.037.
- **B − A on these seeds is not a third look at strict.** It is positive here, but its CI includes
  0, and #18's stopping rule stands (plan §4).

## 3. Failures, accounting and long tasks (primary sweep)

Totals over the 30 seeds. Every measured agent task is within SLO, late, or failed.

| arm | rate | tasks = within + late + failed | pool failures | timeouts | long tasks completed / arrived | mean queueing s | `cached_token_fraction` |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A `request_level_fifo` | 0.025 | 367 = 320 + 0 + 47 | 47 | 0 | 55 / 85 | 0.00 | 0.836 |
| B `footprint_fifo` | 0.025 | 367 = 341 + 24 + 2 | 0 | 2 | 85 / 85 | 0.72 | 0.771 |
| D `footprint_ttl_fifo` | 0.025 | 367 = 341 + 23 + 3 | 0 | 3 | 85 / 85 | 0.85 | 0.776 |
| A `request_level_fifo` | 0.05 | 728 = 519 + 0 + 209 | 209 | 0 | 58 / 174 | 0.00 | 0.821 |
| B `footprint_fifo` | 0.05 | 728 = 547 + 135 + 46 | 0 | 46 | 174 / 174 | 3.80 | 0.542 |
| D `footprint_ttl_fifo` | 0.05 | 728 = 516 + 162 + 50 | 0 | 50 | 174 / 174 | 4.63 | 0.546 |

At 0.05/s D completes 31 fewer agent tasks within SLO than B (516 against 547). Its extra queueing
turns them into late agent tasks (+27) and timeouts (+4). Its cached fraction is no better.

## 4. Prediction P4.2

The survey's prediction, clause by clause, D against B:

| clause | observed | held? |
| --- | --- | --- |
| mean queueing is higher | 0.72 → 0.85 s and 3.80 → 4.63 s | **held** |
| `cached_token_fraction` higher by at most 3 points | +0.4 points at both rates | **held** |
| SLO-goodput not higher (CI includes 0 or is negative) at both rates | pooled −0.065 [−0.101, −0.028]: 0.000 at 0.025/s, −0.129 at 0.05/s | **held** (negative) |

**P4.2 is not refuted.** Counting retained context for a TTL makes the queue longer and buys
almost no cache reuse. The survey's conclusion stands: purges do not cost more than they appear
to, at least not in a way this accounting can recover. §6 shows why.

## 5. Sensitivity copies and sign changes

Neither copy enters the selection. Verbatim from `score.txt`, the D lines:

```
sensitivity default-timing:
  ttl - FIFO pooled: primary +0.037, default-timing +0.202
  ttl - FIFO 0.025/s: primary +0.087, default-timing +0.071
  ttl - FIFO 0.05/s: primary -0.013, default-timing +0.333  SIGN CHANGE: depends on default-timing
  ttl - strict pooled: primary -0.065, default-timing -0.048
  ttl - strict 0.025/s: primary +0.000, default-timing +0.000
  ttl - strict 0.05/s: primary -0.129, default-timing -0.096
sensitivity delay-10s:
  ttl - FIFO pooled: primary +0.037, delay-10s +0.021
  ttl - FIFO 0.025/s: primary +0.087, delay-10s +0.208
  ttl - FIFO 0.05/s: primary -0.013, delay-10s -0.167
  ttl - strict pooled: primary -0.065, delay-10s -0.700
  ttl - strict 0.025/s: primary +0.000, delay-10s -0.146  SIGN CHANGE: depends on delay-10s
  ttl - strict 0.05/s: primary -0.129, delay-10s -1.254
```

**Post hoc CIs on the copies (not pre-registered; they do not change `SELECT`):**

| copy | B − A | D − A | D − B |
| --- | --- | --- | --- |
| default timing | +0.250 [+0.177, +0.323] | +0.202 [+0.121, +0.284] | −0.048 [−0.080, −0.016] |
| 10 s delay (TTL 18.98 s) | +0.721 [+0.580, +0.861] | +0.021 [−0.185, +0.227] | −0.700 [−0.874, −0.526] |

**Reading.**
- **D is below B in every condition.** The sign changes are only 0 against a negative.
- **The longer the TTL, the worse D does.** At the 10 s delay the TTL is 19 s:
  - at 0.05/s D's mean queueing is 24.99 s, against B's 4.83 s;
  - D's within-SLO count halves (363 against 664 of 728);
  - D loses to B on 28 of 30 seeds.
- **Where B helps, D throws most of the gain away.**
  - Default timing: D keeps most of it (+0.202 against +0.250).
  - 10 s delay: D keeps almost none of it (+0.021 against +0.721).

## 6. Why the TTL buys no reuse (exploratory, post hoc; not pre-registered)

Later steps are successful step ≥ 1 model requests. A step lost its retained context when its
cached tokens fell short of the previous step's prompt + output − 64. Totals are over 30 seeds.

**Nearly every loss is a purge, not a slot handover.** The step that lost its context was on the
same slot as its predecessor in 1,256 of 1,269 losses (D, 0.05/s) and in 1,279 of 1,299 (B).
Losses do not come from more agent tasks being under way than there are slots. In the primary
sweep that happens in at most 5% of the time.

**Losses fall almost entirely on steps that queued at the gate** (> 0.1 s from arrival to
admission):

| sweep | arm | rate | queued: lost / later steps | not queued: lost / later steps |
| --- | --- | --- | --- | --- |
| primary | B | 0.05 | 1245 / 1416 (88%) | 54 / 2781 (1.9%) |
| primary | D | 0.05 | 1247 / 1536 (81%) | 22 / 2639 (0.8%) |
| primary | B | 0.025 | 229 / 258 | 10 / 1912 |
| primary | D | 0.025 | 212 / 281 | 5 / 1888 |
| 10 s delay | B | 0.05 | 1795 / 1868 | 844 / 2430 |
| 10 s delay | D | 0.05 | 2809 / 3275 | 98 / 990 |

**The mechanism these numbers point to:**
1. **D protects what it counts.** Steps that did not queue keep their context more often under D
   (at the 10 s delay, 844 losses fall to 98).
2. **But D stops counting a context exactly when it is most exposed.** By design (plan §3), a
   task's count is released once its next model request is pending. That model request then waits
   in the queue behind a blocked head. Its context is now counted nowhere: neither as retained
   context nor in its request's footprint, which is counted only at admission. The runtime purges
   it as other model requests are admitted.
3. **D also queues more.** It holds the gate for other tasks' retained context, so more steps
   wait: 1,536 against 1,416 at 0.05/s, and 3,275 against 1,868 at the 10 s delay. Each extra
   queued step is exposed to (2).

The net effect is that reuse does not move (+0.4 points), while queueing grows.

**A second defect: D counts context that is already gone.**
- In the 10 s copy at 0.05/s, 7 model requests timed out in the queue at a moment when nothing was
  in flight. This is the plan's §9 stall check.
  - In each case the queue had been held with nothing in flight for 1.6–13.1 s, under the 19 s
    TTL.
  - At that moment the proxy tracked 26,400–39,800 tokens of retained context. That is more than
    the 16,384-token pool can hold, so the runtime must already have purged much of it.
- **The cause** is that the proxy's retained context is a belief: it never learns of a purge
  (`tool-delay-review.md`, S5).
- **Consequence:** D held an idle pool for context that was not there. These waits are bounded
  by the TTL, so they are not the deadlock of option (c) and not a code bug. But the plan's
  "no stall" line did not anticipate idle waits that run up to a hard timeout. They are reported
  here rather than counted as a pass.

## 7. Sanity checks

| check | result |
| --- | --- |
| 0 overtakes for A, B and D | holds: 0 in all 540 runs of the three sweeps |
| 0 pool failures for B and D | holds: 0 in all 360 B and D runs |
| in-flight footprint ≤ 16,384 for B and D | holds: max 16,350 (B) and 16,350 (D) in all three sweeps |
| `tasks = within + late + failed` in every run | holds: the scorer asserts it per run, and all 540 runs scored |
| `split = "dev"` only | holds: the scorer refuses any other split |
| no stall (a head never admitted, with in-flight footprint 0, until its hard timeout) | **holds in the primary and default-timing sweeps.** In the 10 s copy, 7 timeouts at 0.05/s, each after 1.6–13.1 s of idle waiting under the TTL (§6). No head waited past the TTL with nothing in flight. |
| existing policies and scores unchanged by the code change | holds: #18's primary sweep re-run on this code reproduces its `score.txt` byte for byte, and re-scoring #15 and #18 reproduces both |

## 8. Consequence

- **Status:** inconclusive. `footprint_ttl_fifo` is not sent to the GPU, and #16 stays blocked.
  D1 (ADR-0005) stands.
- **Stopping rule:** no other TTL and no seed extension on seeds 36–65 (plan §7).
- **What the data point to (post hoc, §6):** the cost of D1 is real. Lost retained context is
  concentrated on steps that queue. But the loss happens *while the step waits in the queue*, and
  option (b) releases the count at exactly that moment, so it cannot help.
- **For the researcher to decide:**
  1. **Keep counting a queued task's context.** Count a pending task's retained context until its
     request is admitted. Charge that request only its new tokens (prompt − retained +
     `n_predict`), since its retained cells are reused. This removes the self-block that
     release-on-pending was there to avoid, without exposing the context while it waits.
     - **Risk:** it reintroduces the X/Y wait of the survey's §4. A TTL would still bound it.
     - **Screening:** it would be a new policy, screened on new seeds (66+).
  2. **Learn of purges.** Whether the proxy should stop counting context the runtime has purged,
     for example by noting it from `n_cached_tokens` at the next step. In the simulator,
     `kv_probe` could tell it at once, but that is not available on the real runtime.
  3. **Shorter TTL or none.** The 10 s copy shows the damage grows with the TTL. A short TTL is
     only worth trying together with (1), since on its own the count is released when the step
     queues.
