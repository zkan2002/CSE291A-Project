"""Unloaded completion time, task SLO and goodput.

Experiments run end-to-end through the one-command entry point on the simulated
runtime and virtual clock; only what lands in the run directory (and what
``agentserve analyze`` prints) is checked.
"""

import json
from pathlib import Path

import pytest

from agentserve.cli import main

CONFIG = """\
[run]
seed = {seed}
duration_s = {duration_s}

[workload]
arrival_rate_per_s = {arrival_rate}

[[workload.classes]]
name = "one-step"
weight = 1.0
initial_context_tokens = 500
output_tokens = 50
steps = 1

[[workload.classes]]
name = "three-step"
weight = 1.0
initial_context_tokens = 500
output_tokens = 50
steps = 3
tool_result_tokens = 200
tool_delay_median_s = 1.0

[policy]
name = "task_level_fifo"
concurrency = {concurrency}

[runtime]
kind = "simulated"
n_slots = {n_slots}
memory_budget_tokens = {memory_budget}
prompt_token_s = {prompt_token_s}
output_token_s = 0.01
{runtime_extra}
"""


def write_config(tmp_path: Path, *, seed=1, duration_s=60, arrival_rate=0.5,
                 concurrency=4, n_slots=4, memory_budget=32768, prompt_token_s=0.0002,
                 runtime_extra="", name="config") -> Path:
    path = tmp_path / f"{name}.toml"
    path.write_text(CONFIG.format(seed=seed, duration_s=duration_s, arrival_rate=arrival_rate,
                                  concurrency=concurrency, n_slots=n_slots,
                                  memory_budget=memory_budget, prompt_token_s=prompt_token_s,
                                  runtime_extra=runtime_extra))
    return path


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line]


def test_every_agent_task_has_its_unloaded_completion_time_slo_and_timeout_recorded(tmp_path):
    run_dir = tmp_path / "run"

    main(["run", str(write_config(tmp_path)), "--out", str(run_dir)])

    tasks = read_jsonl(run_dir / "tasks.jsonl")
    unloaded = {u["task_id"]: u for u in read_jsonl(run_dir / "unloaded.jsonl")}
    assert sorted(unloaded) == sorted(t["task_id"] for t in tasks)
    for t in tasks:
        u = unloaded[t["task_id"]]
        assert u["task_class"] == t["task_class"]
        assert u["failure"] is None
        assert u["slo_s"] == pytest.approx(3 * u["unloaded_completion_s"])
        assert u["hard_timeout_s"] == pytest.approx(10 * u["unloaded_completion_s"])
        if t["task_class"] == "one-step":
            # alone: 500 prompt tokens x 0.2 ms + 50 output tokens x 10 ms
            assert u["unloaded_completion_s"] == pytest.approx(0.6)
        else:
            # three steps of compute (prompts 500, 750, 1000 tokens) plus two tool delays
            assert u["unloaded_completion_s"] > 0.45 + 1.5


CACHING_OFF = "cache_prompt = false"
OFFLOAD = "cache_ram_tokens = 50000\ncache_idle_slots = true"


def test_task_slos_do_not_depend_on_the_cache_policy_or_memory_budget(tmp_path):
    # caching off makes every agent step recompute its whole prompt, and a small
    # budget makes multi-step agent tasks lose retained context: neither may move
    # the task SLOs the configurations are compared against
    runs = {
        "resident": write_config(tmp_path, name="resident"),
        "off": write_config(tmp_path, runtime_extra=CACHING_OFF, name="off"),
        "offload": write_config(tmp_path, runtime_extra=OFFLOAD, name="offload"),
        "small": write_config(tmp_path, memory_budget=2048, name="small"),
    }
    for name, config in runs.items():
        main(["run", str(config), "--out", str(tmp_path / name)])

    reference = (tmp_path / "resident" / "unloaded.jsonl").read_bytes()
    for name in ("off", "offload", "small"):
        assert (tmp_path / name / "unloaded.jsonl").read_bytes() == reference, name
    # measured at the reference budget, where every agent task fits on its own
    assert all(u["failure"] is None for u in read_jsonl(tmp_path / "small" / "unloaded.jsonl"))


