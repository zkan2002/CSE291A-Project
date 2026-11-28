# Phase 2 strict-only re-screen: strict footprint admission vs FIFO on 30 fresh dev seeds

Pre-registration, 2026-11-27, issue #18 (parent #13). It follows the inconclusive simulator pilot
of #15 ([`phase2-pilot-plan.md`](phase2-pilot-plan.md), [`phase2-pilot-results.md`](phase2-pilot-results.md)).
Terms follow [`GLOSSARY.md`](../../GLOSSARY.md).

Status: **designed and committed before any run on seeds 6–35.** The run's `commit.txt` is at or
after the commit that adds this file. No workload on seeds 6–35 has been generated or run by any
earlier config: every earlier sweep used dev seeds 1–5.

## 1. Why

- **#15 result:** `SELECT: INCONCLUSIVE`.
- **What strict did:** it removed every pool failure, and its mean SLO-goodput gain over FIFO was
  positive at both rates (+0.325 at 0.025/s, +0.175 at 0.05/s).
- **Why it did not qualify:** the pooled paired 95% CI over five seed averages was
  **+0.250 [−0.149, +0.649]** tasks/min.
  - The interval is wide because n = 5 (t₄ = 2.776) and the seed averages vary: SD 0.32.
  - Two seeds sit at or below 0: seed 4 ties, and seed 5 is −0.0625, after −0.875 at 0.05/s.

Five seeds cannot separate a gain of about one agent task per run from noise. This pilot asks the
same question with enough seeds to answer it, and nothing else.

## 2. Question

Under the #15 conditions, does **strict footprint admission (B, `footprint_fifo`)** raise mean
SLO-goodput over the **matched request-level FIFO control (A, `request_level_fifo`)**?

The question is budget enforcement with queue order fixed at FIFO: #15's B − A contrast.

## 3. Design (changes from #15 in bold)

| | #15 | this pilot |
| --- | --- | --- |
| Arms | A, B, C | **A, B** (no bounded bypass) |
| Dev seeds | 1–5 | **6–35 (30 fresh seeds)** |
| Rates | 0.025, 0.05 tasks/s | same |
| Fixed | N = 8 on 8 slots, 16k, resident, 1 s median tool delay (σ 0.5), calibrated timing (D5), default mix, `split = "dev"`, SLO 3× unloaded, timeout 10×, 60 s warm-up + 8 min window + drain | same |
| Pressure gate | FIFO alone, ≥ 2 seeds with a pool failure and ≥ 5% of agent tasks lost, per rate | same thresholds, on seeds 6–35 |
| Sensitivity copies | default timing (D5), 10 s delay (D6), sign check only | same, A and B only |
| Runs | 10 gate + 3 × 30 | **60 gate + 3 × 120** |

- **Configs:** `configs/phase2-strict-{pressure-check,pilot,pilot-default-timing,pilot-delay10}.toml`.
  Below their header comments they are byte-identical to the #15 config of the same role, except
  for the `seeds` and `policy` lines.
- **Unit, block and pairing:** as in #15 §4. A (rate, seed) workload is the block, both arms run
  on identical agent tasks, and the seed is the replicate. CIs are never taken over agent tasks
  or over runs pooled as n = 60.
- **Determinism:** one run per (arm, rate, seed). #15 §2 showed byte-identical reruns.

### Why seeds 1–5 are excluded

Seeds 1–5 produced the result that motivated this pilot. Pooling them in would make the test
partly conditional on its own trigger. The test therefore uses only seeds that no decision has
seen. The #15 numbers are quoted beside the result for context and never enter `SELECT`.

### Why bypass is excluded

