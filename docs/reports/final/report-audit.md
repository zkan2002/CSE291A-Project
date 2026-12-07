# Final report: internal audit

Internal working document, **not part of the submission**. It covers `docs/reports/final/final-report.pdf`,
which is copied unchanged to `submission/CSE291A-Final-Report.pdf`. Audit date: 2026-12-01; held-out evaluation rows updated 2026-12-06.

## 0. Sources of truth and how they were used

| Source | Location | Precedence and use |
| --- | --- | --- |
| Course project specification (Option 1, evaluation and scoring, deliverables) | `CSE 291A Fall 2026 Course Projects.pdf` (repo root) | Highest. Content requirements. |
| Grader formatting rules (4–6 pages excluding references, 10/12 pt, two columns, Times, 7 × 9 in block, numbered pages, legible figures, PDF only; Timeline and Milestones appendix required) | The task instructions for this report | Highest. Format requirements. |
| Sample high- and low-score reports | `CSE291A-Fall25-Final-Report-{High,Low}-Score.pdf` | Expected genre and structure only. |
| Project spec and decisions | GitHub issues #1, #11–#18; `docs/adr/0001–0005`; `GLOSSARY.md` | Design and decisions D1–D9. |
| Phase 1 | `docs/reports/phase1-report.tex`, `phase1-tables.md` (generated from raw data), `results/phase1/report-a/configurations.csv` | Phase 1 numbers. |
| Phase 2 write-ups | `docs/research/phase2-*.md`, `tool-delay-review.md`; branch `worktree-ttl-retained-arm` (`phase2-ttl-pilot-results.md`); branch `worktree-gpu-strict-diagnostic` (`gpu-strict-diagnostic-{plan,results}.md`) | Entry points only. Every number was re-checked against the raw outputs below. |
| Raw / frozen outputs (gitignored, main checkout `C:/CSE291A/project/results/`) | `phase2-sim-pilot/run1/score.txt`, `phase2-strict-pilot/run1/score.txt`, `phase2-ttl-pilot/run1/score.txt`, `gpu-strict-diag/extracted/run1/{analysis.txt,score-gpu.txt,sweep/report/metrics.md,checks.txt}`, `gpu-strict-diag/retune-n-d10-*.tar.gz` (`best-n.txt`, `stage-c/equivalence.txt`), `tool-delay/*.summary.txt` | Authoritative for every Phase 2 number. |

**Items in the brief that do not exist in the repository** (documented rather than invented):

- **No separate grading rubric or "report handoff" document.** The rubric content is the course spec's
  "Evaluation and scoring" and Option 1 "Evaluation and deliverables / Detailed assessment criteria".
  The closest handoff material is the result documents and the issue comments.
- **No official LaTeX template.** A custom `article` layout implements the rules and was verified (section 4).
- **No `scientific-writing` skill in this session.** The `latex-document` and `dataviz` guidance was used
  instead (palette validated with the dataviz validator).

## 1. Requirements-to-section compliance matrix

Status key: **Met**, **Met (disclosed gap)** (addressed honestly, but the underlying work was not done),
**Interpretation** (see section 2).

### Course specification: general (pp. 1–2)

| # | Requirement (spec text, condensed) | Where | Evidence | Status |
| --- | --- | --- | --- | --- |
| G1 | Report describes question, design, experimental setup, results, limitations | §1, §3, §4, §5, §6 | Section structure | Met |
| G2 | Phase 2: completed system, comparisons against appropriate baselines, explanation of results, reproducible artifacts | §3 (policies), §5.3–5.4, §6, §7 *Reproducibility* | Tables 2–3, Fig. 3 | Met. The full #16 grid was held by D4; a reduced, post-hoc held-out evaluation replaces it (§5.5, Table 4; scope in §6 (i)) |
| G3 | Dev workloads to design, separate evaluation workloads to assess | §4 *Statistics and pre-registration*; §6 (i) | Fresh dev seeds per screen; eval seeds untouched | Met: §5.5 uses the evaluation seed stream for the first time (sim eval seeds 1–30, GPU eval seeds 1–5), pre-registered at `5ff0d12` before any eval run. |
| G4 | Pin model, runtime, dataset, code versions | §3 *Runtime contract*, refs [1, 12, 13]; §7 branches | `configs/pins.toml` | Met |
| G5 | Account for setup/compilation; distinguish cold start from steady state | §4 *Protocol* ("Unloaded times, cold starts and setup are measured and reported separately") | `cold_start.csv` in every report | Met (briefly; details in the Phase 1 report) |
| G6 | Record failed runs and timeouts | §4 (every task within / late / failed); Table 3 (timeouts, pool); Table 1 (run counts) | Scorer asserts accounting per run; 0 failed attempts in every sweep | Met |
| G7 | Repeat stochastic experiments, report variability | §4 statistics; CIs throughout; Tables 2–3; Fig. 2 error bars | — | Met |
| G8 | Assessment: baseline reproduction and measurement quality | §5.1, Fig. 2, §4 environment (equivalence checks) | — | Met |
| G9 | Assessment: justification and implementation of the Phase 2 design | §3 *Footprint admission* (Eq. 1, D1–D3, TTL), §5.2 (164/164) | ADR-0005 | Met |
| G10 | Assessment: experimental controls and comparison quality | §4 (paired seeds, pinned build, equivalence, pre-registration, gate) | — | Met |
| G11 | Assessment: depth of analysis | §5.3–5.4 mechanism (Fig. 3, M1–M4), §6 | — | Met |
| G12 | Assessment: reproducibility and clarity | §7 *Reproducibility*; scripts | `scripts/final_report_figures.py` | Met (see open action A2: Phase 2 archives are not public) |

