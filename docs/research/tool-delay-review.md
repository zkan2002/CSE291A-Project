# Tool-delay sweep review: does the Phase 2 plan change?

Review, 2026-11-27, of the completed tool-delay sweep (PR #12) against
[`phase2-pilot-plan.md`](phase2-pilot-plan.md), [ADR-0005](../adr/0005-footprint-admission-and-bounded-bypass.md)
and [`phase2-techniques.md`](phase2-techniques.md). Terms follow [`GLOSSARY.md`](../../GLOSSARY.md).

**Data.** `C:\CSE291A\project\results\tool-delay\extracted\workspace\results\`:
`tool-delay/delays/runs/<config>-d{0.25,4,10}-s{1..5}` (60 runs, pod) and
`phase1-dev-b/runs/<config>-s{1..5}` (the 1 s point: 20 matched machine-B runs). Combined report:
`tool-delay/report/{metrics.md,runs.csv,classes.csv,configurations.csv,goodput_vs_tool_delay.png}`
(80 runs, 16 configurations, 5 seeds each). Completion summary
`results/tool-delay/tool-delay-sweep-3phlqd4m1kbcuw-20261127T164221Z.summary.txt`: all checks
passed, Stage C EQUIVALENT (median per-task unloaded ratio 1.003, p10 1.001, p90 1.011).
Fixed: 16k budget, 0.05 tasks/s, dev split, σ 0.5. Every configuration has the same 126 measured
agent tasks over its 5 seeds (paired across delays and cache policies, `docs/sweeps.md`).

**Method.** I ran the user's `scripts/tool_delay_overflow.py` unmodified and recomputed everything in a
separate scratch script (`C:\Users\23144\.claude\jobs\55aac653\tmp\td_review.py`, plus
`td_edge.py`, `td_spells.py`). My recomputed SLO-goodput matches `report/metrics.md` for all 16
configurations. CIs are mean ± t₀.₉₇₅,₄ · s/√5 (2.776) over seeds. "Paired" differences are taken per
seed, then averaged.

## Findings summary

1. **No abort happened with the in-flight footprint under budget, at any delay.** That holds for all
   164 abort events in the 16 configurations (121 of them at 0.25, 4 and 10 s, drain included). The
   script's "only w/ retained" and "neither" columns are 0 everywhere. An in-flight-only gate (D1) is
   consistent with every observed abort. **D1: KEEP.**
2. **The 145/146 consistency from Phase 1 holds at 0.25, 4 and 10 s** (100% at 0.05 tasks/s). As
   before, this shows consistency, not prevention.
3. **Up to 4 s the delay changes nothing detectable. 10 s is a different regime.** Compared with
   1 s, the paired goodput difference has a CI that includes 0 at 0.25 s and at 4 s for all four
   baseline × cache cells. At 10 s it is negative in all four: −0.325 to −0.675 tasks/min, and
   every CI excludes 0.
4. **At 10 s the two baselines fail differently.** Request-level FIFO N=8 loses tasks to pool
   exhaustion: 60/126 (resident) against 41/126 at 1 s, a paired pool-failure rate of +0.150 ± 0.116.
   Victims per abort rise from 3.73 to 5.09. Task-level FIFO N=4 instead queues: mean queueing is
   +6.59 ± 4.95 s, and 24 of 126 tasks are late, against 0 at 1 s. Its pool-failure rate does not
   change detectably (+0.023 ± 0.077). Timeouts stay at most 1 per configuration, so the goodput drop
   is not caused by SLOs, which a longer delay loosens anyway.
5. **Resident vs offload cannot be told apart at any delay.** Every paired goodput CI includes 0, and
   most seeds are exact ties (task-level: 5/5 ties at 0.25 and 1 s, 3/5 at 4 and 10 s). At 10 s,
   request-level resident − offload = −0.200 ± 0.473 tasks/min (2 seeds favour offload, 3 tie).
   Offload uses 1.3–3.3 GB more peak host RAM.
6. **The cost of D1 grows with delay.** Under request-level resident, the share of step ≥ 1 model
   requests whose retained context was lost rises from 0/446 at 1 s to 44/352 (12.5%) at 10 s.
   `cached_token_fraction` falls by 0.142 ± 0.074 (paired). The plan's P3.1/P4.1 thresholds were set
   for 1 s only.
7. **At 10 s, Phase 1's "no agent task idle at aborts" no longer holds for the proxy's accounting.**
   7 of the 11 in-window request-level resident aborts had proxy-tracked retained context > 0
   (mean 2,291 tokens); at ≤ 4 s there were none. The proxy cannot see runtime purges, so this is an
   upper bound on what was really resident.
8. **Long many-step tasks lose the most completions as delay grows.** Request-level resident
   completes 13, 10, 7 and 3 of 37 at 0.25, 1, 4 and 10 s. At 10 s the selection rule's long-task
   check would rest on single-digit counts.
9. **The script's numbers are right for what it measures.** It has no bug that changes the in-flight
   classification. It does drop drain-period aborts, which undercounts aborts at 10 s
   (task-level: 7 of 11 events counted). It also undercounts victims slightly. Its "retained" columns
   are 0 by construction under offload. Its claim to share `run_mechanism`'s *spell* rule is
   inaccurate: it has no spell rule. Details below.

## 1. Script review (`C:\CSE291A\project\scripts\tool_delay_overflow.py`)

| # | Lines | Issue | Effect on numbers |
| --- | --- | --- | --- |
| S1 | 61 | `not (start <= e[0] < end)` drops aborts in the **drain**, although they kill measured agent tasks that `metrics.md`'s failure rates count. `docs/run-directory.md` (Metric window) also counts KV and system samples through the drain. `run_mechanism` makes the same cut for `aborts_measured`, but its `events`, `in_flight_at_abort` and `retained_at_abort` include drain events. | **Material for abort counts at 10 s, not for shares.** Events counted / all: task-level 7/11 (resident and offload), request-level 11/12 (resident) and 10/11 (offload). Aborts per run at task-level 10 s: 1.4 ± 0.7 counted against 2.2 ± 0.6 in all. All 121 drain-inclusive events at the non-1 s delays are still in-flight over budget, so the classification is unchanged. At ≤ 4 s there are no drain aborts. |
| S2 | 47–56 | Events are built only from requests of measured tasks. An abort also hits warm-up tasks still running, so `victims` undercounts. The first victim can also be an unmeasured task, which pushes `e[0]` a few ms after the real abort. | Victims per abort are understated by 0–0.3: request-level resident 10 s is 5.09 against 5.36, task-level resident 1 s 3.45 against 3.73. In 8 aborts the last `kv.jsonl` line before `e[0]` is already post-abort. All 8 are still classified correctly, because the lookback ends at `e[0] − 0.05`. Not material here. |
| S3 | 60, 64–65 | Index arithmetic is correct. `i` is the last line with `t < e0 − 0.05`, `lo` the first with `t ≥ e0 − 1`, so `kv[lo:i+1]` covers [e0 − 1, e0 − 0.05). When nothing changed in that second the slice is empty, and `or [kv[i]]` correctly falls back to the state in effect. When the slice is non-empty, the line in effect at `e0 − 1` (`kv[lo−1]`) is left out. | I included `kv[lo−1]` and every line up to `e0`: the counts are identical in all 16 configurations. The lines in [e0 − 0.05, e0) that the rule excludes were never the only over-budget ones (0 cases). Not material. |
| S4 | 69 | `in_flight_over` uses `config.json` `server.memory_budget` (16384), the same quantity the footprint gate tests. Strict `>` against `≥` is moot: the smallest peak in-flight footprint at an abort is 16,500. | Correct. |
| S5 | 68 | `retained` is the single line `kv[i]`, not the peak. It is the proxy's belief and does not reflect `try_clear_idle_slots()` purges (`src/agentserve/proxy.py` `_retained`, `_record_kv`). | Read it as an upper bound on resident idle context. |
| S6 | 68–69, 76–77 | **Offload:** `_retained` is set only when `slot is not None` (`proxy.py`, finally block of `_model_request`). Offload runs unpinned, so `retained_tokens` ≡ 0 (`docs/run-directory.md`, `kv.jsonl`: "Unpinned context … is not counted"). In offload rows "only w/ retained" is therefore 0 by construction, "mean retained" is 0, and "mean admitted" is just mean in-flight. Idle context that `--cache-idle-slots` has not yet cleared from VRAM is invisible. | Offload's "mean admitted" (3,501–5,112) is **not comparable** with resident's (5,225–9,875). The lower value does not mean lower occupancy. |
| S7 | 72–78 | The occupancy integral clips the first and last intervals correctly to [start, end) and weights each line's value by the time until the next line. It leaves out the drain, consistent with `run_mechanism`. | Correct. |
| S8 | 7 | "The event and spell rules are the same as `run_mechanism`." The event rule is the same (`ABORT_GAP_S = 1.0`, measured-task filter, `e[0]` window test). **The script has no spell rule.** It classifies by the maximum in a 1 s lookback, while `run_mechanism` tests whether the abort lies in a spell where in-flight exceeds the budget (±0.05 s). | I recomputed with the spell rule: every in-window abort is inside a spell, so the results agree. The docstring should say "event rule", not "event and spell rules". |
| S9 | 97–106 | It pools aborts across seeds and gives no per-run CI. | Fine for shares. Per-run means ± CI are given below. |

No change to the user's file was made. Every corrected number below comes from my scratch script.

## 2. Results by delay (16k, 0.05 tasks/s, 5 seeds, 126 measured agent tasks per cell)

### 2.1 SLO-goodput (tasks/min, mean ± 95% CI; `report/metrics.md`, column "goodput /min")

| Baseline, cache | 0.25 s | 1 s | 4 s | 10 s |
| --- | --- | --- | --- | --- |
| Task-level N=4, resident (C13–16) | 2.325 ± 0.655 | 2.200 ± 0.646 | 2.300 ± 0.757 | 1.525 ± 0.130 |
| Task-level N=4, offload (C9–12) | 2.325 ± 0.655 | 2.200 ± 0.646 | 2.225 ± 0.888 | 1.525 ± 0.130 |
| Request-level N=8, resident (C5–8) | 2.275 ± 0.634 | 2.125 ± 0.570 | 2.075 ± 0.587 | 1.650 ± 0.458 |
| Request-level N=8, offload (C1–4) | 2.300 ± 0.607 | 2.175 ± 0.627 | 1.950 ± 0.708 | 1.850 ± 0.689 |

Paired goodput difference from 1 s (same seed):

| | 0.25 − 1 s | 4 − 1 s | 10 − 1 s |
| --- | --- | --- | --- |
| Task resident | +0.125 ± 0.219 | +0.100 ± 0.386 | **−0.675 ± 0.544** |
| Task offload | +0.125 ± 0.219 | +0.025 ± 0.508 | **−0.675 ± 0.566** |
| Request resident | +0.150 ± 0.202 | −0.050 ± 0.139 | **−0.475 ± 0.431** |
| Request offload | +0.125 ± 0.190 | −0.225 ± 0.370 | **−0.325 ± 0.260** |

Only the 10 s column excludes 0. The unpaired CIs in 2.1 overlap everywhere, so the paired test is
what separates 10 s.

### 2.2 Outcomes and failure causes (sums over 5 seeds; recomputed from `tasks.jsonl` + `unloaded.jsonl`)

Within SLO / late / failed; pool = `pool_exhausted`, to = `timeout`; long = completed / arrived
`*-long_out-many_steps` (every completed long task was within SLO).

| Baseline, cache | 0.25 s | 1 s | 4 s | 10 s |
| --- | --- | --- | --- | --- |
| Task res | 93/0/33; pool 33; long 14/37 | 88/0/38; pool 38; long 13/37 | 92/2/32; pool 32; long 10/37 | 61/**24**/41; pool 40, to 1; long 6/37 |
| Task off | 93/0/33; pool 33; long 14/37 | 88/0/38; pool 38; long 13/37 | 89/1/36; pool 36; long 9/37 | 61/**25**/40; pool 39, to 1; long 8/37 |
| Req res | 91/1/34; pool 34; long 13/37 | 85/0/41; pool 41; long 10/37 | 83/0/43; pool 43; long 7/37 | 66/0/**60**; pool 60; long 3/37 |
| Req off | 92/0/34; pool 34; long 13/37 | 87/0/39; pool 39; long 11/37 | 78/0/48; pool 48; long 4/37 | 74/0/**52**; pool 52; long 4/37 |

Paired changes from 1 s, as `runs.csv` columns:

- **Pool-failure rate** (`failure_rate.pool_exhausted`) at 10 s:
  - request-level: resident +0.150 ± 0.116, offload +0.112 ± 0.104;
  - task-level: resident +0.023 ± 0.077, offload +0.016 ± 0.104.
- **Queueing** (`queueing_mean_s`):
  - task-level at 10 s: resident +6.59 ± 4.95 s, offload +6.50 ± 5.80 s;
  - request-level: +0.000 at every delay.
- **`cached_token_fraction`** at 10 s:
  - request-level: resident −0.142 ± 0.074, offload −0.045 ± 0.033;
  - task-level: resident −0.075 ± 0.079, offload −0.058 ± 0.048.

On the SLO caveat in the sweep header: longer delays loosen SLOs, and goodput still falls at 10 s.
The causes are pool exhaustion (request-level) and lateness from slot queueing (task-level), not
timeouts. So the SLO change cannot explain the drop. If anything, it hides some of the
task-level degradation.

### 2.3 Abort events and the in-flight classification

Aborts per run are mean ± CI over seeds. The first value counts aborts in the window (the script's
scope), the bracketed value includes the drain. Victims are measured-task victims per in-window
abort. The in-flight column gives in-window aborts with peak in-flight footprint (1 s lookback)
> 16,384, out of all aborts. For every cell, "only in-flight + retained over" = 0 and "neither" = 0.

| Baseline, cache, delay | Aborts/run | Victims/abort | In-flight > budget | Retained@abort (mean, aborts with > 0) |
| --- | --- | --- | --- | --- |
| Task res 0.25 / 1 / 4 / 10 | 1.8±0.6 / 2.2±1.0 / 1.8±1.0 / 1.4±0.7 [2.2±0.6] | 3.67 / 3.45 / 3.56 / 3.57 | 9/9, 11/11, 9/9, 7/7 [11/11] | 0 / 0 / 0 / 364 (1 of 7) |
| Task off 0.25 / 1 / 4 / 10 | 1.8±0.6 / 2.2±1.0 / 2.0±0.9 / 1.4±0.7 [2.2±0.6] | 3.67 / 3.45 / 3.60 / 3.71 | 9/9, 11/11, 10/10, 7/7 [11/11] | 0 by construction (S6) |
| Req res 0.25 / 1 / 4 / 10 | 1.8±0.6 / 2.2±1.0 / 2.0±0.9 / 2.2±1.0 [2.4±0.7] | 3.78 / 3.73 / 4.30 / 5.09 | 9/9, 11/11, 10/10, 11/11 [12/12] | 0 / 0 / 0 / 2,291 (7 of 11) |
| Req off 0.25 / 1 / 4 / 10 | 1.8±0.6 / 2.0±0.9 / 2.2±0.6 / 2.0±0.9 [2.2±0.6] | 3.78 / 3.90 / 4.36 / 4.70 | 9/9, 10/10, 11/11, 10/10 [11/11] | 0 by construction (S6) |

Mechanism context (my computation, both cache policies pooled per baseline):

- **Peak in-flight footprint at aborts** (median): 17,225–17,400 tokens at ≤ 1 s, 17,950–18,000 at
  4 s, 18,475–18,800 at 10 s (maximum 28,050 for request-level at 10 s).
- **Time with in-flight > budget**: 0.8–2.0% of the window in every cell.
- **Spells and aborts**: 7–18 over-budget spells per cell, with 7–12 of them containing an abort.
- **Time-averaged proxy retained context under resident**:
  - task-level: 214 / 802 / 2,897 / 5,911 tokens at 0.25 / 1 / 4 / 10 s;
  - request-level: 211 / 727 / 2,379 / 5,045 tokens;
  - at 10 s that is 31–36% of the budget.
- **Retained context lost** (step ≥ 1 successful requests with `n_cached_tokens` < previous
  prompt + output − 64, P3.1's definition):

  | Cell | 0.25 s | 1 s | 4 s | 10 s |
  | --- | --- | --- | --- | --- |
  | Request-level resident | 1/488 | 0/446 | 7/411 | 44/352 (12.5%) |
  | Task-level resident | 0/500 | 0/481 | 3/476 | 19/452 (4.2%) |
  | Request-level offload | — | — | — | 7/376 |
  | Task-level offload | — | — | — | 14/469 |

### 2.4 Resident − offload, paired by seed (goodput tasks/min; ties = identical goodput)

| Delay | Task-level N=4 | Request-level N=8 |
| --- | --- | --- |
| 0.25 s | +0.000 ± 0.000 (5 ties) | −0.025 ± 0.069 (1 neg, 4 ties) |
| 1 s | +0.000 ± 0.000 (5 ties) | −0.050 ± 0.139 (1 neg, 4 ties) |
| 4 s | +0.075 ± 0.303 (1 pos, 1 neg, 3 ties) | +0.125 ± 0.347 (1 pos, 4 ties) |
| 10 s | +0.000 ± 0.110 (1 pos, 1 neg, 3 ties) | −0.200 ± 0.473 (2 neg, 3 ties) |

Secondary measures, resident − offload:

- **`cached_token_fraction`**: within ±0.017 everywhere except request-level 10 s, where it is
  −0.096 ± 0.099 (the CI only just includes 0).
- **Peak host RAM**: −1,320 to −3,348 MiB, so offload always uses more host RAM.
- **Pool failures at request-level 10 s**: resident 60, offload 52.

## 3. Implications for the plan

| Item | Verdict | Evidence and reasoning |
| --- | --- | --- |
| **D1 / ADR-0005: count in-flight only** | **KEEP** | *Observation:* 0 of 164 aborts (0 of 121 off the 1 s point) had in-flight ≤ budget, whatever the delay, lookback rule or drain scope (§2.3). Counting retained context would therefore have prevented no additional observed abort. It would also add the X/Y deadlock risk of `phase2-techniques.md` §4 option (c), or a TTL (option b), for no gain. *Caveat:* this is a necessary-condition check (the in-flight projection bounds actual KV), so it cannot show that the gate prevents aborts. |
| D1's cost assumption ("the cost is recomputed prefixes", P3.1 < 5% purged, P4.1 within 3 points) | **ADD** (measurement, not a decision change) | At 10 s, idle retained context averages 31–36% of the budget under resident. Lost retained context in control A reaches 12.5% of step ≥ 1 requests (§2.3), and `cached_token_fraction` falls by 0.142. Under B the gate admits into memory the runtime must purge, so the recompute cost will be larger at long delays than P3.1/P4.1 assume. Report purged share and `cached_token_fraction` per delay if a delay axis is added. Option (b), a TTL-counted retained context, remains a candidate only if B's cache loss at 10 s turns out large. *Speculation.* |
| **H1: footprint admission removes almost all aborts at 0.025–0.05/s** | **KEEP** (the consistency premise holds; prevention untested) | 145/146 becomes 100% at 0.25, 4 and 10 s at 0.05/s (§2.3). Pressure is still episodic: in-flight > budget for 0.8–2.0% of the window, so the gate would rarely hold requests. 0.025/s was not swept at other delays. |
| **Pilot's fixed 1 s median delay** | **ADD a 10 s axis** (as a pre-declared secondary contrast, not in the D4 selection) | Up to 4 s the delay has no detectable effect (all paired CIs include 0). At 10 s the control A (request-level N=8, resident) has the most pool pressure of any delay: 60/126 pool failures against 41/126, +0.150 ± 0.116, and 5.09 victims per abort. So B − A has the most room there, and long-task starvation (H3) is sharpest there (long completions 3/37). Suggested: 1 s for selection, as pre-registered, and 10 s as a sensitivity run with a sign check like D5. 4 s adds little on these data, and 0.25 s ≈ 1 s. Any simulator use at 10 s depends on the separate fidelity check. For the GPU evaluation, include 10 s. |
| **Long-delay resident vs offload** (open item, plan §7) | **CLOSE as "no detectable difference"; KEEP resident as the fixed cache policy** | Goodput is paired-indistinguishable at every delay for both baselines: every CI includes 0, with 3–5 of 5 seeds exact ties (§2.4). At request-level 10 s the point estimates lean towards offload (−0.200 ± 0.473 goodput, −0.096 ± 0.099 cached fraction, 60 against 52 pool failures), but n = 5 cannot distinguish this. Offload costs 1.3–3.3 GB more host RAM and hides idle context from the proxy (S6). The survey's expectation that offload gains at 4 s (§3, P3.5 note) is not supported at 4 s on the GPU. Resident is the simple fixed cache policy to compare against. |
| Pressure gate (≥ 2/5 seeds, ≥ 5% pool loss) | **KEEP** | On the GPU every control cell has pool failures on 5/5 seeds, with 25–48% of tasks lost to pool failures at every delay at 0.05/s (control A alone: 27–48%) (`runs.csv`). This says nothing about 0.025/s at other delays. |
| Matched control = request-level FIFO N=8 | **KEEP, with a note** | It is the arm whose losses at 10 s are pure pool failures (0 late, 0 queueing), which is what B targets. Task-level N=4 at 10 s instead becomes slot-bound (24/126 late, queueing +6.6 s). Any Phase 1 comparison against the "best tuned N" at long delays must not assume N=4 stays the best N, because its failure mode changes. |
| Selection-rule long-task check (C − B long completions) | **ADD a power note** | At 10 s, control long-task completions are 3–8 of 37 over 5 seeds, so the check would rest on single-digit counts. If 10 s enters any decision, report counts, not only the inequality. |
| Phase 1 claim "at aborts no agent task was idle" | **CHANGE the wording when the report is extended** | It holds at ≤ 4 s (0 aborts with proxy-retained > 0). At 10 s, request-level resident, 7 of 11 aborts had proxy-retained > 0 (mean 2,291 tokens). The proxy cannot see purges, so whether that context was still in VRAM is unknown. Scope the claim to ≤ 4 s. |
| `tool_delay_overflow.py` docstring and scope | **CHANGE** (user's script, not edited here) | S1: count drain aborts, or say they are excluded. S2: take `e[0]` and victims from all requests. S8: drop "spell" from the docstring. S6: blank out the retained columns for offload rows. |

## 3a. Simulator fidelity across delays (answers open question 2)

The calibrated simulator was run with the same parameters as the GPU control: request-level FIFO
N = 8, 16k, resident, 0.05 tasks/s, seeds 1–5.
- **Timing:** `configs/phase2-sim-pressure-check.toml` timing (0.017 s/output token,
  0.00048 s/prompt token).
- **Delays:** 0.25, 4 and 10 s via the sweep's `tool_delay` axis. The 1 s row is the earlier
  calibrated pressure check.
- **Real side:** the matched GPU runs (`tool-delay/delays/runs/…-resident-d<delay>-s<seed>`, and
  `phase1-dev-b` for 1 s).
- **Scoring:** both sides go through `scripts/phase2_pilot_score.py::score_run`.

| Delay | | Pool failures / 126 (per seed) | Timeouts | Goodput /min (mean ± 95% CI) | Long tasks completed / 37 |
| --- | --- | --- | --- | --- | --- |
| 0.25 s | GPU | 34 (4, 9, 7, 7, 7) | 0 | 2.275 ± 0.634 | 13 |
| | sim | 30 (4, 9, 6, 7, 4) | 0 | 2.400 ± 0.715 | 15 |
| 1 s | GPU | 41 (4, 10, 10, 7, 10) | 0 | 2.125 ± 0.570 | 10 |
| | sim | 37 (4, 9, 10, 7, 7) | 0 | 2.225 ± 0.706 | 13 |
| 4 s | GPU | 43 (5, 11, 10, 8, 9) | 0 | 2.075 ± 0.587 | 7 |
| | sim | 45 (9, 10, 11, 8, 7) | 0 | 2.025 ± 0.824 | 7 |
| 10 s | GPU | 60 (9, 18, 12, 10, 11) | 0 | 1.650 ± 0.458 | 3 |
| | sim | 53 (10, 12, 11, 11, 9) | 0 | 1.825 ± 0.773 | 2 |

- **Observed:** at every delay the simulator is within about 12% of the GPU on pool failures. Its
  goodput is well inside the GPU's CI. It reproduces the rise in pool failures and the collapse of
  long-task completion with delay.
- **Not reproduced:** the GPU's worst seed at 10 s (seed 2: 18 against 12).
- **Conclusion:** the simulator is a usable screen for the control at 10 s, so a 10 s sensitivity
  arm in the simulator pilot is meaningful.
- **Untested:** the same check for the task-level baseline and for 0.025/s.

## 4. Observation vs interpretation

- **Observed:** every count, rate and CI above, from the cited files.
- **Interpretation:** that the 10 s goodput drop comes from more concurrently live agent tasks
  (Little's law, as the sweep header anticipates). Request-level FIFO turns that into larger aborts
  (more victims per abort, pool failures up). Task-level FIFO turns it into slot holding during
  tool delays (queueing, late tasks). Consistent with the data, not tested directly.
- **Speculation:** that under B at 10 s the gate's purges will cost noticeably more cache than at
  1 s. That the larger in-flight overshoot at aborts at 10 s (median about 18,500 against about
  17,300) reflects more idle context being purged before the abort fires.

## 5. Open questions

1. Does the in-flight-only consistency hold at **0.025/s** at long delays? It was not swept.
2. Does the **simulator** reproduce the 10 s control? Pool failures 60/126, 5.09 victims per abort,
   12.5% purged share. This is the separate fidelity check, and a 10 s pilot axis depends on it.
   **Answered in §3a** for pool failures, goodput and long-task completion: yes, within about 12%.
   Victims per abort and purged share were not compared.
3. Under B at 10 s, how large are the purged share and `cached_token_fraction` loss, and do they
   offset the abort savings? That would decide whether §4 option (b) is worth testing.
4. With 5 seeds, request-level 10 s offload − resident (+0.200 ± 0.473) is undetermined. Would
   more seeds be worth it, given that resident is kept regardless? Probably not for Phase 2's
   question.
5. Is N=4 still the best task-level N at 10 s, given that it becomes slot-bound? This matters only
   if H1's "beats the best tuned N" is evaluated at long delays.
