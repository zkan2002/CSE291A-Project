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
- At 10 s, A at its re-tuned N = 4 beats T (N = 8) at 0.05–0.1/s on 16k. (At 0.025/s the better
  baseline varies: A at 1 s, held-out mix; T at 10 s, few-heavy mix.)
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

## 2. GPU (evaluation seeds 1–5, held-out mix, 16k, 0.05 tasks/s)

### Run record

**Pod (machine D).** `unevxjkg0hrfgs`: RunPod Secure Cloud, RO, RTX 2000 Ada (16380 MiB),
driver 595.112.07, $0.24/h.

- The image was the same as machines B and C (`runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404`),
  with llama-server b11606 built from source by `scripts/runpod-setup.sh`, which checks the pins.
- The pod ran commit `5ff0d12`, the pre-registration.
- Its job: launched 04:45 UTC 2026-12-06, ended 18:02 UTC. It was terminated after the archive
  was pulled and verified on the desktop.
- Cost: about $2.50.

**Stage C.** EQUIVALENT to machine B. The median per-task unloaded time ratio is 1.012 (p10
1.007, p90 1.024, 279 tasks), and every headline metric falls inside machine B's 95% CI.

**Runs.** All 30 sweep runs are complete: 5 seeds × 3 arms at each of 10 s and 1 s. There
were no failed or partial attempts, and the budget guard skipped nothing.

**Budget guard.** The pod's own key could not read the balance, so the guard relied on the
STOP file. The desktop watched the balance, which was topped up by $10 during the run and
never went low.

**Archive.** `heldout-eval-unevxjkg0hrfgs-20261206T180207Z.tar.gz`, SHA-256
`494430da8de4145b93535117b77b0e38dc62e7e984134fc2472a0c848e623ef6`. It was re-verified on
the desktop, archive and per-file manifest, and is kept in `results/heldout-gpu-archive/`
(gitignored).

**Scoring.** `scripts/heldout_eval_score.py`, unchanged, with the simulator's held-out Poisson
runs on the same seeds as the counterpart. Output: `results/heldout-gpu-archive/score-gpu.txt`.

### S−best, paired over 5 seeds (tasks/min)

| Delay | Arms (N) | S−best [95% CI] | S better/tied/worse | Simulator, same seeds | Sign agreement |
| --- | --- | --- | --- | --- | --- |
| 10 s | A 4, T 8, S 8 | +0.600 [−0.034, +1.234] vs A | 4/1/0 | +1.025 [+0.494, +1.556] | 4/5 |
| 1 s | A 8, T 4, S 8 | −0.525 [−1.178, +0.128] vs T | 1/0/4 | +0.025 [−0.698, +0.748] | 3/5 |

Also at 10 s, S−T was +0.975 [+0.370, +1.580], with S better on all 5 seeds. At 1 s, S−A was
−0.450 [−1.047, +0.147], with S worse on 4 of 5 seeds.

| Per arm (totals over 5 seeds, 100 tasks) | 10 s: A / T / S | 1 s: A / T / S |
| --- | --- | --- |
| Within SLO / late / timeout / pool | 52/0/0/48 · 37/0/0/63 · 76/18/0/6 | 57/0/0/43 · 60/0/0/40 · 39/42/16/3 |
| SLO-goodput (tasks/min) | 1.30 · 0.93 · 1.90 | 1.43 · 1.50 · 0.97 |
| Throughput (tasks/min) | 1.30 · 0.93 · 2.35 | 1.43 · 1.50 · 2.02 |
| Latency p50 / p95 (s, completed) | 96/164 · 55/133 · 227/433 | 18/59 · 20/63 · 142/336 |
| Mean queueing (s) | 0.10 · 0.00 · 8.64 | 0.00 · 0.10 · 8.89 |
| Cached-token fraction | 0.77 · 0.72 · 0.21 | 0.82 · 0.82 · 0.35 |
| Returning steps that lost context | 27/402 · 23/312 · 438/618 | 1/410 · 0/439 · 345/606 |
| Peak VRAM (MiB) | 4448 · 4394 · 4430 | 4409 · 4429 · 4431 |
| Policy overhead, mean (µs) | 31 · 22 · 34 | 30 · 21 · 35 |

### Answers to the pre-registered questions

**Q3 (10 s, the tuned-baseline comparison): inconclusive by the rule.** The CI of S−best
includes 0: [−0.03, +1.23]. Strict is never worse than the re-tuned request-level baseline
(N = 4), and it beats the task-level baseline at N = 8 with a CI above 0. Matching tasks by seed
and ID against A: strict rescued 35 of A's 48 pool failures into on-time completions (9 more
finished late, 4 still failed), while 11 of A's 52 on-time tasks became late (9) or failed (2);
on-time completions rose from 52 to 76.

The simulator predicted a gain of +1.03, with its CI above 0. The GPU gain is smaller (+0.60),
so the simulator's direction holds at 10 s but its size does not.

**Q4 (1 s replication): prediction met.** S−A < 0 on 4 of 5 seeds, mean −0.45. Against the best
1 s baseline (T, N = 4), S−best is −0.53 [−1.18, +0.13]. As in the diagnostic, strict's mean
within-SLO goodput is lower at 1 s, now on held-out workloads too; the CI includes 0 at n = 5.

**Q5 (simulator fidelity): prediction not met.** The predicted agreement was at most 2 of 5 at
1 s; the observed agreement was 3 of 5 at 1 s and 4 of 5 at 10 s. The GPU is nevertheless below
the simulator at both delays: by 0.55 tasks/min at 1 s (−0.53 against +0.03) and by 0.43 at
10 s (+0.60 against +1.03). At 1 s the simulator's mean also has the opposite sign to the
GPU's. This is consistent with the simulator's bias towards strict.

**Gate guarantee on the real runtime.** Strict still had pool failures on the GPU: 6 at 10 s
and 3 at 1 s. Simulated runs have none. This matches the diagnostic's finding (§6 of the
report).

### Overall

On the same five held-out seeds, the simulator overestimated strict admission's goodput
advantage at both delays and predicted the opposite sign at 1 s (+0.03 against the GPU's
−0.53); at 10 s both are positive (+1.03 and +0.60). Neither GPU contrast against the best
tuned baseline clears zero with five seeds. The answer to "does
footprint admission beat the best tuned fixed limit?" therefore depends on the tool delay. It
does not beat it at 1 s, and at 10 s it is better by an amount that five seeds cannot separate
from zero.