- **D4 order:** bypass (C) is only considered once strict qualifies.
- **#15 evidence:**
  - Its gain over B was +0.087 [−0.053, +0.228], under δ = 0.125.
  - At the 10 s delay that gain was exactly 0 (`SIGN CHANGE` in #15 §8).
- **Consequence:** if B qualifies here, the GPU candidate for #16 is `footprint_fifo`. Re-opening
  bypass would need its own ticket.

## 4. Sample size (n = 30)

Planning SD: σ̂ = 0.32 tasks/min, the SD of #15's five seed averages of B − A. The CI lower bound
clears 0 only when the observed mean exceeds t₀.₉₇₅,ₙ₋₁ · σ̂ / √n.

| n | t | minimum qualifying mean | power if true gain +0.25 | power if true gain δ = 0.125 |
| --- | --- | --- | --- | --- |
| 5 (#15) | 2.776 | 0.40 | — | — |
| 20 | 2.093 | 0.151 | 0.91 | 0.38 |
| **30** | **2.045** | **0.120** | **0.98** | **0.54** |
| 50 | 2.010 | 0.091 | 1.00 | 0.77 |

- **Why 30:** it is the smallest round n whose minimum qualifying mean, 0.120, is at or below
  δ = 0.125. δ is the one-agent-task-per-run margin #15 used for bypass.
- **What that buys:** a gain under about one task per run cannot qualify by luck of a tight CI.
  A gain the size #15 estimated is detected with power ≈ 0.98.
- **Larger n:** it would let gains well under one task per run qualify. The GPU evaluation (#16)
  costs about 50 pod-hours, and those gains do not justify it.
- **Power is from the noncentral t,** at the planning SD. σ̂ comes from only 5 values. At its
  one-sided 95% upper bound (0.76), power at +0.25 falls to about 0.41. This is stated, not
  designed around.
- **Compute is not the limit:** the whole #15 pilot (100 runs) took under a minute on the
  simulator.

## 5. Metrics

Unchanged from #15 §5, from the same scorer (`scripts/phase2_pilot_score.py`):
- **Primary:** SLO-goodput.
- **Per run:** pool failures, timeouts, within / late / failed, long-task completed / arrived,
  mean queueing, overtakes, `cached_token_fraction`, and lost retained context / later steps.

The scorer asserts `tasks = within + late + failed` per run and refuses `split != "dev"`.

## 6. Pre-registered selection rule

`scripts/phase2_pilot_score.py SWEEP --select-strict --seeds 30` applies D4's strict step,
unchanged except for n:

1. **Pooled contrast:** within each seed, average the two rates' paired B − A SLO-goodput
   differences. The pooled estimate is the mean and t-based 95% CI (29 df, t = 2.045) over the
   30 seed averages.
2. **B qualifies** iff the pooled CI lower bound is > 0 **and** the mean B − A is ≥ 0 at each
   rate.
3. **Output:** `SELECT: footprint_fifo` if B qualifies, else `SELECT: INCONCLUSIVE (hold the GPU
   run)`.
4. **Incomplete pilot:** `SELECT: REFUSED` unless both arms have all 30 seeds at both rates and no
   sweep attempt failed or was interrupted.

**Scorer change for n = 30.** The t table previously stopped at 9 df and fell back to z = 1.96. At
29 df that would make the CI about 4% too narrow. The table now holds the exact two-sided 95%
values for 1–60 df and refuses anything larger. Re-scoring the #15 run gives a byte-identical
`score.txt`.

**Sensitivity (D5, D6):** the same B − A contrast is recomputed for each copy. Every pooled or
per-rate sign change from the primary sweep is printed as `SIGN CHANGE: depends on <label>` and
reported that way. Neither copy enters the selection.

**Nothing dropped:** ties, regressions, failed and missing runs are reported in full.

## 7. Stopping rule

- **One run:** this pilot runs once, into a new directory. A failed or missing run is fixed and
  the whole pilot is rerun into another new directory. Results are never patched into an old one.
- **No seed extension:** whatever the result, strict vs FIFO is not re-screened with more seeds.
  - If it is inconclusive again, the next step is a design change, not more data.
  - #15 names the candidates: the cost of D1, i.e. purged retained context, and queueing.
- **Two looks:** this is the second look at strict vs FIFO, but on disjoint seeds. #15 did not
  select, so the decision rests on this pilot alone, at its own 95% level.

## 8. Command

From a clean worktree at or after the pre-registration commit:

```sh
bash scripts/phase2-strict-pilot.sh /c/CSE291A/project/results/phase2-strict-pilot/run1
```

`results/` is gitignored, and the run directory is kept in the main checkout.

| exit code | meaning |
| --- | --- |
| 0 | every run completed and was scored |
| 2 | the gate failed |
| 1 | a sweep run failed or is missing |

## 9. Sanity checks (must hold in every run)

| check | why it must hold |
| --- | --- |
| 0 overtakes for A and B | both are FIFO |
| 0 pool failures for B | by construction (#15 §3); otherwise it is a bug |
| `tasks = within + late + failed` | asserted by the scorer |
| `split = "dev"` only | the scorer refuses any other split |
