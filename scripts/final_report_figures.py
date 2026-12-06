"""Figures for the final report (docs/reports/final/), built from the recorded results only.

Usage (from the repo root, with the gitignored results tree of the main checkout):

    python -m uv run python scripts/final_report_figures.py --results <path-to>/results

Sources, all read unmodified:
  * Phase 1 tuning sweep, machine A: results/phase1/report-a/configurations.csv
    (written by `agentserve report`; same numbers as docs/reports/phase1-tables.md).
  * Strict-only simulator re-screen (#18): results/phase2-strict-pilot/run1/score.txt
    (the frozen scorer output; per-seed paired difference and queueing at 0.05 tasks/s).
  * GPU strict-footprint diagnostic: results/gpu-strict-diag/extracted/run1/analysis.txt
    (frozen analysis, reproduced byte for byte from the archive with sha256 a6e1ec0a...).

The script also prints every plotted number so it can be checked against the report text.
"""

from __future__ import annotations

import argparse
import csv
import math
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

BLUE = "#0072B2"  # Okabe-Ito blue: request-level FIFO / GPU
ORANGE = "#D55E00"  # Okabe-Ito vermillion: task-level FIFO / simulator
GRAY = "#7F7F7F"

plt.rcParams.update(
    {
        "font.family": "serif",
        "font.serif": ["Times New Roman", "Times", "Nimbus Roman", "DejaVu Serif"],
        "mathtext.fontset": "stix",
        "font.size": 8,
        "axes.titlesize": 8,
        "axes.labelsize": 8,
        "xtick.labelsize": 7.5,
        "ytick.labelsize": 7.5,
        "legend.fontsize": 7,
        "axes.linewidth": 0.6,
        "xtick.major.width": 0.6,
        "ytick.major.width": 0.6,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "pdf.fonttype": 42,
        "savefig.bbox": "tight",
        "savefig.pad_inches": 0.02,
    }
)


def phase1_figure(results: Path, out: Path) -> None:
    rows = list(csv.DictReader(open(results / "phase1/report-a/configurations.csv", newline="")))
    sel = [
        r
        for r in rows
        if r["memory_budget_tokens"] == "16384"
        and float(r["arrival_rate_per_s"]) == 0.1
        and r["cache_policy"] == "resident"
    ]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(3.4, 1.45))
    print("Phase 1, 16k, 0.1 tasks/s, resident (machine A):")
    for policy, color, marker, label in (
        ("task_level_fifo", ORANGE, "s", "Task-level FIFO"),
        ("request_level_fifo", BLUE, "o", "Request-level FIFO"),
    ):
        pts = sorted(
            (int(r["concurrency"]), r) for r in sel if r["policy"] == policy
        )
        ns = [n for n, _ in pts]
        gp = [float(r["goodput_tasks_per_min_mean"]) for _, r in pts]
        ci = [float(r["goodput_tasks_per_min_ci95"]) for _, r in pts]
        pool = [100 * float(r["failure_rate.pool_exhausted_mean"]) for _, r in pts]
        tout = [100 * float(r["failure_rate.timeout_mean"]) for _, r in pts]
        for n, g, c, p, t in zip(ns, gp, ci, pool, tout):
            print(f"  {policy:20s} N={n:2d} goodput {g:.2f} +/- {c:.2f}  pool {p:.0f}%  timeout {t:.0f}%")
        ax1.errorbar(ns, gp, yerr=ci, color=color, marker=marker, ms=3.5, lw=1.2,
                     capsize=2, elinewidth=0.7, label=label)
        ax2.plot(ns, pool, color=color, marker=marker, ms=3.5, lw=1.2)
        ax2.plot(ns, tout, color=color, marker=marker, ms=3.5, lw=1.2, ls="--", mfc="white")
    for ax in (ax1, ax2):
        ax.set_xscale("log", base=2)
        ax.set_xticks([1, 2, 4, 8, 16])
        ax.set_xticklabels(["1", "2", "4", "8", "16"])
        ax.set_xlabel("Concurrency limit $N$")
        ax.grid(axis="y", lw=0.4, color="#dddddd")
    ax1.set_ylabel("Goodput (tasks/min)")
    ax1.set_ylim(bottom=0)
    ax1.set_title("(a) SLO-goodput", loc="left")
    ax2.set_ylabel("Agent tasks failed (%)")
    ax2.set_ylim(0, 95)
    ax2.set_title("(b) Failures by cause", loc="left")
    ax2.text(1.3, 82, "timeout (dashed)", fontsize=6.5, color="#333333")
    ax2.text(4.6, 67, "pool (solid)", fontsize=6.5, color="#333333")
    h, l = ax1.get_legend_handles_labels()
    fig.legend(h, l, loc="upper center", ncol=2, frameon=False, bbox_to_anchor=(0.55, 1.10))
    fig.tight_layout(w_pad=0.8)
    fig.savefig(out / "fig-phase1-tuning.pdf")
    plt.close(fig)


def parse_strict_screen(results: Path) -> list[tuple[int, float, float]]:
    text = (results / "phase2-strict-pilot/run1/score.txt").read_text()
    block = text.split("== footprint_fifo(N=8) @ 0.05 tasks/s", 1)[1].split("mean goodput", 1)[0]
    pts = []
    for line in block.splitlines():
        m = re.match(r"\s*(\d+)\s+([\d.]+)\s+([+-][\d.]+)\s.*?\s([\d.]+)\s+(\d+)\s+([\d.]+)\s+\d+/\d+\s*$", line)
        if m:
            seed, diff, queue = int(m.group(1)), float(m.group(3)), float(m.group(4))
            pts.append((seed, diff, queue))
    assert len(pts) == 30, len(pts)
    return pts


