"""Pick each baseline's best fixed N per memory budget from a report, and print sweep grids
that run every baseline/budget pair at its best N (Phase 1 Stage A2; Phase 2's re-tune at a
10 s tool delay, D8).

The rule is fixed so the choice is reproducible: among resident-cache configurations at the
tuning rate (and one tool delay), the N with the highest mean goodput on development workloads
(ties go to the smaller N, the cheaper setting).

    python -m agentserve.best_n REPORT/configurations.csv --rates 0.025 0.05 >> configs/phase1-dev.toml

The grids go to stdout. stderr gets the tuning behind each choice: every N tried with its mean
goodput ± 95% CI, its failure causes and late agent tasks (shares of all agent tasks), whether
its CI overlaps the best N's or the next larger N's (a plateau rather than a peak, as in
Phase 1), and whether the best N is the
largest tried (a boundary result: the optimum may lie beyond it).
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from dataclasses import dataclass, fields, replace
from pathlib import Path

from agentserve.workload import TaskClass

GOODPUT = "goodput_tasks_per_min"
DEFAULT_TOOL_DELAY_S = next(f.default for f in fields(TaskClass) if f.name == "tool_delay_median_s")


@dataclass(frozen=True)
class Candidate:
    """One N tried for a baseline and budget: means across seeds (shares of all agent tasks)."""

    n: int
    goodput: float
    ci95: float
    pool_exhausted: float
    timeout: float
    late: float
    source: str = ""
    """The report the row came from, when several are pooled (one row per report)."""
    best: bool = False
    """The row the rule picked."""
    overlaps_best: bool = False
    """Its goodput CI overlaps the best row's (never true of the best row itself)."""
    overlaps_next: bool = False
    """Its goodput CI overlaps that of the next larger N tried (from the same report)."""


@dataclass(frozen=True)
class Tuning:
    """One baseline and budget: the N the rule picked, and every N it was picked from."""

    best: int
    boundary: bool
    """The best N is the largest N tried."""
    candidates: list[Candidate]
    """Every N tried with a goodput (one row per pooled report), in increasing N."""


def _float(row: dict[str, str], column: str) -> float | None:
    """A numeric cell; None if the column is absent or the cell empty."""
    value = row.get(column) or ""
    return float(value) if value.strip() else None


def row_tool_delay(row: dict[str, str]) -> float | None:
    """The row's median tool delay (s); None if the report has none for it."""
    return _float(row, "tool_delay_median_s")


def tuning_rows(rows: list[dict[str, str]], tuning_rate: float = 0.1,
                tool_delay: float | None = None) -> list[dict[str, str]]:
    """The resident rows at ``tuning_rate`` (and at ``tool_delay``, if given). Without a
    tool delay they must all share one: an N tuned at one delay does not carry to another."""
    kept = [r for r in rows if r["cache_policy"] == "resident"
            and math.isclose(float(r["arrival_rate_per_s"]), tuning_rate)]
    if tool_delay is not None:
        return [r for r in kept if row_tool_delay(r) is not None
                and math.isclose(row_tool_delay(r), tool_delay)]
    delays = {row_tool_delay(r) for r in kept}
    if len(delays) > 1:
        shown = sorted(delays, key=lambda d: (d is None, d or 0.0))
        raise ValueError(f"the tuning rows span tool delays {shown}: choose one tool delay "
                         "(--tool-delay)")
    return kept


def _column(row: dict[str, str], metric: str, part: str = "mean") -> float:
    """A metric's estimate column (``<metric>_mean``, ``<metric>_ci95``); nan if absent."""
    value = _float(row, f"{metric}_{part}")
    return math.nan if value is None else value


def tuning(rows: list[dict[str, str]], tuning_rate: float = 0.1,
           tool_delay: float | None = None) -> dict[tuple[str, int], Tuning]:
    """(policy, memory budget) -> its best N and every N tried, at ``tuning_rate`` (and
    ``tool_delay``; required when the rows span more than one)."""
    tried: dict[tuple[str, int], list[Candidate]] = {}
    for row in tuning_rows(rows, tuning_rate, tool_delay):
        goodput = _column(row, GOODPUT)
        if math.isnan(goodput):
            continue
        key = (row["policy"], int(float(row["memory_budget_tokens"])))
        tried.setdefault(key, []).append(Candidate(
            n=int(float(row["concurrency"])), goodput=goodput, ci95=_column(row, GOODPUT, "ci95"),
            pool_exhausted=_column(row, "failure_rate.pool_exhausted"),
            timeout=_column(row, "failure_rate.timeout"), late=_column(row, "late_rate"),
            source=row.get("source", "")))
    out = {}
    for key, candidates in tried.items():
        best = max(candidates, key=lambda c: (c.goodput, -c.n))
        ordered = sorted(candidates, key=lambda c: (c.n, c.source))
        marked = []
        for c in ordered:
            following = next((d for d in ordered if d.source == c.source and d.n > c.n), None)
            marked.append(replace(c, best=c is best,
                                  overlaps_best=c is not best and _overlap(c, best),
                                  overlaps_next=following is not None and _overlap(c, following)))
        out[key] = Tuning(best.n, best.n == ordered[-1].n, marked)
    return out


