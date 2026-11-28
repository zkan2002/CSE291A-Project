"""The committed sweep config for re-tuning best N at a 10 s tool delay (Phase 2 D8, #17)
expands to exactly the grid the ticket specifies, checked through the sweep runs it gives."""

from collections import Counter
from pathlib import Path

from agentserve.analysis import config_params
from agentserve.sweep import expand, load_sweep
from agentserve.workload import WorkloadConfig

CONFIG = Path(__file__).parent.parent / "configs" / "phase2-retune-n-delay10.toml"


def _runs():
    return expand(load_sweep(CONFIG))


def test_both_baselines_every_n_and_both_budgets_at_rate_0_1_resident_10_s_five_dev_seeds():
    runs = _runs()
    params = [config_params(r.config) for r in runs]
    configurations = Counter((p["policy"], p["concurrency"], p["memory_budget_tokens"]) for p in params)

    assert len(runs) == 100
    assert sorted(configurations) == sorted(
        (policy, n, budget) for policy in ("task_level_fifo", "request_level_fifo")
        for n in (1, 2, 4, 8, 16) for budget in (16384, 32768))
    assert set(configurations.values()) == {5}                      # 20 configurations x 5 seeds
    assert {(p["arrival_rate_per_s"], p["cache_policy"], p["tool_delay_median_s"]) for p in params} \
        == {(0.1, "resident", 10.0)}
    assert {r.config["run"]["split"] for r in runs} == {"dev"}
    assert sorted({r.config["run"]["seed"] for r in runs}) == [1, 2, 3, 4, 5]
    assert {c.tool_delay_sigma for r in runs
            for c in WorkloadConfig.from_config(r.config["workload"]).classes} == {0.5}
    assert all(r.is_real for r in runs)


def test_fastest_grids_run_first_so_large_n_completes_before_small_n():
    # small N drains until hard timeouts at 10 s, so N = 1-2 go last
    ns = [r.config["policy"]["concurrency"] for r in _runs()]
    assert max(i for i, n in enumerate(ns) if n >= 4) < min(i for i, n in enumerate(ns) if n <= 2)


def test_the_runtime_slots_follow_n():
    for r in _runs():
        assert r.config["server"]["slots"] == r.config["policy"]["concurrency"]