def test_the_reference_memory_budget_is_configurable(tmp_path):
    config = write_config(tmp_path, name="tiny-reference")
    config.write_text(config.read_text().replace(
        "[run]\n", "[run]\nreference_memory_budget = 600\n"))

    main(["run", str(config), "--out", str(tmp_path / "run")])

    # the three-step class needs more than 600 tokens: it fails even when run alone
    unloaded = read_jsonl(tmp_path / "run" / "unloaded.jsonl")
    assert {u["failure"] for u in unloaded if u["task_class"] == "three-step"} == {
        "exceeds_context"}
    assert {u["failure"] for u in unloaded if u["task_class"] == "one-step"} == {None}


def test_unloaded_completion_times_are_cached_per_workload_and_runtime_speed(tmp_path):
    cache = tmp_path / "cache"
    runs = {
        "n2": write_config(tmp_path, concurrency=2, name="n2"),
        "n4": write_config(tmp_path, concurrency=4, name="n4"),         # policy differs
        "small": write_config(tmp_path, memory_budget=8192, name="small"),  # budget differs
        "off": write_config(tmp_path, runtime_extra=CACHING_OFF, name="off"),  # cache policy
        "slow": write_config(tmp_path, prompt_token_s=0.0004, name="slow"),  # runtime speed
    }
    for name, config in runs.items():
        main(["run", str(config), "--out", str(tmp_path / name),
              "--unloaded-cache", str(cache)])

    # neither the admission policy, the budget nor the cache policy changes the
    # measurement (it is taken on the reference runtime config); the runtime's speed does
    assert len(list(cache.iterdir())) == 2
    assert ((tmp_path / "n2" / "unloaded.jsonl").read_bytes()
            == (tmp_path / "n4" / "unloaded.jsonl").read_bytes())

    # a cached measurement is reused, not re-measured
    for entry in cache.iterdir():
        cached = json.loads(entry.read_text())
        for r in cached["records"]:
            r["unloaded_completion_s"] = 1234.0
        entry.write_text(json.dumps(cached))
    main(["run", str(runs["n2"]), "--out", str(tmp_path / "again"),
          "--unloaded-cache", str(cache)])
    again = read_jsonl(tmp_path / "again" / "unloaded.jsonl")
    assert all(u["unloaded_completion_s"] == 1234.0 for u in again)


def test_unloaded_completion_times_are_cached_per_agent_task_across_rates_and_slot_counts(tmp_path):
    cache = tmp_path / "cache"
    main(["run", str(write_config(tmp_path, arrival_rate=0.5, name="slow")),
          "--out", str(tmp_path / "slow"), "--unloaded-cache", str(cache)])
    [entry] = cache.iterdir()
    cached = json.loads(entry.read_text())
    for r in cached["records"]:
        r["unloaded_completion_s"] = 1234.0
    entry.write_text(json.dumps(cached))

    # same seed at a higher arrival rate, on more slots: the same agent tasks come
    # first, then more of them; running alone, the slot count makes no difference
    main(["run", str(write_config(tmp_path, arrival_rate=1.0, concurrency=8, n_slots=8,
                                  name="fast")),
          "--out", str(tmp_path / "fast"), "--unloaded-cache", str(cache)])

    slow = read_jsonl(tmp_path / "slow" / "unloaded.jsonl")
    fast = read_jsonl(tmp_path / "fast" / "unloaded.jsonl")
    assert len(fast) > len(slow)
    reused = [u for u in fast if u["unloaded_completion_s"] == 1234.0]
    assert sorted(u["task_id"] for u in reused) == sorted(u["task_id"] for u in slow)
    # only the agent tasks not measured before were measured
    assert all(u["unloaded_completion_s"] < 100 for u in fast if u not in reused)
    assert len(list(cache.iterdir())) == 1


