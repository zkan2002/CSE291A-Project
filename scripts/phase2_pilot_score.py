"""Fixed scorer for the Phase 2 simulator pilot (docs/research/phase2-pilot-plan.md).

    python -m uv run python scripts/phase2_pilot_score.py SWEEP_DIR [--control POLICY]

Reads every complete run under SWEEP_DIR/runs/ and every attempt in SWEEP_DIR/sweep.jsonl,
and prints, per policy arm and arrival rate:

- per-seed SLO-goodput (tasks/min) and its difference from the control at the same seed;
- the mean across matched seeds (primary metric: mean SLO-goodput), with the mean paired
  difference and a t-based 95% CI;
- pool_exhausted / timeout / other failures, long-task (``*-many_steps``, ``long_out``)
  completion and waiting, and an accounting line: arrived = within-SLO + late + failed.

Ties, regressions and failed or missing sweep runs are printed, never dropped. It also emits
``METRIC name=value`` lines for /autoresearch. It refuses ``split = "eval"`` runs, so held-out
evaluation seeds can never enter the pilot. This file is the scorer: keep it out of any
autoresearch ``files_in_scope``.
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

LONG = lambda cls: cls.endswith("many_steps") and "long_out" in cls  # noqa: E731
# two-sided 95% Student's t critical values (scipy.stats.t.ppf(0.975, df), 3 d.p.), df 1-60
_T95 = {
    1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262, 10: 2.228,
    11: 2.201, 12: 2.179, 13: 2.160, 14: 2.145, 15: 2.131, 16: 2.120, 17: 2.110, 18: 2.101, 19: 2.093, 20: 2.086,
    21: 2.080, 22: 2.074, 23: 2.069, 24: 2.064, 25: 2.060, 26: 2.056, 27: 2.052, 28: 2.048, 29: 2.045, 30: 2.042,
    31: 2.040, 32: 2.037, 33: 2.035, 34: 2.032, 35: 2.030, 36: 2.028, 37: 2.026, 38: 2.024, 39: 2.023, 40: 2.021,
    41: 2.020, 42: 2.018, 43: 2.017, 44: 2.015, 45: 2.014, 46: 2.013, 47: 2.012, 48: 2.011, 49: 2.010, 50: 2.009,
    51: 2.008, 52: 2.007, 53: 2.006, 54: 2.005, 55: 2.004, 56: 2.003, 57: 2.002, 58: 2.002, 59: 2.001, 60: 2.000,
}


def _ci(xs: list[float]) -> tuple[float, float]:
    if not xs:
        return math.nan, math.nan
    m = statistics.fmean(xs)
    if len(xs) < 2:
        return m, math.nan
    if len(xs) - 1 not in _T95:
        raise ValueError(f"no t critical value for {len(xs) - 1} df (table covers 1-60)")
    return m, _T95[len(xs) - 1] * statistics.stdev(xs) / math.sqrt(len(xs))


def _arm(config: dict) -> str:
    p = config["policy"]
    extra = "".join(f",{k}={v}" for k, v in sorted(p.items()) if k not in ("name", "concurrency"))
    return f"{p['name']}(N={p['concurrency']}{extra})"


def score_run(run_dir: Path) -> dict:
    a = summarize(run_dir)
    if a.config["run"].get("split", "dev") != "dev":
        sys.exit(f"refusing {run_dir}: split={a.config['run'].get('split')!r}, the pilot uses dev seeds only")
    m = a.metrics
    tasks = [t for t in read_jsonl(run_dir / "tasks.jsonl") if a.window.contains(t["arrived_s"])]
    measured = {t["task_id"] for t in tasks}
    slos = {r["task_id"]: r["slo_s"] for r in read_jsonl(run_dir / "unloaded.jsonl")}
    within = sum(1 for t in tasks if t["failure"] is None
                 and t["completed_s"] - t["arrived_s"] <= slos.get(t["task_id"], -1))
    failed = sum(1 for t in tasks if t["failure"] is not None)
    late = len(tasks) - within - failed
    reqs = {(r["task_id"], r["step"]): r for r in read_jsonl(run_dir / "requests.jsonl")}
    long_ids = {t["task_id"] for t in tasks if LONG(t["task_class"])}
    long_done = sum(1 for t in tasks if t["task_id"] in long_ids and t["failure"] is None)
    long_wait = [r["admitted_s"] - r["arrived_s"] for (tid, _), r in reqs.items()
                 if tid in long_ids and r["admitted_s"] is not None]
    # overtakes: model requests admitted while an earlier-arrived one was still waiting
    # (0 for any FIFO arm; the bypass count for a bypass arm), from the records alone
    rl = list(reqs.values())
    overtakes = 0
    for r in rl:
        if r["admitted_s"] is None:
            continue
        for q in rl:
            if q["arrived_s"] < r["arrived_s"]:
                q_left = q["admitted_s"] if q["admitted_s"] is not None else q["completed_s"]
                if q_left > r["admitted_s"]:
                    overtakes += 1
                    break
    # retained context lost (P3.1): a successful step >= 1 model request of a measured agent task
    # whose cached tokens fall short of the previous successful step's prompt + output - 64
    lost = later = 0
    for (tid, step), q in reqs.items():
        p = reqs.get((tid, step - 1))
        if tid in measured and step >= 1 and p and q["error"] is None and p["error"] is None:
            later += 1
            lost += (q["n_cached_tokens"] or 0) < p["n_prompt_tokens"] + p["n_output_tokens"] - 64
    return {
        "lost_ctx": lost, "later_steps": later, "cached_fraction": m["cached_token_fraction"],
        "overtakes": overtakes,
        "arm": _arm(a.config), "rate": a.config["workload"]["arrival_rate_per_s"],
        "seed": a.config["run"]["seed"], "goodput": m["goodput_tasks_per_min"],
        "tasks": len(tasks), "within": within, "late": late, "failed": failed,
        "pool": round(m["failure_rate.pool_exhausted"] * len(tasks)),
        "timeout": round(m["failure_rate.timeout"] * len(tasks)),
        "long_tasks": len(long_ids), "long_done": long_done,
        "long_wait_mean_s": statistics.fmean(long_wait) if long_wait else math.nan,
        "queue_mean_s": m["queueing_mean_s"],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("sweep_dir", type=Path)
    ap.add_argument("--control", default="request_level_fifo",
                    help="policy name of the control arm (paired differences are against it)")
    ap.add_argument("--print-primary", metavar="POLICY", default=None,
                    help="print only POLICY's mean SLO-goodput over its matched runs (for metric_command)")
    ap.add_argument("--gate", action="store_true",
                    help="pressure gate: exit 2 unless, at every rate, the control has a pool_exhausted "
                         "failure on >= 2 of its seeds and a pool-failure rate >= 5%% of its agent tasks")
    ap.add_argument("--select", action="store_true",
                    help="apply the pre-registered selection rule (D4) and print SELECT: <arm>|INCONCLUSIVE")
    ap.add_argument("--select-strict", action="store_true",
                    help="two-arm re-screen (issue #18): D4's strict step alone, strict vs FIFO; "
                         "print SELECT: footprint_fifo|INCONCLUSIVE")
    ap.add_argument("--select-ttl", action="store_true",
                    help="three-arm TTL pilot (phase2-ttl-pilot-plan.md): D4's strict step applied to "
                         "footprint_ttl_fifo vs FIFO, with ttl - strict reported (P4.2); "
                         "print SELECT: footprint_ttl_fifo|INCONCLUSIVE")
    ap.add_argument("--seeds", type=int, default=None, metavar="N",
                    help="with --select-strict or --select-ttl: the pre-registered number of seeds "
                         "per arm and rate")
    ap.add_argument("--sensitivity", action="append", default=[], metavar="LABEL=SWEEP_DIR",
                    help="the same pilot under a changed condition (D5 'default-timing', D6 'delay-10s'): "
                         "report each contrast's sign in both; repeatable; never used for selection")
    args = ap.parse_args()
    if args.select_strict and (args.select or args.seeds is None):
        ap.error("--select-strict needs --seeds N and excludes --select")
    if args.select_ttl and (args.select or args.select_strict or args.seeds is None):
        ap.error("--select-ttl needs --seeds N and excludes --select and --select-strict")
    if args.print_primary:
        rows = [score_run(d) for d in sorted((args.sweep_dir / "runs").iterdir())
                if d.is_dir() and not d.name.endswith(".partial")]
        xs = [r["goodput"] for r in rows if r["arm"].startswith(args.print_primary + "(")]
        if len(xs) != 10:
            sys.exit(f"{args.print_primary}: {len(xs)} matched runs, expected 10 (5 seeds x 2 rates)")
        print(f"{statistics.fmean(xs):.4f}")
        return 0
    if args.gate:
        ok = True
        by_rate = defaultdict(list)
        for d in sorted((args.sweep_dir / "runs").iterdir()):
            if d.is_dir() and not d.name.endswith(".partial"):
                r = score_run(d)
                if r["arm"].startswith(args.control + "("):
                    by_rate[r["rate"]].append(r)
        for rate, rs in sorted(by_rate.items()):
            seeds_hit = sum(r["pool"] > 0 for r in rs)
            frac = sum(r["pool"] for r in rs) / max(1, sum(r["tasks"] for r in rs))
            passed = seeds_hit >= 2 and frac >= 0.05
            ok &= passed
            print(f"GATE rate {rate:g}: pool failures on {seeds_hit}/{len(rs)} seeds, "
                  f"{frac:.1%} of tasks -> {'PASS' if passed else 'FAIL'}")
        return 0 if ok and by_rate else 2
    by, complete, expected, missing, bad = load(args.sweep_dir)
    controls = {rate: seeds for (arm, rate), seeds in by.items() if arm.startswith(args.control + "(")}
    print(f"sweep runs: {len(complete)} complete of {len(expected)}; missing: {missing or 'none'}; "
          f"failed/interrupted attempts: {len(bad)}")
    for a in bad:
        print(f"  attempt {a.get('status')}: {a.get('sweep_run')} {a.get('error') or ''}".rstrip())
    grand = defaultdict(list)
    for (arm, rate), seeds in sorted(by.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        ctrl = controls.get(rate, {})
        print(f"\n== {arm} @ {rate:g} tasks/s")
        print("seed  goodput  d_vs_ctrl  tasks=within+late+failed  pool  timeout  long_done/long  long_wait_s  queue_s  overtakes  cached  lost_ctx/later")
        diffs = []
        for seed in sorted(seeds):
            r = seeds[seed]
            assert r["tasks"] == r["within"] + r["late"] + r["failed"], f"task accounting broke: {r}"
            d = r["goodput"] - ctrl[seed]["goodput"] if seed in ctrl else math.nan
            if not math.isnan(d):
                diffs.append(d)
            tag = "" if math.isnan(d) else (" tie" if abs(d) < 1e-9 else (" REGRESSION" if d < 0 else ""))
            print(f"{seed:>4}  {r['goodput']:7.3f}  {d:+9.3f}{tag:<11}  {r['tasks']:>5}={r['within']}+{r['late']}+{r['failed']}"
                  f"  {r['pool']:>4}  {r['timeout']:>7}  {r['long_done']:>4}/{r['long_tasks']:<4}"
                  f"  {r['long_wait_mean_s']:11.2f}  {r['queue_mean_s']:7.2f}  {r['overtakes']:>9}"
                  f"  {r['cached_fraction']:6.3f}  {r['lost_ctx']:>4}/{r['later_steps']:<4}")
        mean, hw = _ci([r["goodput"] for r in seeds.values()])
        dmean, dhw = _ci(diffs)
        n_reg = sum(d < -1e-9 for d in diffs)
        n_tie = sum(abs(d) < 1e-9 for d in diffs)
        rs = seeds.values()
        print(f"mean goodput {mean:.3f} +/- {hw:.3f}; paired diff vs control {dmean:+.3f} +/- {dhw:.3f} "
              f"(n={len(diffs)}, ties={n_tie}, regressions={n_reg}); "
              f"pool={sum(r['pool'] for r in rs)} timeout={sum(r['timeout'] for r in rs)}; "
              f"long tasks completed {sum(r['long_done'] for r in rs)}/{sum(r['long_tasks'] for r in rs)}; "
              f"retained context lost {sum(r['lost_ctx'] for r in rs)}/{sum(r['later_steps'] for r in rs)}; "
              f"mean cached fraction {statistics.fmean(r['cached_fraction'] for r in rs):.3f}")
        grand[arm] += [r["goodput"] for r in seeds.values()]
        key = arm.split("(")[0]
        print(f"METRIC goodput_{key}_r{rate:g}={mean:.4f}")
        print(f"METRIC pool_{key}_r{rate:g}={sum(r['pool'] for r in seeds.values())}")
        print(f"METRIC timeout_{key}_r{rate:g}={sum(r['timeout'] for r in seeds.values())}")
    print()
    for arm, xs in grand.items():
        print(f"PRIMARY {arm}: mean SLO-goodput over matched runs = {statistics.fmean(xs):.4f} (runs={len(xs)})")
    incomplete = bool(missing or bad)
    if args.select:
        print()
        select(by, incomplete)
    if args.select_strict:
        print()
        select_strict(by, incomplete, args.seeds)
    if args.select_ttl:
        print()
        select_ttl(by, incomplete, args.seeds)
    for spec in args.sensitivity:
        label, sep, sens_dir = spec.partition("=")
        if not sep:
            sys.exit(f"--sensitivity {spec!r}: expected LABEL=SWEEP_DIR")
        print()
        sens_by, *_, s_missing, s_bad = load(Path(sens_dir))
        if s_missing or s_bad:
            print(f"sensitivity {label}: INCOMPLETE ({len(s_missing)} missing, {len(s_bad)} failed attempts)")
        sensitivity(by, sens_by, label)
        incomplete |= bool(s_missing or s_bad)
    return 1 if incomplete else 0


# --- contrasts, selection rule and timing sensitivity (decisions D1-D5, phase2-pilot-plan.md) ----

FIFO, STRICT, BYPASS = "request_level_fifo", "footprint_fifo", "footprint_bypass1"
TTL = "footprint_ttl_fifo"
MARGIN = 0.125
"""Bypass must beat strict by at least this mean SLO-goodput (tasks/min): one agent task per run."""


def load(sweep_dir: Path):
    """Every complete run of a sweep, scored, as by[(arm, rate)][seed]; plus run bookkeeping."""
    runs_dir = sweep_dir / "runs"
    complete = {d.name for d in runs_dir.iterdir() if d.is_dir() and not d.name.endswith(".partial")}
    expected = set(json.loads((sweep_dir / "sweep.json").read_text()).get("sweep_runs", []))
    attempts = read_jsonl(sweep_dir / "sweep.jsonl") if (sweep_dir / "sweep.jsonl").exists() else []
    by = defaultdict(dict)
    for name in sorted(complete):
        r = score_run(runs_dir / name)
        by[(r["arm"], r["rate"])][r["seed"]] = r
    bad = [a for a in attempts if a.get("status") in ("failed", "interrupted")]
    return by, complete, expected, sorted(expected - complete), bad


def _policy(by, name: str) -> dict[float, dict[int, dict]]:
    """rate -> seed -> scored run, for the arm whose policy is ``name``."""
    return {rate: seeds for (arm, rate), seeds in by.items() if arm.startswith(name + "(")}


def contrast(by, base: str, arm: str) -> dict:
    """Paired SLO-goodput differences ``arm - base``: per rate (mean over seeds), and pooled as
    the mean and 95% CI over seeds of each seed's average difference across the rates."""
    b, a = _policy(by, base), _policy(by, arm)
    rates = sorted(set(b) & set(a))
    per_rate = {}
    for rate in rates:
        seeds = sorted(set(b[rate]) & set(a[rate]))
        per_rate[rate] = [a[rate][s]["goodput"] - b[rate][s]["goodput"] for s in seeds]
    seeds = sorted(set.intersection(*(set(b[r]) & set(a[r]) for r in rates))) if rates else []
    seed_avg = [statistics.fmean(a[r][s]["goodput"] - b[r][s]["goodput"] for r in rates) for s in seeds]
    mean, hw = _ci(seed_avg)
    return {"rates": rates, "per_rate": {r: statistics.fmean(d) for r, d in per_rate.items() if d},
            "seed_avg": seed_avg, "mean": mean, "hw": hw, "lo": mean - hw, "n": len(seed_avg)}


