"""Frozen analysis of the GPU strict-footprint diagnostic (docs/research/gpu-strict-diagnostic-plan.md).

    python -m uv run python scripts/gpu_strict_diagnostic.py GPU_SWEEP_DIR SIM_SWEEP_DIR

GPU_SWEEP_DIR is the diagnostic's sweep (configs/gpu-strict-diagnostic.toml) on the real
llama-server; SIM_SWEEP_DIR its simulator counterpart (configs/gpu-strict-diagnostic-sim.toml),
which reproduces #18's runs of the same configurations. Both have the same 10 sweep runs: request-
level FIFO (A) and strict footprint admission (B) at 0.05 tasks/s on dev seeds 6-10.

Prints, for every seed and both runtimes:
1. outcomes, from #18's fixed scorer (scripts/phase2_pilot_score.py score_run): agent tasks
   within SLO, late, timed out, failed with pool_exhausted (and any other failure), SLO-goodput;
2. the paired B - A SLO-goodput on the GPU beside the same seed's simulator B - A, with its
   direction (agree / reverse / tie);
3. the mechanism check over returning requests (plan section 4), with every denominator:
   queue wait, cache losses for queued and not-queued requests, and the runtime's own prefill
   time (prompt_s), plus the proxy-observed admission-to-first-token time;
4. sweep attempts that failed or were interrupted, and telemetry gaps found in the records.

Nothing is dropped: a missing sweep run is listed and exits 1. It refuses split = "eval" runs.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from phase2_pilot_score import _T95, score_run  # noqa: E402  (#18's fixed scorer)

from agentserve.analysis import MetricWindow, read_jsonl  # noqa: E402

FIFO, STRICT = "request_level_fifo", "footprint_fifo"
SEEDS = (6, 7, 8, 9, 10)
RATE = 0.05
QUEUED_S = 1.0           # frozen: a returning request is "queued" if it waited > 1.0 s for admission
CACHE_SLACK = 64         # frozen: #18's P3.1 rule (cached < previous prompt + output - 64)
WAIT_BINS = ((0.0, 0.1), (0.1, 1.0), (1.0, 5.0), (5.0, math.inf))  # descriptive only


def run_name(policy: str, seed: int) -> str:
    return f"{policy}-n8-b16384-r{RATE:g}-resident-s{seed}"


def returning(run_dir: Path) -> list[dict]:
    """Returning requests: successful model requests at step >= 1 of a measured agent task whose
    previous step succeeded (#18's "later steps"), each with its previous step and whether its
    slot was used by another agent task between the two (``reassigned``)."""
    window = MetricWindow.recorded(run_dir)
    measured = {t["task_id"] for t in read_jsonl(run_dir / "tasks.jsonl") if window.contains(t["arrived_s"])}
    reqs = read_jsonl(run_dir / "requests.jsonl")
    by_key = {(r["task_id"], r["step"]): r for r in reqs}
    out = []
    for (tid, step), q in by_key.items():
        p = by_key.get((tid, step - 1))
        if tid not in measured or step < 1 or not p or q["error"] is not None or p["error"] is not None:
            continue
        lost = (q["n_cached_tokens"] or 0) < p["n_prompt_tokens"] + p["n_output_tokens"] - CACHE_SLACK
        reassigned = q["slot"] != p["slot"] or any(
            r["task_id"] != tid and r["slot"] == q["slot"] and r["admitted_s"] is not None
            and p["completed_s"] <= r["admitted_s"] <= q["admitted_s"] for r in reqs)
        out.append({
            "wait_s": q["admitted_s"] - q["arrived_s"],
            "lost": lost,
            "reassigned": reassigned,
            "uncached": q["n_prompt_tokens"] - (q["n_cached_tokens"] or 0),
            "prompt_s": q.get("prompt_s"),
            "to_first_token_s": None if q["first_token_s"] is None else q["first_token_s"] - q["admitted_s"],
        })
    return out


def _med(xs):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else math.nan


def _frac(k: int, n: int) -> str:
    return f"{k}/{n}" + (f" ({100 * k / n:.0f}%)" if n else "")


def mechanism(rs: list[dict]) -> dict:
    q = [r for r in rs if r["wait_s"] > QUEUED_S]
    nq = [r for r in rs if r["wait_s"] <= QUEUED_S]
    return {
        "n": len(rs), "n_queued": len(q), "mean_wait_s": statistics.fmean(r["wait_s"] for r in rs) if rs else math.nan,
        "lost": sum(r["lost"] for r in rs),
        "lost_q": sum(r["lost"] for r in q), "n_q": len(q),
        "lost_nq": sum(r["lost"] for r in nq), "n_nq": len(nq),
        "lost_in_place": sum(r["lost"] and not r["reassigned"] for r in rs),
        "lost_reassigned": sum(r["lost"] and r["reassigned"] for r in rs),
        "prompt_mean": statistics.fmean(ps) if (ps := [r["prompt_s"] for r in rs if r["prompt_s"] is not None])
        else math.nan,
        "prompt_med_q": _med(r["prompt_s"] for r in q), "prompt_med_nq": _med(r["prompt_s"] for r in nq),
        "prompt_med_lost": _med(r["prompt_s"] for r in rs if r["lost"]),
        "prompt_med_kept": _med(r["prompt_s"] for r in rs if not r["lost"]),
        "ttft_med_q": _med(r["to_first_token_s"] for r in q), "ttft_med_nq": _med(r["to_first_token_s"] for r in nq),
        "uncached_med_q": _med(r["uncached"] for r in q), "uncached_med_nq": _med(r["uncached"] for r in nq),
        "missing_prompt_s": sum(r["prompt_s"] is None for r in rs),
        "bins": [(lo, hi, [r for r in rs if lo < r["wait_s"] <= hi or (lo == 0.0 and r["wait_s"] <= hi)])
                 for lo, hi in WAIT_BINS],
    }


def _sign(x: float) -> int:
    return (x > 0) - (x < 0)


def direction(gpu: float, sim: float) -> str:
    g, s = _sign(gpu), _sign(sim)
    if g == 0 or s == 0:
        return "tie" + (" (both)" if g == s else " (GPU)" if g == 0 else " (sim)")
    return "agree" if g == s else "REVERSE"


def _ci(xs: list[float]) -> tuple[float, float]:
    m = statistics.fmean(xs)
    return m, (_T95[len(xs) - 1] * statistics.stdev(xs) / math.sqrt(len(xs))) if len(xs) > 1 else math.nan


def load(sweep_dir: Path, label: str) -> tuple[dict, list[str]]:
    runs, missing = {}, []
    for seed in SEEDS:
        for pol in (FIFO, STRICT):
            d = sweep_dir / "runs" / run_name(pol, seed)
            if not (d / "tasks.jsonl").is_file():
                missing.append(f"{label}: {d.name}")
                continue
            cfg = json.loads((d / "config.json").read_text())
            if cfg["run"].get("split", "dev") != "dev":
                sys.exit(f"refusing {d}: split={cfg['run'].get('split')!r} (development workloads only)")
            runs[(pol, seed)] = (score_run(d), mechanism(returning(d)), cfg)
    return runs, missing


def attempts(sweep_dir: Path) -> list[str]:
    path = sweep_dir / "sweep.jsonl"
    if not path.is_file():
        return [f"(no {path})"]
    return [f"{e.get('run')}: {e.get('status')} {e.get('error', '')}".rstrip()
            for e in read_jsonl(path) if e.get("status") not in ("complete", "skipped")]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("gpu", type=Path)
    ap.add_argument("sim", type=Path)
    a = ap.parse_args()
    gpu, miss_g = load(a.gpu, "GPU")
    sim, miss_s = load(a.sim, "sim")
    for m in miss_g + miss_s:
        print(f"MISSING {m}")
    kinds = {cfg["runtime"]["kind"] for _, _, cfg in gpu.values()} | {"?"} if gpu else {"?"}
    print(f"GPU runtime kind(s): {sorted(kinds - {'?'})}; sim runtime kind(s): "
          f"{sorted({cfg['runtime']['kind'] for _, _, cfg in sim.values()})}")

    print("\n## 1. Outcomes per seed (measured agent tasks = within SLO + late + failed)")
    print("runtime  seed  arm     tasks  within  late  timeout  pool_exh  other_fail  SLO-goodput")
    for label, runs in (("GPU", gpu), ("sim", sim)):
        for seed in SEEDS:
            for pol, short in ((FIFO, "FIFO"), (STRICT, "strict")):
                if (pol, seed) not in runs:
                    continue
                s = runs[(pol, seed)][0]
                other = s["failed"] - s["pool"] - s["timeout"]
                print(f"{label:7s}  {seed:4d}  {short:6s}  {s['tasks']:5d}  {s['within']:6d}  {s['late']:4d}"
                      f"  {s['timeout']:7d}  {s['pool']:8d}  {other:10d}  {s['goodput']:11.3f}")
    for label, runs in (("GPU", gpu), ("sim", sim)):
        tot = {p: {k: sum(runs[(p, s)][0][k] for s in SEEDS if (p, s) in runs)
                   for k in ("tasks", "within", "late", "timeout", "pool", "failed")} for p in (FIFO, STRICT)}
        print(f"{label} totals: FIFO {tot[FIFO]}; strict {tot[STRICT]}")

    print("\n## 2. Paired strict - FIFO SLO-goodput (tasks/min), GPU beside the same seed's simulator run")
    print("seed  GPU B-A  (within B-A)  sim B-A  (within B-A)  direction")
    dg, ds = [], []
    for seed in SEEDS:
        if not all(k in r for r in (gpu, sim) for k in ((FIFO, seed), (STRICT, seed))):
            print(f"{seed:4d}  incomplete pair")
            continue
        g = gpu[(STRICT, seed)][0]["goodput"] - gpu[(FIFO, seed)][0]["goodput"]
        s = sim[(STRICT, seed)][0]["goodput"] - sim[(FIFO, seed)][0]["goodput"]
        gw = gpu[(STRICT, seed)][0]["within"] - gpu[(FIFO, seed)][0]["within"]
        sw = sim[(STRICT, seed)][0]["within"] - sim[(FIFO, seed)][0]["within"]
        dg.append(g)
        ds.append(s)
        print(f"{seed:4d}  {g:+7.3f}  ({gw:+4d})        {s:+7.3f}  ({sw:+4d})        {direction(g, s)}")
    if len(dg) >= 2:
        for label, xs in (("GPU", dg), ("sim", ds)):
            m, hw = _ci(xs)
            neg, pos = sum(x < 0 for x in xs), sum(x > 0 for x in xs)
            print(f"{label}: mean B-A {m:+.3f} [95% CI {m - hw:+.3f}, {m + hw:+.3f}] over n={len(xs)} pairs; "
                  f"{pos} positive, {neg} negative, {len(xs) - pos - neg} ties")
        dirs = [direction(g, s) for g, s in zip(dg, ds)]
        print(f"directions: {sum(d == 'agree' for d in dirs)} agree, {sum(d == 'REVERSE' for d in dirs)} reverse, "
              f"{sum(d.startswith('tie') for d in dirs)} ties")

    print(f"\n## 3. Mechanism: returning requests (queued = admission wait > {QUEUED_S:g} s; lost = cached < "
          f"previous prompt + output - {CACHE_SLACK})")
    print("runtime  seed  arm     returning  queued  mean_wait_s  lost(all)  lost|queued  lost|not-queued"
          "  in-place/reassigned  prompt_s med q / not-q  first-token med q / not-q  uncached med q / not-q")
    for label, runs in (("GPU", gpu), ("sim", sim)):
        for seed in SEEDS:
            for pol, short in ((FIFO, "FIFO"), (STRICT, "strict")):
                if (pol, seed) not in runs:
                    continue
                m = runs[(pol, seed)][1]
                print(f"{label:7s}  {seed:4d}  {short:6s}  {m['n']:9d}  {m['n_queued']:6d}  {m['mean_wait_s']:11.2f}"
                      f"  {_frac(m['lost'], m['n']):>9s}  {_frac(m['lost_q'], m['n_q']):>11s}"
                      f"  {_frac(m['lost_nq'], m['n_nq']):>15s}  {m['lost_in_place']:>8d}/{m['lost_reassigned']:<10d}"
                      f"  {m['prompt_med_q']:8.3f} / {m['prompt_med_nq']:<8.3f}"
                      f"  {m['ttft_med_q']:10.3f} / {m['ttft_med_nq']:<10.3f}"
                      f"  {m['uncached_med_q']:6.0f} / {m['uncached_med_nq']:<6.0f}")
    print("\nPooled over seeds, strict arm (M1, M2) and strict vs FIFO (M3, M4):")
    for label, runs in (("GPU", gpu), ("sim", sim)):
        ms = {p: [runs[(p, s)][1] for s in SEEDS if (p, s) in runs] for p in (FIFO, STRICT)}
        b = ms[STRICT]
        if not b:
            continue
        lq, nq = sum(m["lost_q"] for m in b), sum(m["n_q"] for m in b)
        lnq, nnq = sum(m["lost_nq"] for m in b), sum(m["n_nq"] for m in b)
        print(f"{label} M1 strict loss rate queued {_frac(lq, nq)} vs not queued {_frac(lnq, nnq)}: "
              f"{'queued higher' if nq and nnq and lq / nq > lnq / nnq else 'NOT higher' if nq and nnq else 'n/a'}")
        pq = sum(1 for m in b if m["prompt_med_q"] > m["prompt_med_nq"])
        valid = sum(1 for m in b if not (math.isnan(m["prompt_med_q"]) or math.isnan(m["prompt_med_nq"])))
        print(f"{label} M2 strict median prompt_s queued > not queued in {pq} of {valid} seeds with both groups")
        m3 = sum(1 for s in SEEDS if (STRICT, s) in runs and (FIFO, s) in runs
                 and runs[(STRICT, s)][1]["lost"] / max(runs[(STRICT, s)][1]["n"], 1)
                 > runs[(FIFO, s)][1]["lost"] / max(runs[(FIFO, s)][1]["n"], 1))
        m4 = sum(1 for s in SEEDS if (STRICT, s) in runs and (FIFO, s) in runs
                 and runs[(STRICT, s)][1]["prompt_mean"] > runs[(FIFO, s)][1]["prompt_mean"])
        npair = sum(1 for s in SEEDS if (STRICT, s) in runs and (FIFO, s) in runs)
        print(f"{label} M3 strict loss rate > FIFO's in {m3} of {npair} seeds; "
              f"M4 strict mean returning prompt_s > FIFO's in {m4} of {npair} seeds ("
              + ", ".join(f"s{s} {runs[(STRICT, s)][1]['prompt_mean']:.3f} vs {runs[(FIFO, s)][1]['prompt_mean']:.3f}"
                          for s in SEEDS if (STRICT, s) in runs and (FIFO, s) in runs) + ")")
        for p, short in ((FIFO, "FIFO"), (STRICT, "strict")):
            lost, n = sum(m["lost"] for m in ms[p]), sum(m["n"] for m in ms[p])
            print(f"{label} {short:6s}: lost {_frac(lost, n)}; in place {sum(m['lost_in_place'] for m in ms[p])}, "
                  f"slot reassigned {sum(m['lost_reassigned'] for m in ms[p])}; median prompt_s lost "
                  f"{statistics.fmean([m['prompt_med_lost'] for m in ms[p] if not math.isnan(m['prompt_med_lost'])] or [math.nan]):.3f}"
                  f" vs kept {statistics.fmean([m['prompt_med_kept'] for m in ms[p] if not math.isnan(m['prompt_med_kept'])] or [math.nan]):.3f}"
                  f" (mean of per-seed medians)")
        print(f"{label} strict loss rate by admission wait (descriptive):", "; ".join(
            f"({lo:g}, {hi:g}] s {_frac(sum(r['lost'] for m in b for bl, bh, rs in m['bins'] if bl == lo for r in rs), sum(len(rs) for m in b for bl, bh, rs in m['bins'] if bl == lo))}"
            for lo, hi in WAIT_BINS))

    print("\n## 4. Attempts that failed or were interrupted (sweep.jsonl)")
    for label, d in (("GPU", a.gpu), ("sim", a.sim)):
        lines = attempts(d)
        print(f"{label}: " + ("none" if not lines else "\n  " + "\n  ".join(lines)))
    print("\n## 5. Telemetry gaps found in the records")
    gaps = []
    for label, runs in (("GPU", gpu), ("sim", sim)):
        miss = sum(runs[k][1]["missing_prompt_s"] for k in runs)
        if miss:
            gaps.append(f"{label}: {miss} returning requests without prompt_s")
    print("\n".join(gaps) if gaps else "none beyond the plan's list (section 5 of the plan)")
    return 1 if miss_g or miss_s else 0


if __name__ == "__main__":
    sys.exit(main())
