"""Overflow aborts by tool delay, for the tool-delay sweep (#12).

For every pool_exhausted abort event inside the measurement window, this checks whether the
projected in-flight footprint was over the memory budget in the second before the abort. That is
the case footprint-based admission acts on. It also checks whether in-flight plus idle retained
context was over the budget. It also reports the time-averaged idle retained and admitted tokens.
The event and spell rules are the same as run_mechanism in scripts/phase1_analysis.py.

It expects, under --root (default results/tool-delay/extracted/workspace/results, the extracted
sweep archive):

    tool-delay/delays/runs/<config>-d<delay>-s<seed>   the 0.25, 4 and 10 s delay runs
    phase1-dev-b/runs/<config>-s<seed>                 the 1 s point: the 20 matched machine-B runs

    python -m uv run python scripts/tool_delay_overflow.py [--root DIR]
"""
import argparse
import bisect
import json
import statistics as st
from pathlib import Path

ABORT_GAP_S = 1.0  # pool_exhausted failures closer than this belong to one abort event
SEEDS = range(1, 6)
DELAYS = (0.25, 1.0, 4.0, 10.0)
BASELINES = {"request_level_fifo": 8, "task_level_fifo": 4}  # each baseline's Phase 1 best N


def read_jsonl(p):
    with open(p) as f:
        return [json.loads(line) for line in f if line.strip()]


def run_dirs(root, policy, cache, delay):
    name = f"{policy}-n{BASELINES[policy]}-b16384-r0.05-{cache}"
    for s in SEEDS:
        if delay == 1.0:
            yield root / "phase1-dev-b" / "runs" / f"{name}-s{s}"
        else:
            yield root / "tool-delay" / "delays" / "runs" / f"{name}-d{delay:g}-s{s}"


def analyse(run):
    w = json.loads((run / "window.json").read_text())
    start, end = w["start_s"], w["end_s"]
    budget = json.loads((run / "config.json").read_text())["server"]["memory_budget"]
    tasks = [t for t in read_jsonl(run / "tasks.jsonl") if start <= t["arrived_s"] < end]
    ids = {t["task_id"] for t in tasks}
    requests = [r for r in read_jsonl(run / "requests.jsonl") if r["task_id"] in ids]
    kv = read_jsonl(run / "kv.jsonl")
    events = []
    for t in sorted(r["completed_s"] for r in requests if r["error"] == "pool_exhausted"):
        if events and t - events[-1][-1] < ABORT_GAP_S:
            events[-1].append(t)
        else:
            events.append([t])
    times = [k["t_s"] for k in kv]
    out = []
    for e in events:
        i = bisect.bisect_left(times, e[0] - 0.05) - 1
        if i < 0 or not (start <= e[0] < end):
            continue
        # the highest footprint in the second before the abort (the abort itself frees it)
        lo = bisect.bisect_left(times, e[0] - 1.0)
        window = kv[max(lo, 0):i + 1] or [kv[i]]
        peak_in = max(k["in_flight_tokens"] for k in window)
        peak_all = max(k["admitted_tokens"] for k in window)
        out.append({"in_flight": peak_in, "retained": kv[i]["retained_tokens"],
                    "in_flight_over": peak_in > budget, "with_retained_over": peak_all > budget,
                    "victims": len(e)})
    # time-averaged idle retained context and admitted footprint over the window
    occ = ret = cov = 0.0
    for a, b in zip(kv, kv[1:]):
        dt = min(b["t_s"], end) - max(a["t_s"], start)
        if dt > 0:
            occ += a["admitted_tokens"] * dt
            ret += a["retained_tokens"] * dt
            cov += dt
    return out, (ret / cov if cov else 0.0), (occ / cov if cov else 0.0)


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--root", type=Path, default=Path("results/tool-delay/extracted/workspace/results"))
    root = p.parse_args().root
    print(f"{'config':32}{'aborts':>7}{'in-flight>B':>13}{'only w/ retained':>18}{'neither':>9}"
          f"{'victims/abort':>15}{'retained@abort':>16}{'mean retained':>15}{'mean admitted':>15}")
    for policy in BASELINES:
        for cache in ("resident", "offload"):
            for delay in DELAYS:
                aborts, rets, occs = [], [], []
                for run in run_dirs(root, policy, cache, delay):
                    a, r, o = analyse(run)
                    aborts += a
                    rets.append(r)
                    occs.append(o)
                n = len(aborts)
                over = sum(a["in_flight_over"] for a in aborts)
                only_ret = sum(a["with_retained_over"] and not a["in_flight_over"] for a in aborts)
                neither = sum(not a["with_retained_over"] for a in aborts)
                nan = float("nan")
                victims = st.mean(a["victims"] for a in aborts) if aborts else nan
                ret_at = st.mean(a["retained"] for a in aborts) if aborts else nan
                label = f"{policy[:5]} {cache} {delay:g}s"
                print(f"{label:32}{n:>7}{over:>13}{only_ret:>18}{neither:>9}{victims:>15.2f}"
                      f"{ret_at:>16.0f}{st.mean(rets):>15.0f}{st.mean(occs):>15.0f}")


if __name__ == "__main__":
    main()