def _overlap(a: Candidate, b: Candidate) -> bool:
    """Their goodput 95% CIs overlap (a single seed has no CI: just its mean)."""
    def interval(c: Candidate) -> tuple[float, float]:
        half = 0.0 if math.isnan(c.ci95) else c.ci95
        return c.goodput - half, c.goodput + half
    (a_lo, a_hi), (b_lo, b_hi) = interval(a), interval(b)
    return a_lo <= b_hi and b_lo <= a_hi


def best_n(rows: list[dict[str, str]], tuning_rate: float = 0.1,
           tool_delay: float | None = None) -> dict[tuple[str, int], int]:
    """(policy, memory budget) -> the N with the highest mean goodput at ``tuning_rate``
    (and ``tool_delay``; required when the rows span more than one)."""
    return {key: t.best for key, t in tuning(rows, tuning_rate, tool_delay).items()}


def describe(choice: dict[tuple[str, int], Tuning]) -> str:
    """The tuning behind each choice, one table per baseline and budget."""
    def pct(x: float) -> str:
        return "n/a" if math.isnan(x) else f"{x:.0%}"

    out = []
    for (policy, budget), t in sorted(choice.items()):
        out.append(f"best N: {policy} at {budget} -> {t.best}")
        if t.boundary:
            out.append("  boundary result: the best N is the largest N tried; the optimum may lie beyond it")
        out.append(f"  {'N':>5}  {'goodput /min':<17}  {'pool':>5}  {'timeout':>7}  {'late':>5}")
        for c in t.candidates:
            ci = "" if math.isnan(c.ci95) else f" +/- {c.ci95:.3f}"    # stderr: ASCII only
            mark = "*" if c.best else " "
            notes = (["CI overlaps the best N's"] if c.overlaps_best else []) + \
                (["CI overlaps the next N's"] if c.overlaps_next else [])
            note = f"  {'; '.join(notes)}" if notes else ""
            source = f"  {c.source}" if c.source else ""
            out.append(f"  {mark}{c.n:>4}  {f'{c.goodput:.3f}{ci}':<17}  {pct(c.pool_exhausted):>5}"
                       f"  {pct(c.timeout):>7}  {pct(c.late):>5}{note}{source}")
    return "\n".join(out)


def grids(choice: dict[tuple[str, int], int], rates: list[float], budgets: list[int] | None = None,
          tool_delay: float | None = None) -> str:
    """Sweep grids running each baseline/budget pair at its N; with ``tool_delay``, at that
    median tool delay (otherwise at the base config's)."""
    at = "" if tool_delay is None else f" at a {tool_delay:g} s tool delay"
    out = ["", f"# Each baseline at its best N{at}, generated by agentserve.best_n"]
    for (policy, budget), n in sorted(choice.items()):
        if budgets and budget not in budgets:
            continue
        out += [
            "[[grid]]",
            f'policy = ["{policy}"]',
            f"concurrency = [{n}]            # best {policy} N at {budget}",
            f"memory_budget = [{budget}]",
            f"arrival_rate = [{', '.join(str(r) for r in rates)}]",
            'cache_policy = ["resident"]',
            *([] if tool_delay is None else [f"tool_delay = [{float(tool_delay)}]"]),
            "",
        ]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("configurations", type=Path, nargs="+",
                        help="reports' configurations.csv files, pooled (e.g. two equivalent machines)")
    parser.add_argument("--rates", type=float, nargs="+", required=True, help="arrival rates for the grids")
    parser.add_argument("--tuning-rate", type=float, default=0.1)
    parser.add_argument("--budgets", type=int, nargs="*", default=[16384, 32768])
    parser.add_argument("--tool-delay", type=float, default=None,
                        help="tune at this median tool delay (s); required if the reports span "
                             "several. The grids run at the delay N was tuned at.")
    ns = parser.parse_args(argv)
    rows = []
    for path in ns.configurations:
        with open(path, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if len(ns.configurations) > 1:
                    row["source"] = path.parent.name or str(path)
                rows.append(row)
    try:
        tuned = tuning_rows(rows, ns.tuning_rate, ns.tool_delay)
    except ValueError as e:
        parser.error(str(e))
    if not tuned:
        at = "" if ns.tool_delay is None else f" and a {ns.tool_delay:g} s tool delay"
        parser.error(f"no resident configurations at rate {ns.tuning_rate:g}{at} in the reports")
    choice = tuning(tuned, ns.tuning_rate)
    print(describe(choice), file=sys.stderr)
    delays = {row_tool_delay(r) for r in tuned}
    delay = delays.pop() if len(delays) == 1 else None
    # A grid without a tool_delay axis runs at the base config's delay (the 1 s default in
    # every sweep config here), so it is stated only when N was tuned at another delay.
    if delay is not None and math.isclose(delay, DEFAULT_TOOL_DELAY_S):
        delay = None
    print(grids({key: t.best for key, t in choice.items()}, ns.rates, ns.budgets, delay))
    return 0


if __name__ == "__main__":
    sys.exit(main())