### Option 1 specifics

| # | Requirement | Where | Status |
| --- | --- | --- | --- |
| O1 | FIFO with fixed concurrency baseline; mix of short/long contexts and responses, multi-step tasks, controlled tool delays | §3 *Workload*, *Baselines* | Met |
| O2 | Instrument model requests and agent tasks | §4 *Metrics* | Met |
| O3 | Phase 1 metrics: completion time, queueing, tail latency, throughput, peak memory, failures/timeouts | §5.1 (summary), Table 3 (all metric types) | Met (Phase 1 detail kept to a summary; the full tables are in the Phase 1 report) |
| O4 | Effects of concurrency, context growth, idle periods on memory pressure | §5.1 (N, budget), §5.2 (tool delay) | Met |
| O5 | Whether retained context / reusable prefixes matter | §5.1 (caching off: 4.8× / 5.9×; offload no difference) | Met |
| O6 | Explanation of the dominant bottleneck | §5.1, §1 contribution (1) | Met |
| O7 | Phase 2 policy motivated by Phase 1 | §3 *Footprint admission* ("Three design decisions follow from the measurements"), §5.2 | Met |
| O8 | Compare against FIFO and the best fixed-concurrency baseline selected on dev workloads | §5.3–5.4 (A = request-level FIFO at N = 8, Phase 1's best N at 16k for request-level); §5.2 (re-tune at 10 s) | Met: §5.5 compares strict against both FIFO baselines at their tuned N, including the #17 re-tuned 10 s N (A = 4, T = 8), in simulation and on the GPU. |
| O9 | Cache-aware design must compare against a simple fixed cache policy | §5.1 (resident vs offload vs off) | The policy is not cache-aware. Resident is the fixed cache policy in every comparison. Met. |
| O10 | Evaluate changing arrival rates and workload mixes, including where the policy gives little benefit | §5.3 (two rates, two timing models, two delays; ties and regressions shown) | Met in simulation (two mixes, three rates, Poisson and bursty, two delays, two budgets; Table 4 shows where strict gives no benefit or loses). The GPU covers one operating point per delay (§6 (i)). |
| O11 | Report completed tasks, median and tail latency, throughput, peak memory, failure rates | Table 3 | Met |
| O12 | Gains do not come from skipping tasks, shortening outputs or reducing quality | §3 (`n_predict` fixed, EOS ignored); §4 (every task counted once) | Met |
| O13 | Account for policy overhead | §3 (< 40 µs), Table 3 (35 / 38 µs) | Met |
| O14 | Test whether long tasks are unfairly delayed | §5.1 (long tasks fail 99–100% under FIFO); Table 3 (long tasks 8/29 vs 24/29; short class 1.00 vs 0.57) | Met |
| O15 | Report connects observed behaviour to memory-management decisions | §5.4, §6 *Why footprint admission fails* | Met |
| O16 | "Strong submissions": explain the bottleneck; justify the policy from measurements; tuned simple baselines; reproducible end-to-end | §5.1, §5.2, §4, §7 | Met |

### Grader formatting and appendix rules

| # | Requirement | Verified value | Status |
| --- | --- | --- | --- |
| F1 | 4–6 single-spaced pages incl. figures and tables, excl. references | Body pp. 1–6; references pp. 6–7; appendices from p. 8 (excluded from the six pages, author's decision 2026-12-06) | Met (section 2) |
| F2 | 10-pt type on 12-pt leading | Log: `bodysize=10pt baselineskip=12.0pt` | Met |
| F3 | Two-column format | `twocolumn` class option, visual check | Met |
| F4 | Times Roman or similar body font | `newtxtext`: TeX Gyre Termes X (Times clone); figures in Times New Roman / STIX | Met |
| F5 | All text and figures within 7 in × 9 in block | `textwidth = 505.89 pt` (7 in); `textheight = 647.43 pt` (9 in − 3 pt, so last-line descenders also stay inside); top 1 in; pixel extent check PASS on all 8 pages | Met (page number placement, section 2) |
| F6 | Pages numbered | Centred footer, 0.4 in below the block | Met |
| F7 | Figures and tables legible in print | Section 5 | Met |
| F8 | PDF only | `submission/` holds exactly one `.pdf` | Met |
| F9 | Appendix "Project Timeline and Milestones" (mandatory) | Appendix A (timeline + Table 4) | Met |
| F10 | AI contribution disclosure / appendix | Appendix B (separate from A) | Met; the author must confirm the student-led statements (action A3) |
| F11 | "Your experience in doing the project (difficulties met, what you tried and spent a lot of time on but didn't work, what techniques/tricks worked well)" (grader, added 2026-12-05) | §7 *Project Experience*: three paragraphs (losing machine A and the equivalence test; what cost time without working; what worked well) | Met. Evidence in section 6a |

## 2. Interpretations adopted

1. **Do appendices count toward the 6-page limit?** The rule excludes only references and says nothing
   about appendices. The first version (Dec 1) took the strict reading and fitted body + appendices into
   pp. 1–6. On 2026-12-06 the author decided that the Timeline and Milestones and the AI Contribution
   Disclosure appendices are **outside** the six-page main body, so they now follow the references:
   - **Body:** pp. 1–6, ending with §8 Conclusion and *Reproducibility* on p. 6.
   - **References:** pp. 6–7.
   - **Appendices A and B:** from p. 8, on a new page; Appendix A opens with the full-width Table 5.

   The space this freed was used to restore material cut earlier to fit the strict reading (see
   section 7 below), not to add new claims.
2. **Page numbers sit outside the 9 in block.** They are centred 0.4 in below it, the usual placement
   for this block specification. All body text, figures and tables are inside the block (pixel check).
   If the grader counts the folio as "text", the alternative is a 9 in block that includes the footer.
   That would cost about 3 lines per page, which are available on page 7 only, so it would need about
   18 lines of cuts.
3. **"Final adopted methodology".** No Phase 2 policy passed its pre-registered selection rule, so no
   policy was "adopted" for deployment. The report presents strict footprint admission
   (`footprint_fifo`) as the developed mechanism and states that it did not qualify. The bypass and TTL
   variants are reported as ablations or repairs, not as abandoned work.

## 3. Verification of technical and numerical claims

Each row names the report location, the claim, the authoritative source checked, and the result.
"✓" means an exact match to the stated rounding.

| Report | Claim | Source checked | Result |
| --- | --- | --- | --- |
| Abstract, §5.4, Table 3 | GPU: FIFO 79/0/0/47, strict 48/53/19/6 of 126; within-SLO 79 → 48; pool 47 → 6 | `gpu-strict-diag/.../analysis.txt` §1 totals | ✓ |
| §5.4 | Mean B − A −0.775 [−1.481, −0.069]; sim −0.025; 1 agree / 4 reverse | `analysis.txt` §2 | ✓ (rounded to [−1.48, −0.07]) |
| Abstract, §5.4 | 87% (235/271) vs 4% (9/244); 228 of 244 losses in place | `analysis.txt` pooled M1 lines; strict lost 244/515 with 228 in place | ✓ |
| §5.4 | Prefill of lost context 4.2 s GPU vs 2.4 s sim, "mean of per-seed medians" | `analysis.txt`: "median prompt_s lost 4.184 … (mean of per-seed medians)"; sim 2.383 | ✓. **Inconsistency resolved:** `gpu-strict-diagnostic-results.md` says "median of per-seed medians". The frozen analysis says "mean"; the report follows the analysis. |
| §5.4 | Worst-seed mean admission wait 26.1 s vs 13.6 s | `analysis.txt` §3 (s6 strict 26.09 GPU, 13.58 sim) | ✓ |
| §5.4 | Sim FIFO 82 vs GPU FIFO 79 within SLO | `analysis.txt` totals | ✓ |
| Table 3 | Goodput 1.98 ± 0.89 / 1.20 ± 1.44; throughput 1.98 ± 0.89 / 2.53 ± 1.04; p50/p95 16/65 vs 93/292; wait 0.00/10.6; cached 0.79/0.36; peak VRAM 4412/4412; overhead 35/38 µs | `sweep/report/metrics.md` (C2 FIFO, C1 strict) | ✓ (wait 0.001 shown as 0.00; overhead 35.075 / 37.721) |
| Table 3 | Returning lost 1/406 vs 244/515; long tasks 8/29 vs 24/29 | `score-gpu.txt` | ✓ |
| Table 3 | Short–short–few SLO attainment 1.00 vs 0.57 | `metrics.md` By task class (C2 1.000, C1 0.573) | ✓ |
| §6 | 6 under-budget GPU aborts; 8,850–13,850 idle tokens | `gpu-strict-diagnostic-results.md` §5 (post hoc, from `kv.jsonl`) | Taken from the write-up; not recomputed. The raw `kv.jsonl` is in the verified archive. Labelled post hoc in the report. |
| Fig. 3c | Loss by wait bin GPU 6/240, 3/4, 28/40, 207/231; sim 6/295, 6/13, 46/59, 205/231 | `analysis.txt` (parsed by the figure script) | ✓ |
| Fig. 3b | Per-seed GPU/sim B − A | `analysis.txt` §2 (parsed) | ✓ |
| Fig. 3a, §5.3 | r = −0.88 over 30 seeds; 14 regressions, 6 ties at 0.05/s | `phase2-strict-pilot/run1/score.txt` (parsed; r recomputed by the script) | ✓ |
| Table 2 | Every pooled CI, per-rate and copy value for #15, #18, TTL, plus B − A on seeds 36–65 | The three `score.txt` files (pooled, per-rate and sensitivity lines) | ✓. CIs rounded to 2 dp; per-rate 0.325 → 0.33, 0.175 → 0.18, 0.188 → 0.19 (round half up) |
| §5.3 | Strict at 0.025/s +0.188 ± 0.119; 0.05/s −0.325 ± 0.368, CI [−0.693, +0.043] (worded as a lower mean that failed the rule, not "hurts"; the power argument was removed 2026-12-06); 241 pool → 228 late + 91 timeouts | `phase2-strict-pilot-results.md` §2, §4; `score.txt` | ✓ |
| §5.3 | Worst seeds: queueing 14–32 s, cached 0.06–0.08, 82–92% lost | Results §5 | ✓ (a first draft said 0.05–0.08; corrected) |
| §5.3 | Post-hoc copy CIs [+0.18, +0.38], [+0.52, +0.81] | Results §7 (+0.281 [+0.180, +0.382]; +0.667 [+0.519, +0.814]) | ✓ |
| §5.3 | Zero pool failures in every sim run of strict; in-flight ≤ 16,350; every long task completed | #15 §7, #18 §8, TTL §7; long tasks 17/17, 37/37, 99/99, 194/194, 85/85, 174/174 | ✓ |
| §5.3 | TTL: queueing 3.80 → 4.63 s; cached +0.4 pts; losses 81–88% queued vs 0.8–1.9% not queued; up to 39,800 tokens | TTL results §2, §6 | ✓ |
| §3 | TTL = p90 tool delay = 1.90 s at a 1 s median | TTL plan line 51 (`median·exp(1.2816σ)`, σ = 0.5 → 1.898 s); 18.98 s at 10 s | ✓ |
| §3 | Calibration 0.017 s/output token, 0.00048 s/uncached prompt token; sim 13/56, 37/126 vs GPU 12/56, 41/126 | `phase2-pilot-plan.md` §2 | ✓ |
| §3, Eq. 1 | Gate formula, stop at first failing request | `src/agentserve/policy.py` `FootprintFifo._select` | ✓ (also `|F| < N` via `_free`) |
| §4 | Equivalence ratios 1.039, 1.003, 1.014 | Phase 1 report; `tool-delay` summary; `retune-n-d10/stage-c/equivalence.txt` | ✓ |
| §5.1 | N = 4 16k 2.73 ± 0.53, pool 48%; 6.4 ± 1.4 aborts × 3.8 victims; 52% mean footprint; 32k N = 4 1.12 ± 0.51 (timeout 40%); 32k N = 16 3.12 ± 1.18 (pool 44%); caching off 4.8× / 5.9×; 84 → 70 → 46%; long many-step 99–100% | `phase1-tables.md`; Phase 1 report §2 | ✓ |
| Fig. 2 | Goodput and failure shares vs N | `results/phase1/report-a/configurations.csv` (parsed); values printed by the script match `phase1-tables.md` | ✓ |
| §5.2 | 80 runs; ≤ 4 s indistinguishable; 10 s drop 0.33–0.68 (= 0.325–0.675); pool 41 → 60; victims 3.73 → 5.09; queueing +6.6 s | `tool-delay-review.md` findings 3–4 | ✓ |
| §5.2 | 164/164 aborts with in-flight alone over budget (drain included) | Review finding 1 | ✓. **Inconsistency resolved:** issue #12 says "154 of 154", which excludes drain-period aborts (review S1). The report uses the drain-inclusive 164 and says so. |
| §5.2 | Best N at 10 s, 0.1/s, 16k: request-level 4, task-level 8 | `retune-n-d10/best-n.txt` | ✓ (1 s values: request 8, task 4 from Phase 1) |
| Table 1 | Run counts 200, 60 + 20, 100, 90, 360, 540, 10 + 10 | Phase 1 README; tool-delay summary; #17 checks; the three results docs; `checks.txt` | ✓ (gate/pressure runs excluded, as the caption implies) |
| App. B | 92 of 94 non-merge commits carry the Claude trailer | `git log --all --no-merges` (94 commits; 2 without: "Initial commit", "update project pdf") | ✓ |

**Claims labelled as hypothesis, not finding:** that the simulator's fixed per-token prefill
underestimates long re-prefills (§6), and the cause of the 6 under-budget aborts (§6). Both are
worded as such.

**Results not omitted:**
- strict's positive estimate on Screen 3's seeds (Table 2, starred row, added during the audit);
- strict's positive copies (§5.3);
- strict completing more tasks in total and more long tasks on the GPU (§5.4, Table 3).

## 4. Formatting verification (compiled PDF)

| Check | Method | Result |
| --- | --- | --- |
| Page size | `pdfinfo` | US letter, 612 × 792 pt |
| Total pages | `pdfinfo` | 7 |
| Page map | `pdftotext` per page | Body: pp. 1–6 top (§7 Project Experience and §8 Conclusion on p. 5; Reproducibility at the top of p. 6). Appendices A and B with Table 4: p. 6. References: p. 7 only. |
| Body font size / leading | `\typeout` in the log (`LAYOUTCHECK`) | 10 pt / 12.0 pt |
| Font family | `LAYOUTCHECK family=ntxtlf`; `pdffonts` | TeX Gyre Termes X (Times); 16 fonts, all embedded and subset; no Type 3 (`\textmu` bitmaps replaced by `\upmu`) |
| Text block | `LAYOUTCHECK` + `scripts/final_report_pdf_check.py` (100 dpi ink extents, 1 px anti-alias tolerance) | 7 in × (9 in − 3 pt); PASS on all pages; ink extent x 0.74–7.76 in, y 1.00–10.00 in; only the page number below |
| Microtype protrusion | Disabled | It pushed punctuation about 1 pt into the margin |
| Overfull / underfull | `final-report.log` | 0 overfull boxes; remaining underfull warnings are ragged table cells (harmless) |
| Unresolved references / citations | log grep `undefined` | 0 |
| Column layout | Visual | Two columns, 0.25 in gutter; full-width floats (Fig. 3, Table 4) span both |
| Float order | Visual | Fig. 1 → 2 → 3 and Table 1 → 4 numbered in order of first reference; each float on or near its discussion |

## 5. Figure and table print legibility

Assessed at 110–150 dpi renders and from the PDF scale factors.

| Item | Printed size | Smallest text at print | Assessment |
| --- | --- | --- | --- |
| Fig. 1 (TikZ) | Column width | `\scriptsize` 7 pt | Legible; arrow labels no longer collide with boxes |
| Fig. 2 | 3.38 in (scale ×1.06) | Ticks 7.9 pt; in-plot labels 6.9 pt | Legible. Markers and dashes encode baseline and cause without colour. |
| Fig. 3 | 7.0 in (scale ×1.03) | Ticks 7.7 pt; bar counts 6.7 pt | Legible. GPU solid vs simulator hatched, so readable in greyscale. |
| Tables 1–3 | Column width, `\small` (9 pt) | 9 pt | Legible |
| Table 4 | Text width, `\small` | 9 pt | Legible; ragged-right cells |

Colour: Okabe-Ito blue `#0072B2` and vermillion `#D55E00`. The dataviz validator passes CVD
separation (ΔE 12.4 worst protan), normal-vision separation and contrast. Its only fail is the neutral
grey zero line, which is deliberately achromatic and is not a series colour.

## 6. Timeline and milestone evidence (Appendix A)

| Item | Evidence |
| --- | --- |
| Repo created Oct 1 | First commit "Initial commit" 2026-10-01 |
| Spec #1 and harness tickets #2–#10, Oct 13–14 | Issue created/closed dates; commits of 2026-10-13 |
| RunPod move, Stages A1/A2/B/D, ADR-0003/0004, Oct 18–22 | Commits 2026-10-18 … 10-22 |
| Phase 1 report and data release Nov 4; #1 and #11 closed Nov 4 | Commits 2026-11-04; release `phase1-data` 2026-11-04 |
| Phase 2 design Nov 26–27 (survey, D1–D5, ADR-0005, tool-delay sweep, D6–D9) | Commits 2026-11-26/27; #12 results comment |
| Screens 1–3 pre-registered and run Nov 27 | Pre-registration commits precede result commits (e.g. 2a87d2e → b8b495b; 9e5247a → c080d94); `commit.txt` in each run |
| #17 finished 22:14 UTC Nov 29; GPU diagnostic pre-registered Nov 29, run 23:24–02:12 UTC | `gpu-strict-diagnostic-results.md` §1; `retune-n-d10` checks |
| #16 not run | #16 comment: held per D4 |

Commit dates are US Pacific; issues #13–#18 were filed on 2026-11-28 UTC, which is 2026-11-27 evening
Pacific. The Phase 1 *submission* date is not recorded anywhere in the repository. The report says so
rather than assuming it.

## 6a. Project Experience evidence (§7, added 2026-12-05)

| Claim in §7 | Evidence |
| --- | --- |
| Plan was one pod, re-measure everything if it changed | ADR-0003 ("if the pod is replaced, the baselines and the tuned N are re-measured on the new one") |
| Machine A's host rebooted, was reported failed; 102 runs complete; re-running would take most of the remaining time | ADR-0004, paragraph 1 |
| Reboot cost only the run in progress | `docs/sweeps.md` "Crashes and checkpoints"; README asset table ("1 run killed by a host reboot") |
| Equivalence test: same seeds on one of A's configurations, median per-task unloaded ratio within ±5%, every headline metric within A's 95% CI; B passed at 1.039, about 4% slower | ADR-0004; `agentserve.equivalence`; Phase 1 report |
| Pooling rules: no configuration spans machines, per-machine SLOs | ADR-0004 bullets 2–3 |
| Gate on every later pod: 1.003 (tool-delay pod), 1.014 (machine C) | `tool-delay/*.summary.txt`; `retune-n-d10/stage-c/equivalence.txt` |
| Phase 2 reused Phase 1 baselines | Tool-delay sweep's 1 s point = 20 matched machine-B runs (#12); ADR-0004 last line |
| Desktop GPU shared, which skewed latency and unloaded times; Windows spilled CUDA memory into RAM | ADR-0003 |
| Pod build iterations (toolchain path, GPU architecture flags) | Commits 2026-10-18 "put nvcc on PATH …", "pass the GPU's compute capability instead of CUDA arch 'native'" |
| Three screens, 990 runs; more seeds turned a gain into a loss; TTL made it worse | 90 + 360 + 540 runs; #15 +0.250 → #18 −0.069; TTL D − B −0.065 |
| "Ten GPU runs told us more than the three screens" | Interpretation (author's experience), worded as such |
| Launcher bug, about 70 minutes of idle pod | GPU-diagnostic results §1 |
| Techniques (i)–(v) | Pilot findings; workload design (`docs/workload.md`); pre-registration commits; `scripts/*-sweep.sh` / `gpu-strict-diagnostic.sh` (equivalence gate, verified archive) |
| Timeline: "Oct 19, machine A's host failed" | Inferred from machine A's archive name `pod-results-2026-10-19.tar.gz` and the 2026-10-19 commit adding machine B's equivalence check. The exact hour is not recorded. |

**Page-budget changes made to fit §7** (no mandatory content removed):
- The equivalence details moved from §4 to §7, and §4 now cross-references it.
- Future work was folded into the Discussion paragraphs it belongs to.
- The milestone table was compacted, with the same rows except that harness rows #1–#10 were merged. Its input moved into the body source so that it floats onto page 6.
- Wording was tightened in the abstract, introduction, related work, §5 and the appendices.
- Fig. 2's height was reduced from 1.55 in to 1.45 in. Its font sizes are unchanged, and the plotted values were re-verified as identical.

## 7. AI disclosure evidence (Appendix B)

| Statement | Evidence |
| --- | --- |
| Student chose Option 1, solo project, unmodified-runtime constraint | Issue #1 ("I'm doing CSE 291A Option 1 … on my own"; "in front of an **unmodified** llama-server") |
| Decisions D1–D9 "settled with the researcher" | #13 "Implementation Decisions: Settled with the researcher"; plan §8; ADR-0005 |
| Follow-ups handed back "for the researcher to decide" | Last sections of #15, #18, TTL and GPU-diagnostic results |
| Claude implemented most code, ran analyses, drafted write-ups | Phase 1 report AI statement; commit trailers |
| Corrections (2)–(4) | `tool-delay-review.md` S1; #13 Further Notes; GPU-diagnostic results §1 |

Not claimed: student authorship of any specific file. The tool-delay overflow script is called "the
user's script" in the review, but its commit carries a Claude trailer, so its authorship is ambiguous.

## 8. Unresolved items, assumptions and actions for the author

| ID | Item | Severity | Action |
| --- | --- | --- | --- |
| A1 | **Held-out GPU evaluation (#16) was never run**, so the Phase 2 conclusions rest on development workloads only. Bursty arrivals and the held-out mix were not evaluated. | Substantive gap against spec G3/O10 | Disclosed in the abstract wording ("development seeds"), §6 (i), and Table 4. It cannot be fixed in the report. |
| A2 | **Phase 2 raw data are not public.** Simulator runs, tool-delay, #17 and GPU-diagnostic archives exist only in `results/` (local) and on the RunPod volume. | Reproducibility (spec: "submit … raw measurements") | Recommended: publish a `phase2-data` release with the archives and their SHA-256s, and merge or keep pushed the two branches named in §7. Not done here, because publishing is outward-facing and needs the author's decision. |
| A3 | Appendix B states the author's decisions and responsibility. | Accuracy of attribution | The author should confirm these statements before submitting. |
| A4 | Author line "Zhe Kan" taken from the git identity and the Phase 1 report. | Minor | Confirm the name and format. |
| A5 | Appendix page-count interpretation (section 2.1) and folio placement (section 2.2). | Format | Both resolved conservatively; no action unless the grader rules otherwise. |
| A6 | `docs/research/gpu-strict-diagnostic-results.md` says "median of per-seed medians" where the frozen analysis says "mean". | Doc inconsistency in an unmerged branch | The report uses "mean". The branch doc was not edited (out of scope). |
| A7 | Issue #12's "154 of 154" vs review's "164 of 164". | Doc inconsistency | The report uses 164 (drain included) and states the scope. |

## 9. Deliverables

| File | Kind | Note |
| --- | --- | --- |
| `submission/CSE291A-Final-Report.pdf` | **Submission** | The only file in `submission/`; byte-identical to `docs/reports/final/final-report.pdf` |
| `docs/reports/final/final-report.tex`, `appendix.tex`, `references.bib` | Source | Build: `cd docs/reports/final && latexmk -pdf final-report.tex` |
| `docs/reports/final/figures/*.pdf` | Vector figures | From `scripts/final_report_figures.py --results <main checkout>/results` |
| `scripts/final_report_pdf_check.py` | Verification | Text-block ink check |
| `docs/reports/final/report-audit.md` | This audit | Internal, not submitted |

## 10. Readiness assessment

- **Formatting:** every mandatory rule is satisfied and machine-checked. The two interpretation points
  are documented in section 2.
- **Content:** every course and Option 1 requirement is addressed. One substantive requirement is
  addressed only by disclosure, not by data: held-out evaluation workloads (A1). The report states this
  plainly rather than implying otherwise.
- **Numbers:** every quantitative claim in the report was traced to a frozen output, or, for the six
  under-budget aborts, to a post-hoc write-up whose raw data are in a verified archive.

**Verdict: ready to submit after the author confirms A3 and A4.** A2 (publishing the Phase 2 data
release) is strongly recommended before submission, because the course asks for raw measurements
supporting the claims.


## Held-out evaluation (added 2026-12-06)

Sources: `docs/research/heldout-eval-plan.md` (pre-registration, `5ff0d12`) and
`docs/research/heldout-eval-results.md`. The raw outputs are gitignored, in the
`worktree-heldout-eval` checkout:

- `results/heldout-sim/score-{heldout,fewheavy}.{txt,json}`, archived as
  `results/heldout-sim-5ff0d12.tar.gz`, SHA-256 `04f28ca2…0820855`;
- `results/heldout-gpu-archive/score-gpu.txt` and the pod archive
  `heldout-eval-unevxjkg0hrfgs-20261206T180207Z.tar.gz`, SHA-256 `494430da…623ef6`, verified on the
  desktop against the archive checksum and the per-file manifest.

| Where | Claim | Source | Check |
| --- | --- | --- | --- |
| Table 4, sim rows | 16 S−best means; bold where the CI excludes 0 | `score-{heldout,fewheavy}.json` | ✓ every cell |
| Table 4, 32k row | 0/1/2, 2/0/1, 0/0/3, 2/0/1 | same | ✓ |
| §5.5 | 6 of 14 above 0 and 5 below (held-out mix); few-heavy 6 above, 1 below | `score-*.txt` SUMMARY | ✓ |
| §5.5 | 60% vs 0.2% lost context; 10.7 s queueing (16k, 0.05/s, 1 s) | `score-heldout.txt` (2617/4336, 5/3136, 10.72 s) | ✓ |
| §5.5, abstract | GPU 10 s: +0.60 [−0.03, +1.23], 4/1/0; vs T +0.98 → [+0.37, +1.58]; pool 48 → 6, 18 late | `score-gpu.txt` | ✓ |
| §5.5, abstract | GPU 1 s: −0.53 [−1.18, +0.13] vs T; S−A worse on 4 of 5 seeds | `score-gpu.txt` | ✓ |
| §5.5 | Simulator overestimates strict's advantage by 0.55 (1 s) and 0.43 (10 s), opposite sign at 1 s | `score-gpu.txt` (−0.525 vs +0.025; +0.600 vs +1.025) | ✓ |
| Table 4, Sim row | +0.03; +1.03 bold (CI [+0.49, +1.56]) | `score-gpu.txt` counterpart lines | ✓ |
| §7 | Stage C ratio 1.012, EQUIVALENT | `stage-c/equivalence.txt` in the pod archive | ✓ |
| App. B | 113 of 115 non-merge commits with a Claude trailer | `git log --no-merges` over all project branches, counted with this commit | ✓ |

## 7. Restored after the appendices moved (2026-12-06)

Moving Appendices A and B after the references freed about a column of the six-page body. Material
cut earlier only for space was restored, checked against the original Dec 1 text by a word diff:

- **Introduction:** "A policy cannot pause a request once admitted"; the harness components.
- **Related work:** "so an overflow cannot be undone".
- **Design:** the attribution "Phase 1 found" for D1; the simulator's determinism and why it matters.
- **Methodology:** the Protocol and Environment wording.
- **§5.1:** "not sustained occupancy". ("Tuning reaches a plateau" was restored, then replaced on 2026-12-06 by the paired comparison: N=4 − N=2 = +2.15 [+1.75, +2.55], N=4 − N=8 = +0.15 [−0.20, +0.50], from `results/phase1/report-a/runs.csv`.)
- **§5.2:** "which only an intervention can test".
- **§5.3:** the TTL's structural reason, and the proxy's belief about retained context.
- **§5.4:** why the diagnostic was run; VRAM and policy overhead.
- **§5.5:**
  - the comparator favours the baseline;
  - the few-heavy gain at 32k, 0.1/s, 10 s;
  - Stage C 1.012;
  - 345/606 returning steps that lost their context;
  - the gaps of 0.55 and 0.43 tasks/min.
- **§6:**
  - KV-occupancy telemetry;
  - "Our hypothesis, not yet tested", plus the held-out GPU evidence for it;
  - the full scope of threat (i) and the wording of threat (iii).
- **§7:** the full Project Experience text. "More seeds turned an inconclusive gain into a loss" was
  rewritten to match the corrected Screen 2 claim.
- **§8:** the explicit branch names.
- **Figures 2 and 3:** full width again.
- **Appendices:** the fuller timeline, "How the milestones shaped the outcome", the full AI disclosure,
  and separate milestone rows in `\small`.

**Not restored:**
- the Dec 1 text that has since been corrected ("hurts", "not a power problem", "held / not held",
  "rises steadily", "fixed across the comparisons");
- "roughly twice as long", which repeats the 4.2 s against 2.4 s figures.
