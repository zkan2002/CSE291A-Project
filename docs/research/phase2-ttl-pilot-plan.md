# Phase 2 TTL-retained pilot: count retained context for a TTL, on 30 fresh dev seeds

Pre-registration, 2026-11-27 (parents #13, #15, #18). It follows the two inconclusive screens of
strict footprint admission: [`phase2-pilot-results.md`](phase2-pilot-results.md) (#15) and
[`phase2-strict-pilot-results.md`](phase2-strict-pilot-results.md) (#18). Terms follow
[`GLOSSARY.md`](../../GLOSSARY.md).

Status: **designed and committed before any run on seeds 36–65.** The run's `commit.txt` is at or
after the commit that adds this file. No earlier config has generated or run a workload on seeds
36–65: earlier sweeps used dev seeds 1–35.

## 1. Why

- **#18 result:** `SELECT: INCONCLUSIVE`. strict − FIFO pooled −0.069 [−0.234, +0.097] over 30
  seed averages, and −0.325 at 0.05/s.
- **Where strict lost (#18 §5, post hoc):** on the busy seeds at 0.05/s. There B queued 14–32 s, its
  cached fraction fell to about 0.07, and 82–92% of later steps lost their retained context.
- **#18's hypothesis:** the cost of D1. The in-flight-only gate admits model requests while idle
  retained context still fills the pool. The runtime purges it, the next steps recompute their
  prefixes, and the queue grows.
- **What both write-ups name next:** count retained context in the gate, with a TTL (#13 Out of
  Scope; #18 §9 item 1). #18's stopping rule (§7) asks for a design change, not more seeds.

This pilot screens that design change: option (b) of
[`phase2-techniques.md` §4](phase2-techniques.md#4-retained-context-and-footprint-accounting).

## 2. Question

- **Primary:** under the #18 conditions, does **D, strict footprint admission with TTL-counted
  retained context (`footprint_ttl_fifo`)**, raise mean SLO-goodput over the **matched
  request-level FIFO control (A, `request_level_fifo`)**?
- **Secondary (reported, never in `SELECT`):** D against **B (`footprint_fifo`, in-flight only,
  D1)**, the test of prediction P4.2.

## 3. The policy (D, `footprint_ttl_fifo`)

The policy is `src/agentserve/policy.py` `FootprintTtlFifo`. It is B, except that the footprint
the test starts from also counts retained context:

- **Counted:** each agent task's retained context, as the proxy tracks it (`ProxyState.retained`:
  slot, prompt + output tokens of its last successful pinned model request, and when that request
  finished). It counts from that finish until finish + TTL.
- **Released at once:** when that agent task's next model request is pending. Its prompt already
  contains the context, so counting both would count it twice and block the request behind
  itself. This is what breaks the X/Y wait cycle of §4 of the survey.
- **Unchanged from B:** strict FIFO (nothing passes a blocked head), N = 8, the same `id_slot`
  pinning, and in-flight footprint = prompt + `n_predict`.
- **Re-decision at expiry:** a head blocked while counted retained context exists asks the proxy
  to decide again at the first expiry (`next_decision_s`). Without this, an expiry would only take
  effect at the next arrival or completion.
- **TTL = p90 of the run's tool-delay distribution:** `median · exp(1.2816 · σ)`.
  - **Value:** 1.898 s at the 1 s median (σ 0.5), the survey's "p90 tool delay ≈ 1.9 s". The
    10 s copy scales it to 18.98 s.
  - **Source:** `experiment.default_retained_ttl_s` computes it from the config's workload. The
    policy knows the delay distribution, not any agent task's own delay. Continuum learns it from
    per-tool history instead.
  - **Fixed in advance:** no other TTL is run on seeds 36–65 (§7).

**What it cannot do.** The runtime purges idle slots in index order regardless of what the gate
counts. Counting retained context protects reuse only indirectly: it keeps total demand below the
point where a purge is needed. Expired, uncounted context still occupies cells, so a purge can
still hit counted context.

**Implementation checks before this commit:**
- Tests: `tests/test_ttl_retained_admission.py` (policy, proxy wake-up, one pilot sweep run) and
  `tests/test_phase2_pilot_score.py` (`--select-ttl`).
- Full suite: 187 passed.
- **No effect on existing policies:** #18's primary sweep, re-run on this code, reproduces #18's
  `score.txt` byte for byte. A B run's `requests`, `tasks` and `kv` logs are byte-identical.
- **Scorer:** re-scoring #15 and #18 reproduces both `score.txt` files byte for byte.

## 4. Design (changes from #18 in bold)

| | #18 | this pilot |
| --- | --- | --- |
| Arms | A, B | **A, B, D** |
| Dev seeds | 6–35 | **36–65 (30 fresh seeds)** |
| Rates | 0.025, 0.05 tasks/s | same |
| Fixed | N = 8 on 8 slots, 16k, resident, 1 s median tool delay (σ 0.5), calibrated timing (D5), default mix, `split = "dev"`, SLO 3× unloaded, timeout 10×, 60 s warm-up + 8 min window + drain | same |
| Pressure gate | FIFO alone, ≥ 2 seeds with a pool failure and ≥ 5% of agent tasks lost, per rate | same thresholds, on seeds 36–65 |
| Sensitivity copies | default timing (D5), 10 s delay (D6), sign check only | same, A, B and D |
| Runs | 60 gate + 3 × 120 | **60 gate + 3 × 180** |

- **Configs:** `configs/phase2-ttl-{pressure-check,pilot,pilot-default-timing,pilot-delay10}.toml`.
  Below their header comments they are byte-identical to the #18 config of the same role, except
  for the `seeds` and `policy` lines.
- **Unit, block and pairing:** as in #15 §4. A (rate, seed) workload is the block, all arms run on
  identical agent tasks, and the seed is the replicate.
- **Why B is in:** the D − B contrast tests P4.2 on the same workloads. B − A on these seeds is
  printed by the scorer as a per-arm line. It is **not** a third look at strict vs FIFO for
  selection (#18 §7), and no decision is taken from it.

## 5. Sample size (n = 30)

Planning SD: σ̂ = 0.44 tasks/min, the SD of #18's 30 seed averages of B − A. It is the closest
available estimate of a footprint arm's paired spread under these conditions.

| n | t | minimum qualifying mean | power if true gain +0.25 | power if true gain δ = 0.125 |
| --- | --- | --- | --- | --- |
| 20 | 2.093 | 0.206 | 0.67 | 0.23 |
| **30** | **2.045** | **0.164** | **0.85** | **0.32** |
| 50 | 2.010 | 0.125 | 0.98 | 0.50 |

- **Power** is from the noncentral t at σ̂.
- **Why 30:** it keeps the design and the selection rule identical to #18's, so the two screens are
  comparable. It detects a gain of +0.25 (two agent tasks per run, #15's estimate for strict)
  with power 0.85.
- **What it does not buy:** a gain of about one agent task per run is not reliably detected. That
  is accepted: such a gain would not justify the GPU evaluation (#16).

## 6. Pre-registered selection rule

`scripts/phase2_pilot_score.py SWEEP --select-ttl --seeds 30` applies D4's strict step to D:

1. **Pooled contrast:** within each seed, average the two rates' paired D − A SLO-goodput
   differences. The pooled estimate is the mean and t-based 95% CI (29 df, t = 2.045) over the 30
   seed averages.
2. **D qualifies** iff the pooled CI lower bound is > 0 **and** the mean D − A is ≥ 0 at each rate.
3. **Output:** `SELECT: footprint_ttl_fifo` if D qualifies, else
   `SELECT: INCONCLUSIVE (hold the GPU run)`.
4. **Incomplete pilot:** `SELECT: REFUSED` unless all three arms have all 30 seeds at both rates
   and no sweep attempt failed or was interrupted.

**Reported beside it, never a check:**
- D − B pooled with its CI.
- Per rate: mean queueing and mean `cached_token_fraction` for B and D.

**P4.2, verbatim from the survey.** Compared with B:
- mean queueing is higher;
- `cached_token_fraction` is higher by at most 3 points;
- SLO-goodput is not higher (CI includes 0 or is negative) at both rates.

It is *refuted* if D beats B on SLO-goodput with a CI excluding 0. The write-up states for each
clause whether it held.

**Sensitivity (D5, D6):** D − A and D − B are recomputed in each copy. Every pooled or per-rate
sign change is printed as `SIGN CHANGE: depends on <label>`. Neither copy enters the selection.

**Multiplicity, stated, not corrected.** This is the third screen of a footprint policy against
FIFO: B in #15, B in #18, and D here. Each uses disjoint seeds and is judged at its own 95% level,
and none of the earlier ones selected. Each screen selects only if its CI lower bound is above 0,
so with no true gain it selects with probability at most 2.5%. Across three independent screens
the chance that at least one selects by luck is at most about 7% (1 − 0.975³). #16 should weigh a
selection here with that in mind.

**If D qualifies:** D would be the candidate for #16. Running it there changes D1 (ADR-0005),
which needs a new or amended ADR first. That decision belongs to the researcher, not to this
pilot.

**Nothing dropped:** ties, regressions, failed and missing runs are reported in full.

## 7. Stopping rule

- **One run:** this pilot runs once, into a new directory. A failed or missing run is fixed and the
  whole pilot is rerun into another new directory. Results are never patched into an old one.
- **No TTL tuning on these seeds:** no other TTL, and no TTL sweep, is run on seeds 36–65. A
  different TTL would be a new policy screened on new seeds.
- **No seed extension:** whatever the result, D vs FIFO is not re-screened with more seeds.

## 8. Command

From a clean worktree at or after the pre-registration commit:

```sh
bash scripts/phase2-ttl-pilot.sh /c/CSE291A/project/results/phase2-ttl-pilot/run1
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
| 0 overtakes for A, B and D | all three are FIFO |
| 0 pool failures for B and D | in-flight footprint ≤ budget by construction (#15 §3); otherwise it is a bug |
| D's in-flight footprint ≤ 16,384 | D's gate admits no more than B's would |
| `tasks = within + late + failed` | asserted by the scorer |
| `split = "dev"` only | the scorer refuses any other split |
| no stall | D's waits on counted retained context end at the TTL; a head pending until its hard timeout with in-flight footprint 0 would be a bug |
