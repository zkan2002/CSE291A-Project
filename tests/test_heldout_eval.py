"""The held-out evaluation's configs and scorer (docs/research/heldout-eval-plan.md).

The scorer test runs a tiny simulated sweep on evaluation seeds 1001-1002, outside the
pre-registered seeds 1-30, with a short window."""

import copy
import importlib.util
import sys
from pathlib import Path

import pytest

from agentserve.sweep import expand, load_sweep, run_sweep

ROOT = Path(__file__).resolve().parent.parent
CONFIGS = ROOT / "configs"


def _script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(ROOT / "scripts"))
    spec.loader.exec_module(mod)
    return mod


def test_generated_configs_are_committed_unchanged(tmp_path, monkeypatch):
    gen = _script("heldout_eval_configs")
    monkeypatch.setattr(gen, "ROOT", tmp_path)
    (tmp_path / "configs").mkdir()
    gen.main()
    made = [f for f in (tmp_path / "configs").rglob("*.toml")]
    assert len(made) == 16
    for f in made:
        rel = f.relative_to(tmp_path / "configs")
        assert f.read_text(encoding="utf-8") == (CONFIGS / rel).read_text(encoding="utf-8"), rel


@pytest.mark.parametrize("delay", ["10", "1"])
def test_per_seed_gpu_configs_add_up_to_the_full_grid(delay):
    full = {r.name: r.config for r in expand(load_sweep(CONFIGS / f"heldout-gpu-d{delay}.toml"))}
    parts = {}
    for s in range(1, 6):
        rs = expand(load_sweep(CONFIGS / "heldout-gpu" / f"d{delay}-s{s}.toml"))
        assert [r.config["run"]["seed"] for r in rs] == [s] * 3
        parts.update({r.name: r.config for r in rs})
    assert parts == full


@pytest.mark.parametrize("name,runs", [
    ("heldout-sim-heldout-poisson.toml", 1080), ("heldout-sim-heldout-bursty.toml", 180),
    ("heldout-sim-fewheavy-poisson.toml", 1080), ("heldout-sim-fewheavy-bursty.toml", 180),
    ("heldout-gpu-d10.toml", 15), ("heldout-gpu-d1.toml", 15)])
def test_configs_are_eval_only_with_tuned_n(name, runs):
    rs = expand(load_sweep(CONFIGS / name))
    assert len(rs) == runs
    tuned = {("request_level_fifo", 16384, 1.0): 8, ("task_level_fifo", 16384, 1.0): 4,
             ("request_level_fifo", 16384, 10.0): 4, ("task_level_fifo", 16384, 10.0): 8,
             ("footprint_fifo", 16384, 1.0): 8, ("footprint_fifo", 16384, 10.0): 8}
    for r in rs:
        c = r.config
        assert c["run"]["split"] == "eval"
        assert 1 <= c["run"]["seed"] <= 30
        budget = c["server"]["memory_budget"] if "server" in c else c["runtime"]["memory_budget_tokens"]
        key = (c["policy"]["name"], budget, c["workload"]["tool_delay_median_s"])
        if budget == 16384:
            assert c["policy"]["concurrency"] == tuned[key], r.name
        else:
            assert c["policy"]["concurrency"] == 16, r.name


def test_gpu_configs_keep_each_seed_triple_together():
    for name in ("heldout-gpu-d10.toml", "heldout-gpu-d1.toml"):
        seeds = [r.config["run"]["seed"] for r in expand(load_sweep(CONFIGS / name))]
        assert seeds == [s for s in range(1, 6) for _ in range(3)]


def test_scorer_contrasts_on_a_tiny_eval_sweep(tmp_path, capsys):
    score = _script("heldout_eval_score")
    sweep = load_sweep(CONFIGS / "heldout-sim-heldout-poisson.toml")
    sweep = copy.deepcopy(sweep)
    sweep["sweep"]["seeds"] = [1001, 1002]
    sweep["base"]["run"]["duration_s"] = 120
    sweep["base"]["run"]["warmup_s"] = 0
    sweep["grid"] = [g for g in sweep["grid"] if g["memory_budget"] == [16384] and g["tool_delay"] == [1.0]]
    for g in sweep["grid"]:
        g["arrival_rate"] = [0.05]
    run_sweep(sweep, tmp_path)
    by, notes = score.load([tmp_path])
    assert notes == []
    key = ("poisson", 16384, 0.05, 1.0)
    assert set(by[key]) == {"A", "T", "S"} and set(by[key]["S"]) == {1001, 1002}
    res = score.report(by, "t")
    c = res[key]
    assert len(c["diffs"]) == 2 and c["better"] + c["tied"] + c["worse"] == 2
    out = capsys.readouterr().out
    assert "S-best(" in out and "matched seeds" in out


def test_scorer_refuses_dev_runs(tmp_path):
    score = _script("heldout_eval_score")
    sweep = copy.deepcopy(load_sweep(CONFIGS / "heldout-sim-heldout-bursty.toml"))
    sweep["sweep"]["seeds"] = [1001]
    sweep["base"]["run"].update(split="dev", duration_s=60, warmup_s=0)
    sweep["grid"] = sweep["grid"][:1]
    run_sweep(sweep, tmp_path)
    with pytest.raises(SystemExit):
        score.load([tmp_path])
