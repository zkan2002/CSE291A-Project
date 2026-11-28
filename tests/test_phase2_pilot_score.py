"""The Phase 2 pilot's selection rule (scripts/phase2_pilot_score.py, decisions D4-D5)."""

import importlib.util
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "phase2_pilot_score", Path(__file__).parents[1] / "scripts" / "phase2_pilot_score.py")
score = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(score)

RATES = (0.025, 0.05)
FIFO_GOODPUT = {0.025: [1.0, 1.0, 1.0, 1.0, 1.375], 0.05: [2.125, 2.875, 1.625, 1.75, 2.75]}


def _by(arms: dict[str, dict[float, list[float]]], long_done: dict[str, dict[float, int]] | None = None):
    """by[(arm, rate)][seed] with the given goodputs (seeds 1-5); long_done split over seed 1."""
    by = {}
    for name, rates in arms.items():
        for rate, goodputs in rates.items():
            seeds = {}
            for seed, g in enumerate(goodputs, start=1):
                done = (long_done or {}).get(name, {}).get(rate, 10) if seed == 1 else 0
                seeds[seed] = {"goodput": g, "long_done": done}
            by[(f"{name}(N=8)", rate)] = seeds
    return by


def _shift(base, deltas):
    return {r: [g + d for g, d in zip(base[r], deltas[r])] for r in RATES}


GAIN = {0.025: [0.25, 0.125, 0.375, 0.0, 0.25], 0.05: [0.5, 0.375, 0.625, 0.25, 0.5]}
STRICT = _shift(FIFO_GOODPUT, GAIN)


def _select(arms, long_done=None, incomplete=False):
    return score.select(_by(arms, long_done), incomplete)


def test_all_ties_is_inconclusive():
    assert _select({score.FIFO: FIFO_GOODPUT, score.STRICT: FIFO_GOODPUT,
                    score.BYPASS: FIFO_GOODPUT}) == "INCONCLUSIVE"


def test_strict_qualifies_and_bypass_adds_nothing():
    assert _select({score.FIFO: FIFO_GOODPUT, score.STRICT: STRICT, score.BYPASS: STRICT}) == score.STRICT


def test_bypass_qualifies():
    bypass = _shift(STRICT, GAIN)
    assert _select({score.FIFO: FIFO_GOODPUT, score.STRICT: STRICT, score.BYPASS: bypass}) == score.BYPASS


def test_bypass_below_margin_keeps_strict():
    small = {0.025: [0.125, 0.0, 0.125, 0.0, 0.125], 0.05: [0.125, 0.125, 0.0, 0.125, 0.125]}
    c = score.contrast(_by({score.STRICT: STRICT, score.BYPASS: _shift(STRICT, small)}),
                       score.STRICT, score.BYPASS)
    assert c["lo"] > 0 and c["mean"] < score.MARGIN
    assert _select({score.FIFO: FIFO_GOODPUT, score.STRICT: STRICT,
                    score.BYPASS: _shift(STRICT, small)}) == score.STRICT


def test_bypass_losing_long_tasks_at_one_rate_keeps_strict():
    long_done = {score.STRICT: {0.025: 10, 0.05: 10}, score.BYPASS: {0.025: 10, 0.05: 9}}
    assert _select({score.FIFO: FIFO_GOODPUT, score.STRICT: STRICT,
                    score.BYPASS: _shift(STRICT, GAIN)}, long_done) == score.STRICT


def test_strict_negative_at_one_rate_is_inconclusive_even_if_bypass_gains():
    mixed = {0.025: [-0.125, -0.125, 0.0, -0.125, -0.125], 0.05: [1.0, 1.0, 1.125, 1.0, 1.0]}
    strict = _shift(FIFO_GOODPUT, mixed)
    assert score.contrast(_by({score.FIFO: FIFO_GOODPUT, score.STRICT: strict}),
                          score.FIFO, score.STRICT)["lo"] > 0
    assert _select({score.FIFO: FIFO_GOODPUT, score.STRICT: strict,
                    score.BYPASS: _shift(strict, GAIN)}) == "INCONCLUSIVE"


def test_pooled_ci_is_over_five_seed_averages_of_the_rate_differences():
    c = score.contrast(_by({score.FIFO: FIFO_GOODPUT, score.STRICT: STRICT}), score.FIFO, score.STRICT)
    assert c["n"] == 5
    assert c["seed_avg"] == pytest.approx([(a + b) / 2 for a, b in zip(GAIN[0.025], GAIN[0.05])])


def test_incomplete_pilot_is_refused():
    assert _select({score.FIFO: FIFO_GOODPUT, score.STRICT: STRICT, score.BYPASS: STRICT},
                   incomplete=True) == "REFUSED"


def test_sensitivity_flags_a_sign_change(capsys):
    cal = _by({score.FIFO: FIFO_GOODPUT, score.STRICT: STRICT, score.BYPASS: _shift(STRICT, GAIN)})
    neg = {r: [-g for g in GAIN[r]] for r in RATES}
    dft = _by({score.FIFO: FIFO_GOODPUT, score.STRICT: STRICT, score.BYPASS: _shift(STRICT, neg)})
    score.sensitivity(cal, dft, "default-timing")
    out = capsys.readouterr().out
    assert ("bypass - strict pooled: primary +0.325, default-timing -0.325  "
            "SIGN CHANGE: depends on default-timing") in out
    assert "strict - FIFO pooled: primary +0.325, default-timing +0.325\n" in out
