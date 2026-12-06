"""Each baseline's best fixed N comes from a fixed rule: highest mean goodput at the tuning rate
and one tool delay, resident (Phase 1 Stage A2; Phase 2's re-tune at 10 s, D8)."""

import csv
import tomllib

import pytest

from agentserve.best_n import best_n, grids, main, tuning


def _row(policy, n, budget, goodput, rate=0.1, cache="resident", delay=1.0):
    return {"policy": policy, "concurrency": str(n), "memory_budget_tokens": str(budget),
            "arrival_rate_per_s": str(rate), "cache_policy": cache,
            "tool_delay_median_s": str(delay), "goodput_tasks_per_min_mean": str(goodput)}


def test_picks_the_highest_mean_goodput_per_baseline_and_budget():
    rows = [
        _row("task_level_fifo", 4, 16384, 2.73), _row("task_level_fifo", 8, 16384, 2.58),
        _row("task_level_fifo", 8, 32768, 2.70), _row("task_level_fifo", 16, 32768, 3.1),
        _row("request_level_fifo", 8, 16384, 2.58), _row("request_level_fifo", 16, 16384, 1.2),
    ]
    assert best_n(rows) == {("task_level_fifo", 16384): 4, ("task_level_fifo", 32768): 16,
                            ("request_level_fifo", 16384): 8}


def test_ignores_other_rates_cache_policies_and_nan():
    rows = [
        _row("task_level_fifo", 4, 16384, 1.0),
        _row("task_level_fifo", 8, 16384, 9.0, rate=0.05),
        _row("task_level_fifo", 2, 16384, 9.0, cache="off"),
        _row("task_level_fifo", 16, 16384, float("nan")),
    ]
    assert best_n(rows) == {("task_level_fifo", 16384): 4}


def test_ties_go_to_the_smaller_n():
    rows = [_row("task_level_fifo", 8, 16384, 2.0), _row("task_level_fifo", 4, 16384, 2.0)]
    assert best_n(rows) == {("task_level_fifo", 16384): 4}


def test_grids_are_valid_sweep_toml_for_the_requested_budgets():
    text = grids({("task_level_fifo", 16384): 4, ("request_level_fifo", 8192): 16}, [0.025, 0.05],
                 budgets=[16384, 32768])
    parsed = tomllib.loads(text)["grid"]
    assert parsed == [{"policy": ["task_level_fifo"], "concurrency": [4], "memory_budget": [16384],
                       "arrival_rate": [0.025, 0.05], "cache_policy": ["resident"]}]


def test_refuses_to_pick_across_tool_delays_unless_one_is_chosen():
    # at 1 s N = 4 wins; at 10 s N = 4 becomes slot-bound and N = 8 wins
    rows = [_row("task_level_fifo", 4, 16384, 2.7), _row("task_level_fifo", 8, 16384, 2.5),
            _row("task_level_fifo", 4, 16384, 1.9, delay=10.0),
            _row("task_level_fifo", 8, 16384, 2.4, delay=10.0)]

    with pytest.raises(ValueError, match="tool delay"):
        best_n(rows)
    assert best_n(rows, tool_delay=10.0) == {("task_level_fifo", 16384): 8}
    assert best_n(rows, tool_delay=1.0) == {("task_level_fifo", 16384): 4}


def test_reports_without_a_tool_delay_column_still_work():
    rows = [_row("task_level_fifo", 4, 16384, 2.7), _row("task_level_fifo", 8, 16384, 2.5)]
    for r in rows:
        del r["tool_delay_median_s"]
    assert best_n(rows) == {("task_level_fifo", 16384): 4}


def _ci_row(n, goodput, ci, pool=0.0, timeout=0.0, late=0.0, budget=16384):
    row = _row("task_level_fifo", n, budget, goodput, delay=10.0)
    row.update({"goodput_tasks_per_min_ci95": str(ci), "failure_rate.pool_exhausted_mean": str(pool),
                "failure_rate.timeout_mean": str(timeout), "late_rate_mean": str(late)})
    return row


def test_tuning_states_each_n_with_its_ci_failure_causes_and_overlap_with_the_best():
    rows = [_ci_row(2, 1.0, 0.2, timeout=0.6), _ci_row(4, 2.0, 0.1, late=0.19),
            _ci_row(8, 2.4, 0.2, pool=0.3), _ci_row(16, 2.1, 0.5, pool=0.5)]

    t = tuning(rows, tool_delay=10.0)[("task_level_fifo", 16384)]

    assert t.best == 8 and not t.boundary
    by_n = {c.n: c for c in t.candidates}
    assert [c.n for c in t.candidates] == [2, 4, 8, 16]
    assert (by_n[8].goodput, by_n[8].ci95) == (2.4, 0.2)
    assert (by_n[2].timeout, by_n[4].late, by_n[16].pool_exhausted) == (0.6, 0.19, 0.5)
    # [1.9, 2.1] and [0.8, 1.2] clear the best's [2.2, 2.6]; [1.6, 2.6] overlaps it
    assert {n for n, c in by_n.items() if c.overlaps_best} == {16}
    # neighbouring N: 2-4 and 4-8 clear each other; 8 [2.2, 2.6] and 16 [1.6, 2.6] overlap
    assert {n for n, c in by_n.items() if c.overlaps_next} == {8}
    assert best_n(rows, tool_delay=10.0) == {("task_level_fifo", 16384): 8}


