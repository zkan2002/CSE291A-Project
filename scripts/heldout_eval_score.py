"""Fixed scorer for the held-out evaluation (docs/research/heldout-eval-plan.md).

    python -m uv run python scripts/heldout_eval_score.py SWEEP_DIR [SWEEP_DIR ...] \
        [--label MIX] [--counterpart SIM_SWEEP_DIR ...]

Reads every complete run under each SWEEP_DIR/runs/ (all must be ``split = "eval"``) and
groups them into configurations: arrival mode, memory budget, arrival rate, median tool
delay. Arms are recognised by policy name: A = request_level_fifo, T = task_level_fifo,
S = footprint_fifo (each at whatever N its config gives). Per configuration it prints:

- per arm: mean SLO-goodput (tasks/min), within-SLO / late / timeout / pool counts summed
  over seeds, cached-token fraction, share of returning steps that lost retained context,
  mean queueing;
- the paired contrasts S-A, S-T and S-best, where best is the baseline with the higher mean
  SLO-goodput in that configuration (ties to A): mean over matched seeds with a t-based 95%
  CI, and the number of seeds on which S is better / tied / worse.

Only seeds on which all three arms are complete enter a configuration's contrasts; missing
or incomplete runs are listed, never dropped silently. ``--counterpart`` adds, for each GPU
configuration, the simulator's S-best on the same seeds and the per-seed sign agreement.
A final summary counts configurations whose S-best CI lies above 0, below 0, or includes 0.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path

from agentserve.analysis import read_jsonl, summarize

sys.path.insert(0, str(Path(__file__).resolve().parent))
from phase2_pilot_score import _ci  # noqa: E402  (the same t table to 60 df)

ARMS = {"request_level_fifo": "A", "task_level_fifo": "T", "footprint_fifo": "S"}


def score_run(run_dir: Path) -> dict:
    a = summarize(run_dir)
    c = a.config
    if c["run"].get("split") != "eval":
        sys.exit(f"refusing {run_dir}: split={c['run'].get('split')!r}; this scorer is for evaluation runs only")
    m = a.metrics
    tasks = [t for t in read_jsonl(run_dir / "tasks.jsonl") if a.window.contains(t["arrived_s"])]
    measured = {t["task_id"] for t in tasks}
    slos = {r["task_id"]: r["slo_s"] for r in read_jsonl(run_dir / "unloaded.jsonl")}
    within = sum(1 for t in tasks if t["failure"] is None
                 and t["completed_s"] - t["arrived_s"] <= slos.get(t["task_id"], -1))
    failed = sum(1 for t in tasks if t["failure"] is not None)
    reqs = {(r["task_id"], r["step"]): r for r in read_jsonl(run_dir / "requests.jsonl")}
    lost = later = 0
    for (tid, step), q in reqs.items():
        p = reqs.get((tid, step - 1))
        if tid in measured and step >= 1 and p and q["error"] is None and p["error"] is None:
            later += 1
            lost += (q["n_cached_tokens"] or 0) < p["n_prompt_tokens"] + p["n_output_tokens"] - 64
    w = c["workload"]
    return {
        "key": (w.get("arrival_mode", "poisson"), _budget(c), w["arrival_rate_per_s"],
                w.get("tool_delay_median_s", 1.0)),
        "arm": ARMS[c["policy"]["name"]], "n": c["policy"]["concurrency"],
        "seed": c["run"]["seed"], "goodput": m["goodput_tasks_per_min"],
        "tasks": len(tasks), "within": within, "late": len(tasks) - within - failed,
        "pool": round(m["failure_rate.pool_exhausted"] * len(tasks)),
        "timeout": round(m["failure_rate.timeout"] * len(tasks)),
        "cached": m["cached_token_fraction"], "lost": lost, "later": later,
        "queue": m["queueing_mean_s"],
    }


def _budget(c: dict) -> int:
    if "server" in c:
        return c["server"]["memory_budget"]
    return c["runtime"]["memory_budget_tokens"]


def load(dirs: list[Path]) -> tuple[dict, list[str]]:
    """{config key: {arm: {seed: run}}}, and notes on incomplete attempts."""
    by: dict = defaultdict(lambda: defaultdict(dict))
    notes = []
    for d in dirs:
        for rd in sorted((d / "runs").iterdir()):
            if rd.name.endswith(".partial"):
                notes.append(f"incomplete attempt kept: {d.name}/runs/{rd.name}")
                continue
            r = score_run(rd)
            by[r["key"]][r["arm"]][r["seed"]] = r
    return by, notes


def contrast(arms: dict, s: str, b: str, seeds: list[int]) -> dict:
    d = [arms[s][k]["goodput"] - arms[b][k]["goodput"] for k in seeds]
    m, h = _ci(d)
    return {"mean": m, "half": h, "lo": m - h, "hi": m + h, "diffs": d,
            "better": sum(x > 1e-9 for x in d), "tied": sum(abs(x) <= 1e-9 for x in d),
            "worse": sum(x < -1e-9 for x in d)}


def best_baseline(arms: dict, seeds: list[int]) -> str:
    ga = statistics.fmean(arms["A"][k]["goodput"] for k in seeds)
    gt = statistics.fmean(arms["T"][k]["goodput"] for k in seeds)
    return "A" if ga >= gt else "T"


def _fmt(c: dict) -> str:
    ci = "n/a" if math.isnan(c["half"]) else f"[{c['lo']:+.3f}, {c['hi']:+.3f}]"
    return f"{c['mean']:+.3f} {ci}  better/tied/worse {c['better']}/{c['tied']}/{c['worse']}"


def _key_name(k) -> str:
    mode, b, r, d = k
    return f"{mode} b{b} r{r:g} d{d:g}"


def report(by: dict, label: str, counterpart: dict | None = None) -> dict:
    """Prints every configuration; returns {key: S-best contrast} for the summary."""
    out = {}
    for k in sorted(by):
        arms = by[k]
        if set(arms) != {"A", "T", "S"}:
            print(f"\n== {label} {_key_name(k)}: arms present {sorted(arms)}; no contrasts")
            continue
        all_seeds = set().union(*(arms[a].keys() for a in "ATS"))
        seeds = sorted(set.intersection(*(set(arms[a]) for a in "ATS")))
        print(f"\n== {label} {_key_name(k)}  ({len(seeds)} matched seeds"
              + (f"; unmatched {sorted(all_seeds - set(seeds))}" if all_seeds - set(seeds) else "") + ")")
        if not seeds:
            continue
        for a in "ATS":
            rs = [arms[a][s] for s in seeds]
            lost, later = sum(r["lost"] for r in rs), sum(r["later"] for r in rs)
            print(f"  {a} N={rs[0]['n']:<2}  goodput {statistics.fmean(r['goodput'] for r in rs):.3f}"
                  f"  within/late/timeout/pool {sum(r['within'] for r in rs)}/{sum(r['late'] for r in rs)}"
                  f"/{sum(r['timeout'] for r in rs)}/{sum(r['pool'] for r in rs)} of {sum(r['tasks'] for r in rs)}"
                  f"  cached {statistics.fmean(r['cached'] for r in rs):.2f}"
                  f"  lost ctx {lost}/{later}  queue {statistics.fmean(r['queue'] for r in rs):.2f} s")
        best = best_baseline(arms, seeds)
        for name, b in (("S-A", "A"), ("S-T", "T"), (f"S-best({best})", best)):
            c = contrast(arms, "S", b, seeds)
            print(f"  {name:<12} {_fmt(c)}")
        sb = contrast(arms, "S", best, seeds)
        out[k] = sb
        if len(seeds) <= 10:
            print("  per seed S-best: " + "  ".join(f"s{s} {x:+.3f}" for s, x in zip(seeds, sb["diffs"])))
        if counterpart is not None and k in counterpart:
            sim = counterpart[k]
            if set(sim) == {"A", "T", "S"} and all(s in sim[a] for a in "ATS" for s in seeds):
                sbest = best_baseline(sim, seeds)
                sc = contrast(sim, "S", sbest, seeds)
                agree = sum(_sign(x) == _sign(y) for x, y in zip(sb["diffs"], sc["diffs"]))
                print(f"  simulator, same seeds: S-best({sbest}) {_fmt(sc)}")
                print("  per seed sim S-best: " + "  ".join(f"s{s} {x:+.3f}" for s, x in zip(seeds, sc["diffs"])))
                print(f"  sign agreement GPU vs simulator: {agree}/{len(seeds)} seeds")
            else:
                print("  simulator counterpart lacks some of these seeds")
    return out


def _sign(x: float) -> int:
    return 0 if abs(x) <= 1e-9 else (1 if x > 0 else -1)


def summary(label: str, res: dict) -> None:
    above = [k for k, c in res.items() if c["lo"] > 0]
    below = [k for k, c in res.items() if c["hi"] < 0]
    print(f"\nSUMMARY {label}: S-best over {len(res)} configurations: CI above 0 in {len(above)},"
          f" below 0 in {len(below)}, includes 0 in {len(res) - len(above) - len(below)}")
    for k in above:
        print(f"  above 0: {_key_name(k)} {res[k]['mean']:+.3f}")
    for k in below:
        print(f"  below 0: {_key_name(k)} {res[k]['mean']:+.3f}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("sweep_dirs", type=Path, nargs="+")
    ap.add_argument("--label", default="")
    ap.add_argument("--counterpart", type=Path, nargs="*")
    ap.add_argument("--json", type=Path, help="also write per-configuration S-best results here")
    args = ap.parse_args()
    by, notes = load(args.sweep_dirs)
    cp = load(args.counterpart)[0] if args.counterpart else None
    for n in notes:
        print(n)
    res = report(by, args.label, cp)
    summary(args.label, res)
    if args.json:
        args.json.write_text(json.dumps({_key_name(k): {kk: v for kk, v in c.items()}
                                         for k, c in res.items()}, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
