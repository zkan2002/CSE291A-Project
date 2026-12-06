# Held-out evaluation of strict footprint admission: results

Plan: `docs/research/heldout-eval-plan.md`, pre-registered at `5ff0d12` before any evaluation
run. This is a post-hoc evaluation, not a selection.

## 1. Simulator (evaluation seeds 1–30, 2,520 runs)

- **Runs:** all 2,520 sweep runs complete, none failed, none partial. Run at `5ff0d12` on the
  desktop.
- **Archive:** `results/heldout-sim-5ff0d12.tar.gz`, SHA-256
  `04f28ca2db957446091308047f90e2ddcf7269a0113be47a81da8679a0820855` (gitignored; raw runs,
  sweep logs, scorer output).
- **Scorer:** `scripts/heldout_eval_score.py`, unchanged since the pre-registration.
- **Outputs:** `results/heldout-sim/score-{heldout,fewheavy}.{txt,json}`.

The table gives S−best: SLO-goodput (tasks/min) of strict footprint admission minus the better
tuned FIFO baseline in that configuration. Each cell is the mean over 30 paired seeds, its
t-based 95% CI, and the number of seeds on which S was better / tied / worse. Arms: A =
request-level FIFO and T = task-level FIFO, each at its tuned best N (16k: A 8 / T 4 at 1 s,
A 4 / T 8 at 10 s; 32k: 16 for both). S runs at N = 8 on 16k and 16 on 32k.

| Configuration (arrivals, budget, rate, median delay) | Held-out mix (69% many-step) | Few-heavy mix (34% many-step) |
| --- | --- | --- |
| bursty 16k 0.05 1 s | **−0.53** [−0.89, −0.18] 8/5/17 | +0.03 [−0.26, +0.31] 17/7/6 |
| bursty 16k 0.05 10 s | **+0.37** [+0.06, +0.68] 22/1/7 | **+0.65** [+0.46, +0.84] 24/4/2 |
| Poisson 16k 0.025 1 s | **+0.20** [+0.07, +0.33] 14/15/1 | **+0.07** [+0.01, +0.14] 6/24/0 |
| Poisson 16k 0.025 10 s | **+0.55** [+0.36, +0.73] 20/10/0 | **+0.21** [+0.12, +0.31] 14/16/0 |
| Poisson 16k 0.05 1 s | **−0.56** [−0.89, −0.23] 10/1/19 | +0.11 [−0.10, +0.31] 16/8/6 |
| Poisson 16k 0.05 10 s | **+0.63** [+0.35, +0.91] 22/1/7 | **+0.68** [+0.49, +0.88] 25/4/1 |
| Poisson 16k 0.1 1 s | **−2.43** [−2.71, −2.15] 0/0/30 | **−2.10** [−2.64, −1.56] 2/0/28 |
| Poisson 16k 0.1 10 s | **−1.41** [−1.73, −1.09] 2/1/27 | −0.35 [−0.87, +0.18] 12/2/16 |
| Poisson 32k 0.025 1 s | +0.03 [−0.03, +0.09] 1/29/0 | 0.00 (all 30 tied) |
| Poisson 32k 0.025 10 s | **+0.17** [+0.04, +0.30] 6/24/0 | 0.00 (all 30 tied) |
| Poisson 32k 0.05 1 s | −0.02 [−0.22, +0.18] 5/22/3 | 0.00 (all 30 tied) |
| Poisson 32k 0.05 10 s | **+0.75** [+0.50, +1.00] 21/9/0 | **+0.16** [+0.01, +0.31] 5/25/0 |
| Poisson 32k 0.1 1 s | **−1.65** [−2.44, −0.85] 7/1/22 | −0.06 [−0.52, +0.39] 10/14/6 |
| Poisson 32k 0.1 10 s | −0.43 [−0.98, +0.12] 11/0/19 | **+0.65** [+0.32, +0.97] 23/2/5 |

Bold means the CI excludes 0.

**Q1 (held-out mix).** S−best has a CI above 0 in 6 of 14 configurations, below 0 in 5, and
includes 0 in 3.

- **Gains:** the 10 s delay at 0.025–0.05/s, and 16k at 0.025/s with a 1 s delay.
- **Losses:** a 1 s delay at 0.05/s and above (16k, and 32k at 0.1/s), and 16k at 0.1/s even
  with a 10 s delay.

Both pre-registered predictions held: S gains in some 10 s configurations, and S does not
gain at 1 s, 0.05–0.1/s, 16k (it loses there).

**Q2 (changed mix).** On the few-heavy mix, S−best has a CI above 0 in 6 of 14 configurations,
below 0 in 1 (16k, 0.1/s, 1 s), and includes 0 in 7. Lighter tasks move every configuration
towards S.

- Four held-out losses become inconclusive: 1 s at 0.05/s, Poisson and bursty; 16k at 0.1/s,
  10 s; 32k at 0.1/s, 1 s.
- One inconclusive result becomes a gain: at 32k, 0.1/s, 10 s, the mean goes from −0.43 to
  +0.65.
- At 32k and low load, the few-heavy mix never fills the pool, so all three arms are identical.

The sign of the effect therefore depends on the mix, as well as on the rate and the tool delay.
That is the same mix-dependence the dev screens showed across seeds.

**Tuned baselines.** Which baseline is best changes with the configuration:

- At 1 s, T (N = 4) beats A (N = 8) at 0.05–0.1/s on 16k.
- At 10 s, A at its re-tuned N = 4 beats T (N = 8).
- At 32k the two coincide, since 16 slots never all fill.

Against the re-tuned 10 s baselines, S gains at 0.025–0.05/s and loses at 0.1/s on 16k.

**Mechanism.** It is the same as on development workloads. Where S loses, its returning steps
lose their retained context far more often than FIFO's. Two examples on the held-out mix,
16k, 1 s:

- At 0.05/s: 2,617 of 4,336 returning steps lost their context under S, against 5 of 3,136
  under A. Mean queueing was 10.7 s against 0.0 s, and the cached-token fraction 0.35 against
  0.84.
- At 0.1/s: 5,563 of 6,189 lost their context under S. Mean queueing was 41.5 s, and S had
  746 timeouts and 0 pool failures.

## 2. GPU (evaluation seeds 1–5, held-out mix, 16k, 0.05/s)

Pending: pod `unevxjkg0hrfgs` (RunPod Secure Cloud, RO, RTX 2000 Ada, $0.24/h), launched
2026-12-06 04:40 UTC.
