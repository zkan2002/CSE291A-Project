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


# --- the strict-only re-screen (issue #18, docs/research/phase2-strict-pilot-plan.md) ------------

N30 = list(range(6, 36))


def _by_seeds(arms: dict[str, dict[float, list[float]]], seeds=N30):
    """by[(arm, rate)][seed] with the given goodputs on the given seeds."""
    return {(f"{name}(N=8)", rate): {s: {"goodput": g, "long_done": 0} for s, g in zip(seeds, gs)}
            for name, rates in arms.items() for rate, gs in rates.items()}


FIFO30 = {r: [1.0 + 0.125 * (i % 7) for i in range(30)] for r in RATES}


def _strict30(deltas):
    return {r: [g + d for g, d in zip(FIFO30[r], deltas[r])] for r in RATES}


def test_t_critical_values_beyond_nine_df_are_exact():
    assert score._T95[29] == pytest.approx(2.045, abs=5e-4)
    assert score._T95[19] == pytest.approx(2.093, abs=5e-4)
    assert all(score._T95[df] > 1.96 for df in range(1, 61))


def test_strict_only_qualifies():
    gain = {r: [0.25 if i % 3 else 0.0 for i in range(30)] for r in RATES}
    by = _by_seeds({score.FIFO: FIFO30, score.STRICT: _strict30(gain)})
    assert score.select_strict(by, incomplete=False, n_seeds=30) == score.STRICT


def test_strict_only_ci_including_zero_is_inconclusive():
    noisy = {r: [0.875 if i % 2 else -0.75 for i in range(30)] for r in RATES}
    by = _by_seeds({score.FIFO: FIFO30, score.STRICT: _strict30(noisy)})
    c = score.contrast(by, score.FIFO, score.STRICT)
    assert c["n"] == 30 and c["mean"] > 0 and c["lo"] < 0
    assert score.select_strict(by, incomplete=False, n_seeds=30) == "INCONCLUSIVE"


def test_strict_only_negative_rate_is_inconclusive():
    mixed = {0.025: [-0.125] * 30, 0.05: [1.0] * 30}
    by = _by_seeds({score.FIFO: FIFO30, score.STRICT: _strict30(mixed)})
    assert score.contrast(by, score.FIFO, score.STRICT)["lo"] > 0
    assert score.select_strict(by, incomplete=False, n_seeds=30) == "INCONCLUSIVE"


def test_strict_only_missing_seed_is_refused():
    gain = {r: [0.5] * 30 for r in RATES}
    by = _by_seeds({score.FIFO: FIFO30, score.STRICT: _strict30(gain)})
    del by[(f"{score.STRICT}(N=8)", 0.05)][35]
    assert score.select_strict(by, incomplete=False, n_seeds=30) == "REFUSED"
    full = _by_seeds({score.FIFO: FIFO30, score.STRICT: _strict30(gain)})
    assert score.select_strict(full, incomplete=True, n_seeds=30) == "REFUSED"
    assert score.select_strict(full, incomplete=False, n_seeds=35) == "REFUSED"


def test_strict_only_sensitivity_skips_the_absent_bypass_contrast(capsys):
    gain = {r: [0.25] * 30 for r in RATES}
    neg = {r: [-0.25] * 30 for r in RATES}
    cal = _by_seeds({score.FIFO: FIFO30, score.STRICT: _strict30(gain)})
    d10 = _by_seeds({score.FIFO: FIFO30, score.STRICT: _strict30(neg)})
    score.sensitivity(cal, d10, "delay-10s")
    out = capsys.readouterr().out
    assert "bypass" not in out and "nan" not in out
    assert "strict - FIFO pooled: primary +0.250, delay-10s -0.250  SIGN CHANGE: depends on delay-10s" in out


# --- the three-arm TTL pilot (docs/research/phase2-ttl-pilot-plan.md) -----------------------------

N30_TTL = list(range(36, 66))


def _ttl_by(strict_deltas, ttl_deltas, seeds=N30_TTL):
    """A, B and D on the TTL pilot's seeds, with queueing and cached fraction for P4.2."""
    by = _by_seeds({score.FIFO: FIFO30, score.STRICT: _strict30(strict_deltas),
                    score.TTL: _strict30(ttl_deltas)}, seeds)
    for rows in by.values():
        for row in rows.values():
            row.update(queue_mean_s=1.0, cached_fraction=0.5)
    return by


def test_ttl_qualifies_on_its_own_contrast_with_fifo_whatever_strict_does():
    gain = {r: [0.25 if i % 3 else 0.0 for i in range(30)] for r in RATES}
    loss = {r: [-0.5] * 30 for r in RATES}
    assert score.select_ttl(_ttl_by(loss, gain), incomplete=False, n_seeds=30) == score.TTL


def test_ttl_negative_at_one_rate_is_inconclusive():
    mixed = {0.025: [1.0] * 30, 0.05: [-0.125] * 30}
    by = _ttl_by({r: [0.0] * 30 for r in RATES}, mixed)
    assert score.contrast(by, score.FIFO, score.TTL)["lo"] > 0
    assert score.select_ttl(by, incomplete=False, n_seeds=30) == "INCONCLUSIVE"


def test_ttl_pilot_missing_strict_arm_seed_is_refused():
    gain = {r: [0.5] * 30 for r in RATES}
    by = _ttl_by(gain, gain)
    del by[(f"{score.STRICT}(N=8)", 0.025)][40]
    assert score.select_ttl(by, incomplete=False, n_seeds=30) == "REFUSED"
    assert score.select_ttl(_ttl_by(gain, gain), incomplete=True, n_seeds=30) == "REFUSED"


def test_ttl_pilot_reports_ttl_minus_strict_and_its_sign_checks(capsys):
    up = {r: [0.25] * 30 for r in RATES}
    score.select_ttl(_ttl_by(up, up), incomplete=False, n_seeds=30)
    out = capsys.readouterr().out
    assert "retention accounting (footprint_ttl_fifo - footprint_fifo), reported, not a check: pooled +0.000" in out
    assert "P4.2 at 0.05/s" in out
    score.sensitivity(_ttl_by(up, up), _ttl_by(up, {r: [-0.25] * 30 for r in RATES}), "delay-10s")
    out = capsys.readouterr().out
    assert "ttl - FIFO pooled: primary +0.250, delay-10s -0.250  SIGN CHANGE: depends on delay-10s" in out
    assert "ttl - strict pooled: primary +0.000, delay-10s -0.500  SIGN CHANGE: depends on delay-10s" in out