def test_a_best_n_at_the_largest_n_tried_is_a_boundary_result():
    rows = [_ci_row(4, 2.0, 0.1), _ci_row(8, 2.4, 0.2), _ci_row(16, 2.9, 0.2),
            _ci_row(4, 2.0, 0.1, budget=32768), _ci_row(16, 1.0, 0.1, budget=32768)]

    t = tuning(rows)

    assert t[("task_level_fifo", 16384)].boundary
    assert not t[("task_level_fifo", 32768)].boundary


def test_pooled_reports_keep_each_machines_row_and_mark_one_best(tmp_path, capsys):
    # Phase 1 pooled two equivalent machines: one row per report for a shared configuration
    (tmp_path / "report-a").mkdir()
    (tmp_path / "report-b").mkdir()
    a = _write_csv(tmp_path / "report-a" / "configurations.csv",
                   [_ci_row(4, 2.7, 0.5), _ci_row(8, 2.5, 0.6)])
    b = _write_csv(tmp_path / "report-b" / "configurations.csv", [_ci_row(4, 2.9, 0.6)])

    err = _cli(capsys, [str(a), str(b), "--rates", "0.05"]).err

    assert "best N: task_level_fifo at 16384 -> 4" in err
    rows = [line for line in err.splitlines() if "+/-" in line]
    assert [line.split()[0] for line in rows] == ["4", "*", "8"]
    assert [line for line in rows if line.split()[0] == "*"][0].endswith("report-b")
    assert "report-a" in rows[0] and "overlaps" in rows[0]


def test_the_cli_reports_the_tuning_on_stderr_and_flags_a_boundary(tmp_path, capsys):
    csv_path = _write_csv(tmp_path / "configurations.csv",
                          [_ci_row(8, 2.4, 0.2), _ci_row(16, 2.9, 0.6, pool=0.25)])

    err = _cli(capsys, [str(csv_path), "--rates", "0.05"]).err

    assert "best N: task_level_fifo at 16384 -> 16" in err
    assert "boundary" in err
    assert "2.900 +/- 0.600" in err and "25%" in err


def test_a_tool_delay_no_report_row_has_is_refused_not_an_empty_choice(tmp_path, capsys):
    csv_path = _write_csv(tmp_path / "configurations.csv", [_ci_row(8, 2.4, 0.2)])

    with pytest.raises(SystemExit) as e:
        main([str(csv_path), "--rates", "0.05", "--tool-delay", "4"])

    assert e.value.code != 0
    assert "no resident configurations" in capsys.readouterr().err


def _write_csv(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return path


def _cli(capsys, argv):
    capsys.readouterr()
    assert main(argv) == 0
    return capsys.readouterr()


@pytest.mark.parametrize("flag", [[], ["--tool-delay", "10"]])
def test_grids_tuned_at_a_long_tool_delay_run_at_that_delay(tmp_path, capsys, flag):
    # without tool_delay the grid would run at the base config's 1 s, not the delay N was tuned at
    csv_path = _write_csv(tmp_path / "configurations.csv", [
        _row("task_level_fifo", 4, 16384, 1.9, delay=10.0),
        _row("task_level_fifo", 8, 16384, 2.4, delay=10.0)])

    parsed = tomllib.loads(_cli(capsys, [str(csv_path), "--rates", "0.025", "0.05", *flag]).out)

    assert parsed["grid"] == [{"policy": ["task_level_fifo"], "concurrency": [8],
                               "memory_budget": [16384], "arrival_rate": [0.025, 0.05],
                               "cache_policy": ["resident"], "tool_delay": [10.0]}]


def test_grids_tuned_at_the_default_tool_delay_keep_phase_1s_axes(tmp_path, capsys):
    # no tool_delay axis, so the generated sweep runs keep Phase 1's names
    csv_path = _write_csv(tmp_path / "configurations.csv",
                          [_row("task_level_fifo", 4, 16384, 2.7)])

    parsed = tomllib.loads(_cli(capsys, [str(csv_path), "--rates", "0.05"]).out)

    assert parsed["grid"] == [{"policy": ["task_level_fifo"], "concurrency": [4],
                               "memory_budget": [16384], "arrival_rate": [0.05],
                               "cache_policy": ["resident"]}]