def _fmt_contrast(name: str, c: dict) -> str:
    per = ", ".join(f"{r:g}/s {m:+.3f}" for r, m in c["per_rate"].items())
    return (f"{name}: pooled {c['mean']:+.3f} [95% CI {c['lo']:+.3f}, {c['mean'] + c['hw']:+.3f}] "
            f"over n={c['n']} seed averages; per rate {per}")


def select(by, incomplete: bool) -> str:
    """The pre-registered selection rule (D4). Prints and returns the arm sent to the GPU, or
    INCONCLUSIVE (hold the GPU run)."""
    ba, cb = contrast(by, FIFO, STRICT), contrast(by, STRICT, BYPASS)
    print(_fmt_contrast(f"budget enforcement ({STRICT} - {FIFO})", ba))
    print(_fmt_contrast(f"queue order ({BYPASS} - {STRICT})", cb))
    if incomplete or ba["n"] != 5 or cb["n"] != 5 or len(ba["rates"]) != 2:
        print("SELECT: REFUSED (incomplete pilot: every arm needs 5 seeds at both rates)")
        return "REFUSED"
    strict_checks = _strict_checks(ba)
    s, c = _policy(by, STRICT), _policy(by, BYPASS)
    long_ok = {r: sum(x["long_done"] for x in c[r].values()) >= sum(x["long_done"] for x in s[r].values())
               for r in cb["rates"]}
    bypass_checks = {f"bypass - strict pooled mean >= {MARGIN}": cb["mean"] >= MARGIN,
                     "CI of bypass - strict above 0": cb["lo"] > 0,
                     "bypass - strict mean >= 0 at each rate": all(m >= 0 for m in cb["per_rate"].values()),
                     "long-task completions (summed over seeds) under bypass >= strict at each rate":
                         all(long_ok.values())}
    for name, checks in (("strict", strict_checks), ("bypass", bypass_checks)):
        for check, ok in checks.items():
            print(f"  [{'pass' if ok else 'FAIL'}] {name}: {check}")
    strict_ok = all(strict_checks.values())
    if strict_ok and all(bypass_checks.values()):
        choice = BYPASS
    elif strict_ok:
        choice = STRICT
    else:
        choice = "INCONCLUSIVE"
    print(f"SELECT: {choice}" + (" (hold the GPU run)" if choice == "INCONCLUSIVE" else ""))
    return choice