def pearson(x: list[float], y: list[float]) -> float:
    mx, my = sum(x) / len(x), sum(y) / len(y)
    sxy = sum((a - mx) * (b - my) for a, b in zip(x, y))
    sxx = sum((a - mx) ** 2 for a in x)
    syy = sum((b - my) ** 2 for b in y)
    return sxy / math.sqrt(sxx * syy)


def parse_gpu_diag(results: Path):
    text = (results / "gpu-strict-diag/extracted/run1/analysis.txt").read_text()
    pairs = []
    for m in re.finditer(r"^\s+(\d+)\s+([+-][\d.]+)\s+\(\s*[+-]?\d+\)\s+([+-][\d.]+)\s+\(", text, re.M):
        pairs.append((int(m.group(1)), float(m.group(2)), float(m.group(3))))
    assert len(pairs) == 5, pairs
    bins = {}
    for rt in ("GPU", "sim"):
        m = re.search(rt + r" strict loss rate by admission wait \(descriptive\): (.*)", text)
        bins[rt] = [(int(a), int(b)) for a, b in re.findall(r"(\d+)/(\d+) \(", m.group(1))]
        assert len(bins[rt]) == 4
    return pairs, bins


def phase2_figure(results: Path, out: Path) -> None:
    pts = parse_strict_screen(results)
    pairs, bins = parse_gpu_diag(results)
    fig, (ax1, ax2, ax3) = plt.subplots(1, 3, figsize=(7.0, 1.85),
                                        gridspec_kw={"width_ratios": [1.15, 1.0, 1.0]})

    # (a) simulator re-screen: paired B - A vs B's mean queueing, 30 dev seeds at 0.05 tasks/s.
    q = [p[2] for p in pts]
    d = [p[1] for p in pts]
    r = pearson(q, d)
    print(f"#18 0.05/s: n={len(pts)} mean B-A {sum(d)/len(d):+.3f}; corr(B-A, B queueing) = {r:.2f}; "
          f"regressions {sum(x < 0 for x in d)}, ties {sum(x == 0 for x in d)}")
    ax1.axhline(0, color=GRAY, lw=0.6)
    ax1.scatter(q, d, s=14, color=ORANGE, edgecolor="white", linewidth=0.5, zorder=3)
    ax1.set_xlabel("Strict arm: mean admission wait (s)")
    ax1.set_ylabel("Strict $-$ FIFO goodput\n(tasks/min, per seed)")
    ax1.set_title("(a) Simulator, 30 dev seeds, 0.05/s", loc="left")
    ax1.text(0.97, 0.95, f"Pearson $r$ = $-${abs(r):.2f}" if r < 0 else f"Pearson $r$ = {r:.2f}", transform=ax1.transAxes, ha="right", va="top",
             fontsize=7)
    ax1.grid(lw=0.4, color="#eeeeee")

    # (b) GPU vs simulator, paired per seed.
    seeds = [p[0] for p in pairs]
    gpu = [p[1] for p in pairs]
    sim = [p[2] for p in pairs]
    for s, g, m in pairs:
        print(f"diag seed {s}: GPU B-A {g:+.3f}, sim B-A {m:+.3f}")
    x = range(len(seeds))
    w = 0.38
    ax2.axhline(0, color=GRAY, lw=0.6)
    ax2.bar([i - w / 2 - 0.01 for i in x], gpu, w, color=BLUE, label="GPU (llama-server)")
    ax2.bar([i + w / 2 + 0.01 for i in x], sim, w, color=ORANGE, hatch="////", edgecolor="white",
            linewidth=0, label="Simulator, same tasks")
    ax2.set_xticks(list(x))
    ax2.set_xticklabels([str(s) for s in seeds])
    ax2.set_xlabel("Development seed (0.05/s, 16k, N = 8)")
    ax2.set_ylabel("Strict $-$ FIFO (tasks/min)")
    ax2.set_title("(b) GPU diagnostic vs simulator", loc="left")
    ax2.legend(frameon=False, loc="lower right", handlelength=1.2)
    ax2.grid(axis="y", lw=0.4, color="#eeeeee")

    # (c) context loss of returning requests by admission wait, strict arm.
    labels = ["$\\leq$0.1", "0.1–1", "1–5", ">5"]
    for rt, color, hatch, off in (("GPU", BLUE, None, -w / 2 - 0.01), ("sim", ORANGE, "////", w / 2 + 0.01)):
        rates = [100 * a / b for a, b in bins[rt]]
        print(f"diag {rt} loss by wait bin: " + ", ".join(f"{a}/{b}" for a, b in bins[rt]))
        ax3.bar([i + off for i in range(4)], rates, w, color=color, hatch=hatch,
                edgecolor="white" if hatch else None, linewidth=0)
        for i, (a, b) in enumerate(bins[rt]):
            ax3.text(i + off, 100 * a / b + 2, f"{b}", ha="center", va="bottom", fontsize=6.5,
                     color="#333333")
    ax3.set_xticks(range(4))
    ax3.set_xticklabels(labels)
    ax3.set_ylim(0, 112)
    ax3.set_yticks([0, 25, 50, 75, 100])
    ax3.set_xlabel("Admission wait of returning request (s)")
    ax3.set_ylabel("Retained context lost (%)")
    ax3.set_title("(c) Strict arm: context loss vs wait", loc="left")
    ax3.grid(axis="y", lw=0.4, color="#eeeeee")
    fig.tight_layout(w_pad=1.0)
    fig.savefig(out / "fig-phase2-strict.pdf")
    plt.close(fig)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=Path("docs/reports/final/figures"))
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    phase1_figure(a.results, a.out)
    phase2_figure(a.results, a.out)


if __name__ == "__main__":
    main()
