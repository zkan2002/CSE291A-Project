"""Overtakes per blocked head, for the Phase 2 pilot's bypass sanity check (#15).

    python -m uv run python scripts/phase2_overtakes_per_head.py SWEEP_DIR

An overtake is a model request admitted while an earlier-arrived one was still waiting (the
scorer's definition). Each overtake is attributed to the head it passed: the earliest-arrived
model request waiting at that admission. Bypass (``footprint_bypass1``) must show at most one
overtake per head; the FIFO arms must show none. Not part of the scorer.
"""

from __future__ import annotations

import sys
from pathlib import Path

from agentserve.analysis import read_jsonl


def overtakes_by_head(requests: list[dict]) -> dict[tuple[int, int], int]:
    """(task_id, step) of each overtaken head -> number of model requests admitted past it."""
    counts: dict[tuple[int, int], int] = {}
    for r in requests:
        if r["admitted_s"] is None:
            continue
        waiting = [q for q in requests if q["arrived_s"] < r["arrived_s"]
                   and (q["admitted_s"] if q["admitted_s"] is not None else q["completed_s"]) > r["admitted_s"]]
        if waiting:
            head = min(waiting, key=lambda q: q["arrived_s"])
            key = (head["task_id"], head["step"])
            counts[key] = counts.get(key, 0) + 1
    return counts


def sweep_summary(sweep_dir: Path) -> dict[str, dict[str, int]]:
    """Per complete run: total overtakes, distinct heads passed, and the most passes of one head."""
    out = {}
    for d in sorted((Path(sweep_dir) / "runs").iterdir()):
        if d.is_dir() and not d.name.endswith(".partial"):
            c = overtakes_by_head(read_jsonl(d / "requests.jsonl"))
            out[d.name] = {"overtakes": sum(c.values()), "heads": len(c),
                           "max_per_head": max(c.values(), default=0)}
    return out


def main() -> int:
    worst = 0
    for name, s in sweep_summary(Path(sys.argv[1])).items():
        print(f"{name}  overtakes={s['overtakes']}  heads={s['heads']}  max_per_head={s['max_per_head']}")
        worst = max(worst, s["max_per_head"])
    print(f"MAX overtakes of one head over all runs: {worst}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