def _strict_checks(ba: dict) -> dict[str, bool]:
    """D4's strict step: the pooled CI of strict - FIFO above 0 and no negative rate mean."""
    return {"CI of strict - FIFO above 0": ba["lo"] > 0,
            "strict - FIFO mean >= 0 at each rate": all(m >= 0 for m in ba["per_rate"].values())}


def select_strict(by, incomplete: bool, n_seeds: int) -> str:
    """The two-arm re-screen (issue #18, phase2-strict-pilot-plan.md): D4's strict step alone,
    over the pre-registered ``n_seeds`` seed averages. Prints and returns ``footprint_fifo`` or
    INCONCLUSIVE; REFUSED unless both arms have all ``n_seeds`` seeds at both rates."""
    ba = contrast(by, FIFO, STRICT)
    print(_fmt_contrast(f"budget enforcement ({STRICT} - {FIFO})", ba))
    f, s = _policy(by, FIFO), _policy(by, STRICT)
    complete = (len(ba["rates"]) == 2 and ba["n"] == n_seeds
                and all(len(arm[r]) == n_seeds for arm in (f, s) for r in ba["rates"]))
    if incomplete or not complete:
        print(f"SELECT: REFUSED (incomplete pilot: both arms need {n_seeds} seeds at both rates)")
        return "REFUSED"
    checks = _strict_checks(ba)
    for check, ok in checks.items():
        print(f"  [{'pass' if ok else 'FAIL'}] strict: {check}")
    choice = STRICT if all(checks.values()) else "INCONCLUSIVE"
    print(f"SELECT: {choice}" + (" (hold the GPU run)" if choice == "INCONCLUSIVE" else ""))
    return choice