def test_transient_failures_of_the_unloaded_measurement_are_measured_again(tmp_path):
    # a real server can fail a model request for reasons that have nothing to do
    # with the agent task (a lost connection, an HTTP timeout): such a failure must
    # not stick to the agent task in the cache; failing because it does not fit must
    from agentserve import unloaded
    from agentserve.experiment import load_config, workload_tasks

    tasks = workload_tasks(load_config(write_config(tmp_path)))[:5]
    first = {t.task_id: f for t, f in zip(tasks, [
        None, "server_error", "timeout", "exceeds_context", "pool_exhausted"])}
    measured: list[list[int]] = []

    def measure(outcomes):
        def fn(subset, on_record=None):
            measured.append([t.task_id for t in subset])
            return [unloaded.UnloadedRecord.from_measurement(
                t.task_id, t.task_class, 1.0, outcomes.get(t.task_id)) for t in subset]
        return fn

    cache = tmp_path / "cache"
    unloaded.cached({"runtime": "x"}, cache, tasks, measure(first))
    again = unloaded.cached({"runtime": "x"}, cache, tasks, measure({}))

    transient = [tasks[1].task_id, tasks[2].task_id]
    assert measured[1] == transient
    by_id = {r.task_id: r for r in again}
    assert [by_id[t].failure for t in transient] == [None, None]  # it worked this time
    assert by_id[tasks[3].task_id].failure == "exceeds_context"  # from the cache
    assert by_id[tasks[4].task_id].failure == "pool_exhausted"


def test_a_crash_during_the_unloaded_measurement_keeps_the_agent_tasks_measured_so_far(
        tmp_path, monkeypatch):
    # at long tool delays the unloaded measurement takes tens of minutes, so each
    # agent task is saved to the cache as soon as it is measured, not at the end
    from agentserve import unloaded
    from agentserve.experiment import load_config, run_experiment

    config = load_config(write_config(tmp_path))
    cache = tmp_path / "cache"
    real_run, calls = unloaded.Proxy.run, []

    async def crash_on_the_third_agent_task(self, specs):
        calls.append(specs[0].task_id)
        if len(calls) == 3:
            raise RuntimeError("server crashed")
        return await real_run(self, specs)

    monkeypatch.setattr(unloaded.Proxy, "run", crash_on_the_third_agent_task)
    with pytest.raises(RuntimeError, match="server crashed"):
        run_experiment(config, tmp_path / "crashed", unloaded_cache_dir=cache)
    monkeypatch.setattr(unloaded.Proxy, "run", real_run)

    [path] = cache.iterdir()
    saved = json.loads(path.read_text())["records"]
    assert len(saved) == 2

    real_measure, measured = unloaded.measure, []

    def counting_measure(tasks, **kwargs):
        measured.extend(t.task_id for t in tasks)
        return real_measure(tasks, **kwargs)

    monkeypatch.setattr(unloaded, "measure", counting_measure)
    run_experiment(config, tmp_path / "resumed", unloaded_cache_dir=cache)

    every = sorted(u["task_id"] for u in read_jsonl(tmp_path / "resumed" / "unloaded.jsonl"))
    assert sorted(measured) == every[2:]  # the first two came from the cache


def analyze(run_dir: Path, capsys) -> dict[str, float]:
    capsys.readouterr()
    main(["analyze", str(run_dir)])
    metrics = {}
    for line in capsys.readouterr().out.splitlines():
        name, value = line.split(": ")
        metrics[name] = float(value)
    return metrics


def test_under_heavy_load_goodput_falls_below_throughput(tmp_path, capsys):
    run_dir = tmp_path / "run"
    # ~2 agent tasks/s against N=2: agent tasks queue for admission far longer
    # than 3x their unloaded completion time (and some past their 10x hard timeout).
    main(["run", str(write_config(tmp_path, arrival_rate=2.0, concurrency=2)),
          "--out", str(run_dir)])

    metrics = analyze(run_dir, capsys)

    assert metrics["failed_tasks"] < metrics["agent_tasks"]
    assert metrics["throughput_tasks_per_min"] > 0
    assert metrics["goodput_tasks_per_min"] < 0.5 * metrics["throughput_tasks_per_min"]


def test_under_light_load_almost_every_agent_task_meets_its_task_slo(tmp_path, capsys):
    run_dir = tmp_path / "run"
    main(["run", str(write_config(tmp_path, arrival_rate=0.05, concurrency=4, duration_s=600)),
          "--out", str(run_dir)])

    metrics = analyze(run_dir, capsys)

    assert metrics["agent_tasks"] > 10
    assert metrics["slo_attainment"] > 0.9
