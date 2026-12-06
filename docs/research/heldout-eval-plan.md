# Held-out evaluation of strict footprint admission: pre-registration

Committed before any run on evaluation workloads. Parent: #13; a reduced, labelled stand-in
for #16.

## 1. Why, and what this is not

Every Phase 2 result so far used development workloads. These include Screens 1–3 (dev seeds
1–65) and the GPU diagnostic (dev seeds 6–10, one operating point). The re-tuned 10 s
baselines from #17 were measured but never compared with a footprint policy. The evaluation
grid planned in #16 (210 GPU runs, about 45–55 h) was held by the stopping rule D4, because no
variant passed a selection screen.

This is a **post-hoc evaluation, not a selection.** It selects nothing and changes no
decision recorded under #13. Its job is to answer three questions on workloads that tuning
never saw:

- Does the development-workload picture hold on evaluation seeds?
- Does it hold under a different task mix?
- Does it hold against each FIFO baseline at its own tuned N?

It runs strict footprint admission (`footprint_fifo`, the variant behind every GPU result in the
report), not bypass or TTL. Every result from it is reported, whatever its sign.

## 2. Arms (each at its tuned N for the budget and median tool delay)

| Arm | Policy | 16k, 1 s | 16k, 10 s | 32k, 1 s / 10 s | Source of N |
| --- | --- | --- | --- | --- | --- |
| A | `request_level_fifo` | 8 | 4 | 16 | Phase 1 best N (1 s); #17 `best-n.txt` (10 s) |
| T | `task_level_fifo` | 4 | 8 | 16 | same |
| S | `footprint_fifo` | 8 | 8 | 16 | request-level FIFO's 1 s best N |

S's cap is fixed: 8 at 16k (the cap used by all three screens and the GPU diagnostic) and 16
at 32k. It is the same at both delays, so the gate is never re-tuned. This is #16's option (b)
in spirit: can the gate match the best tuned N *without* tuning N? At 1 s, S−A is also the clean
ablation. Slot count equals N in every arm, as in Phase 1 and #17. Caching is resident throughout
(D7).

**Best baseline.** In each configuration, the best baseline is whichever of A and T has the
higher mean SLO-goodput (ties go to A). It is picked on the same evaluation runs, which favours
the baseline and is therefore conservative for S.

## 3. Workloads

All runs use `split = "eval"`, the evaluation seed stream, which no run has used before.

- **Held-out mix** (`mix = "default"` on the eval split): the many-step classes are doubled, so
  69% of tasks are many-step against about 50% in development.
- **Changed mix, few-heavy** (explicit classes): the mirror image, with the few-step classes
  doubled, so 34% of tasks are many-step.

Arrival times do not depend on the mix, so the two mixes see the same arrival process seed by
seed.

## 4. Simulator evaluation (local; configs `configs/heldout-sim-*.toml`)

Calibrated simulator (prefill 0.00048 s/token, decode 0.017 s/token), evaluation seeds 1–30.
For each mix (held-out, few-heavy):

- **Poisson:** 16k and 32k × 0.025, 0.05 and 0.1 tasks/s × 1 s and 10 s median delay × 3 arms
  (1,080 runs).
- **Bursty** (`on_off`, mean on 10 s / off 30 s, the same mean rate): 16k × 0.05 tasks/s ×
  1 s and 10 s × 3 arms (180 runs).

That gives 2,520 runs and 28 configurations. Seeds 1–5 of the held-out Poisson 16k/0.05 runs
are also the GPU's simulator counterpart.

## 5. GPU evaluation (one RunPod RTX 2000 Ada pod; `scripts/heldout-eval-gpu.sh`)

The pinned llama-server b11606, Llama-3.2-3B-Instruct Q4_K_M, the Phase 1 run protocol, with
a fresh pod. Held-out mix, 16k, 0.05 tasks/s, Poisson, evaluation seeds 1–5, 3 arms.

1. **Stage C** against machine B (ADR-0004). Nothing runs unless the verdict is EQUIVALENT.
2. **The 10 s grid** (`configs/heldout-gpu/d10-s*.toml`, 15 runs), first, because it holds
   the comparison with #17's re-tuned baselines that has never been made, and the simulator
   predicted S gains there.
3. **The 1 s grid** (`configs/heldout-gpu/d1-s*.toml`, 15 runs), which repeats the
   diagnostic's operating point on held-out workloads with both baselines.

Runs go one seed triple at a time, arms in rotated order. The **budget guard** (the account
had $3.48 at planning) runs before each triple. It stops the evaluation, only between
triples, when the balance would not cover the triple's estimated cost × 1.3 plus a $0.40
reserve, or when the desktop leaves a STOP file. Triples it skips are listed in `checks.txt`
and in the report, never silently dropped.

Estimates: Stage C about 3.2 h; each 10 s triple about 2.4 h (about 75 min of that is unloaded
measurement at 10 s); each 1 s triple about 1.1 h. The whole plan is about 21 h, so the 1 s grid
depends on a top-up.

## 6. Metrics and analysis (`scripts/heldout_eval_score.py`, fixed)

- **Primary:** SLO-goodput (tasks/min within a 3× SLO).
- **Contrasts,** paired by seed: S−A, S−T and S−best, each a mean with a t-based 95% CI.
  Seeds are the unit of replication, and only seeds with all three arms complete count.
- **Also reported:** within / late / timeout / pool counts, cached-token fraction, the share of
  returning steps that lost retained context, mean queueing; per-class results from
  `agentserve report`.

## 7. Questions, decision rules and predictions (fixed now)

**Q1 (simulator, held-out mix).** In how many of the 14 held-out configurations does the
S−best CI lie above 0, below 0, or include 0? S "beats the tuned baselines in simulation" in a
configuration only if its CI lies above 0.
*Prediction from the dev screens:* above 0 in some 10 s configurations, and including or below
0 at 1 s, 0.05–0.1/s, 16k.

**Q2 (simulator, changed mix).** The same count for the few-heavy mix. Does the sign of S−best
change between the two mixes in any configuration?

**Q3 (GPU, 10 s, the tuned-baseline comparison).** S−best over 5 seeds:

- "strict beats the tuned 10 s baseline on the GPU" needs the CI above 0;
- "strict loses" needs the CI below 0;
- otherwise the result is inconclusive.

*Competing predictions:* the simulator predicts a gain, while the diagnostic's
purge–recompute mechanism predicts no gain or a loss.

**Q4 (GPU, 1 s).** Does the diagnostic replicate on held-out workloads? *Prediction:* S−A < 0
on at least 4 of 5 seeds.

**Q5 (simulator fidelity).** The per-seed sign agreement of S−best, GPU against simulator, on
seeds 1–5 at each delay. *Prediction:* agreement on at most 2 of 5 at 1 s, as in the
diagnostic.

With n = 5 the GPU CIs are wide. The GPU results are an evaluation of one operating point per
delay, not an estimate of the effect elsewhere.

## 8. Deviations from #16, stated in advance

- **GPU grid:** 16k × 0.05/s × 2 delays, held-out mix only (30 runs, not 210), because of time
  and budget. 32k, the other rates, bursty arrivals and the changed mix are covered only in the
  simulator.
- **Strict's cap:** fixed as in §2.
- **No sustained-capacity measurement (H2).** The 0.1/s point is not run on the GPU.
- **Seeds 1–5 only on the GPU;** the simulator uses 1–30.