def select_ttl(by, incomplete: bool, n_seeds: int) -> str:
    """The three-arm TTL pilot (phase2-ttl-pilot-plan.md §6): D4's strict step applied to
    ``footprint_ttl_fifo`` against FIFO, over the pre-registered ``n_seeds`` seed averages; the
    TTL arm against strict (P4.2) is printed beside it and never enters the choice. Prints and
    returns ``footprint_ttl_fifo`` or INCONCLUSIVE; REFUSED unless all three arms have all
    ``n_seeds`` seeds at both rates."""
    da, db = contrast(by, FIFO, TTL), contrast(by, STRICT, TTL)
    print(_fmt_contrast(f"budget enforcement with TTL-counted retained context ({TTL} - {FIFO})", da))
    print(_fmt_contrast(f"retention accounting ({TTL} - {STRICT}), reported, not a check", db))
    arms = [_policy(by, name) for name in (FIFO, STRICT, TTL)]
    complete = (len(da["rates"]) == 2 and da["n"] == n_seeds and db["n"] == n_seeds
                and all(len(arm.get(r, {})) == n_seeds for arm in arms for r in da["rates"]))
    if incomplete or not complete:
        print(f"SELECT: REFUSED (incomplete pilot: all three arms need {n_seeds} seeds at both rates)")
        return "REFUSED"
    _, s, t = arms
    for r in da["rates"]:
        mean = lambda arm, k: statistics.fmean(x[k] for x in arm[r].values())  # noqa: E731
        print(f"  P4.2 at {r:g}/s: mean queueing s strict {mean(s, 'queue_mean_s'):.2f}, "
              f"ttl {mean(t, 'queue_mean_s'):.2f}; cached fraction strict {mean(s, 'cached_fraction'):.3f}, "
              f"ttl {mean(t, 'cached_fraction'):.3f} "
              f"({100 * (mean(t, 'cached_fraction') - mean(s, 'cached_fraction')):+.1f} points)")
    checks = {"CI of ttl - FIFO above 0": da["lo"] > 0,
              "ttl - FIFO mean >= 0 at each rate": all(m >= 0 for m in da["per_rate"].values())}
    for check, ok in checks.items():
        print(f"  [{'pass' if ok else 'FAIL'}] ttl: {check}")
    choice = TTL if all(checks.values()) else "INCONCLUSIVE"
    print(f"SELECT: {choice}" + (" (hold the GPU run)" if choice == "INCONCLUSIVE" else ""))
    return choice


def _sign(x: float) -> int:
    return 0 if abs(x) < 1e-9 else (1 if x > 0 else -1)


def sensitivity(by, sens_by, label: str) -> None:
    """D5/D6: the same contrasts under a changed condition (``label``); any change of sign is
    reported as a dependence on that condition."""
    print(f"sensitivity {label}: primary (this sweep) vs {label}")
    for name, base, arm in (("strict - FIFO", FIFO, STRICT), ("bypass - strict", STRICT, BYPASS),
                            ("ttl - FIFO", FIFO, TTL), ("ttl - strict", STRICT, TTL)):
        if not (_policy(by, arm) and _policy(by, base)):
            continue  # an arm absent from the primary sweep (only the TTL pilot has a TTL arm)
        cal, dft = contrast(by, base, arm), contrast(sens_by, base, arm)
        pairs = [("pooled", cal["mean"], dft["mean"])]
        pairs += [(f"{r:g}/s", cal["per_rate"].get(r, math.nan), dft["per_rate"].get(r, math.nan))
                  for r in cal["rates"]]
        for where, x, y in pairs:
            flag = "" if _sign(x) == _sign(y) else f"  SIGN CHANGE: depends on {label}"
            print(f"  {name} {where}: primary {x:+.3f}, {label} {y:+.3f}{flag}")


if __name__ == "__main__":
    raise SystemExit(main())
