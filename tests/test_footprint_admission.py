"""Footprint admission (ADR-0005): ``footprint_fifo`` and ``footprint_bypass1``.

Policy-seam tests build each policy through ``build_policy`` and check only the
admissions its ``decide`` returns for a given ``ProxyState``. Simulator-seam tests
run one of the pilot's sweep runs (configs/phase2-sim-pilot.toml) on the simulated
runtime and check it with the pilot's scorer (scripts/phase2_pilot_score.py).
"""

import importlib.util
import random
from collections import Counter
from pathlib import Path

import pytest

from agentserve.analysis import read_jsonl
from agentserve.experiment import run_experiment
from agentserve.policy import (ActiveRequest, Admission, PendingRequest, ProxyState,
                               RequestRef, build_policy)
from agentserve.sweep import expand, load_sweep

BUDGET = 16384


def pending(task: int, prompt: int, n_predict: int = 100, *, step: int = 0,
            at: float | None = None) -> PendingRequest:
    return PendingRequest(RequestRef(task, step), float(task) if at is None else at,
                          prompt, n_predict)


def active(task: int, prompt: int, n_predict: int = 100, *, slot: int | None = None,
           step: int = 0) -> ActiveRequest:
    return ActiveRequest(RequestRef(task, step), slot, prompt, n_predict)


def state(pend, act=(), *, admitted_tasks=None, budget=BUDGET, n_slots=8) -> ProxyState:
    if admitted_tasks is None:
        admitted_tasks = {a.ref.task_id: a.slot for a in act}
    return ProxyState(now_s=0.0, pending=tuple(pend), active=tuple(act),
                      admitted_tasks=admitted_tasks, memory_budget_tokens=budget,
                      n_slots=n_slots)


def refs(admissions: list[Admission]) -> list[RequestRef]:
    return [a.ref for a in admissions]


def test_footprint_fifo_admits_nothing_behind_a_head_that_does_not_fit():
    policy = build_policy("footprint_fifo", concurrency=8)
    # 10,000 in flight; the head needs 8,100 (over 16,384), the later one 1,100 (would fit)
    s = state([pending(2, 8000), pending(3, 1000)], [active(1, 9900, slot=0)])

    assert policy.decide(s) == []


FOOTPRINT_POLICIES = ("footprint_fifo", "footprint_bypass1")


@pytest.mark.parametrize("name", FOOTPRINT_POLICIES)
def test_no_decision_admits_past_the_memory_budget(name):
    # A run of decisions on random queues (one policy, so the bypass allowance carries over):
    # in-flight footprint + the admitted model requests' prompt + n_predict never exceeds 16,384.
    rng = random.Random(14)
    policy = build_policy(name, concurrency=8)
    admitted_any = 0
    for _ in range(500):
        act = [active(t, rng.randint(200, 10600), rng.choice([50, 400]), slot=t)
               for t in rng.sample(range(8), rng.randint(0, 7))]
        act = [a for i, a in enumerate(act)
               if sum(x.n_prompt_tokens + x.n_predict for x in act[:i + 1]) <= BUDGET]
        pend = [pending(100 + i, rng.randint(200, 10600), rng.choice([50, 400]))
                for i in range(rng.randint(1, 6))]
        s = state(pend, act)
        admitted = {a.ref for a in policy.decide(s)}
        admitted_any += len(admitted)
        footprint = sum(a.n_prompt_tokens + a.n_predict for a in act) + sum(
            p.n_prompt_tokens + p.n_predict for p in pend if p.ref in admitted)
        assert footprint <= BUDGET
    assert admitted_any > 100  # the decisions did admit model requests


def test_footprint_bypass1_lets_one_request_pass_a_blocked_head_until_it_is_admitted():
    policy = build_policy("footprint_bypass1", concurrency=8)
    running = active(1, 9900, slot=0)  # 10,000 in flight: 6,384 left
    head = pending(2, 8000)            # needs 8,100: blocked by the footprint test
    # 3 needs 7,100 (does not fit); 4 and 5 (1,100 and 600) both fit
    later = [pending(3, 7000), pending(4, 1000), pending(5, 500)]

    # exactly one passes the head: the first later one, in arrival order, that fits
    assert refs(policy.decide(state([head, *later], [running]))) == [RequestRef(4, 0)]

    # the head is still blocked: no second bypasser, while 4 runs ...
    assert policy.decide(state([head, later[0], later[2]], [running, active(4, 1000, slot=1)])) == []
    # ... nor after it has finished
    assert policy.decide(state([head, later[0], later[2]], [running],
                               admitted_tasks={1: 0, 4: 1})) == []

    # once the head is admitted, the next blocked head gets a fresh allowance: with 2,100 in
    # flight, 2 (8,100) is admitted, 3 (7,100 more) is blocked, and 5 (600) passes it
    other = active(8, 2000, slot=2)
    assert refs(policy.decide(state([head, later[0], later[2]], [other]))) == [
        RequestRef(2, 0), RequestRef(5, 0)]
    # and that allowance is spent in turn: nothing more passes 3
    assert policy.decide(state([later[0], pending(9, 200)],
                               [other, active(2, 8000, slot=1), active(5, 500, slot=3)])) == []


def random_unblocked_state(rng: random.Random) -> ProxyState:
    """Agent tasks under way (some in flight, some in their tool delay, holding a slot),
    and a queue whose whole footprint fits beside what is in flight: nothing is blocked
    by the footprint test, only (perhaps) by N or the slots."""
    n_slots = rng.choice([4, 8])
    tasks = rng.sample(range(20), rng.randint(0, 10))
    last = {t: rng.choice([None, *range(n_slots)]) for t in tasks}
    busy = rng.sample(range(n_slots), rng.randint(0, n_slots))
    act = [active(t, rng.randint(100, 1500), 50, slot=s)
           for t, s in zip((t for t in tasks if last[t] is not None), busy)]
    for a in act:
        last[a.ref.task_id] = a.slot
    running = {a.ref.task_id for a in act}
    waiting = [t for t in tasks if t not in running] + [100 + i for i in range(rng.randint(0, 4))]
    rng.shuffle(waiting)
    pend = [pending(t, rng.randint(100, 1500), 50, step=1 if t in last else 0, at=float(i))
            for i, t in enumerate(waiting)]
    return state(pend, act, admitted_tasks=last, n_slots=n_slots)


@pytest.mark.parametrize("name", FOOTPRINT_POLICIES)
@pytest.mark.parametrize("pin_slots", [True, False])
def test_with_nothing_blocked_by_the_footprint_the_policies_admit_as_request_level_fifo(
        name, pin_slots):
    rng = random.Random(1413)
    checked = 0
    for _ in range(500):
        s = random_unblocked_state(rng)
        assert sum(x.n_prompt_tokens + x.n_predict for x in (*s.active, *s.pending)) <= BUDGET
        concurrency = rng.randint(1, 10)
        expected = build_policy("request_level_fifo", concurrency=concurrency,
                                pin_slots=pin_slots).decide(s)
        got = build_policy(name, concurrency=concurrency, pin_slots=pin_slots).decide(s)
        assert got == expected
        checked += bool(expected)
    assert checked > 200


@pytest.mark.parametrize("name", FOOTPRINT_POLICIES)
def test_the_policies_respect_n_and_pin_slots_as_request_level_fifo(name):
    policy = build_policy(name, concurrency=3)
    # task 1 is in flight on slot 0; task 2 is in its tool delay, last on slot 2;
    # 2's next step and two new agent tasks queue, all small
    s = state([pending(2, 600, step=1), pending(5, 500), pending(6, 500)],
              [active(1, 500, slot=0)], admitted_tasks={1: 0, 2: 2}, n_slots=4)

    # N = 3 with one in flight: two are admitted. 2 goes back to its slot 2; 5 takes slot 1,
    # the free slot no other agent task under way was last on
    assert policy.decide(s) == [Admission(RequestRef(2, 1), 2), Admission(RequestRef(5, 0), 1)]


# --- simulator seam: a pilot sweep run on the simulated runtime, scored by the pilot's scorer ---

_spec = importlib.util.spec_from_file_location(
    "phase2_pilot_score", Path(__file__).parents[1] / "scripts" / "phase2_pilot_score.py")
score = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(score)

PILOT = Path(__file__).parents[1] / "configs" / "phase2-sim-pilot.toml"
SEED, RATE = 2, 0.05


def pilot_run(tmp_path: Path, policy: str) -> Path:
    """The pilot's sweep run for ``policy`` at seed 2, 0.05 tasks/s (16k, N = 8, resident)."""
    [sweep_run] = [r for r in expand(load_sweep(PILOT))
                   if r.config["policy"]["name"] == policy and r.config["run"]["seed"] == SEED
                   and r.config["workload"]["arrival_rate_per_s"] == RATE]
    assert sweep_run.name == f"{policy}-n8-b16384-r0.05-resident-s2"
    run_experiment(sweep_run.config, tmp_path / sweep_run.name,
                   unloaded_cache_dir=tmp_path / "unloaded-cache")
    return tmp_path / sweep_run.name


def overtaken_heads(requests: list[dict]) -> list[tuple[int, int]]:
    """For each model request admitted while an earlier-arrived one still waited, the
    earliest-arrived of those waiting: the head it passed."""
    heads = []
    for r in requests:
        if r["admitted_s"] is None:
            continue
        waiting = [q for q in requests if q["arrived_s"] < r["arrived_s"] and (
            q["admitted_s"] if q["admitted_s"] is not None else q["completed_s"]) > r["admitted_s"]]
        if waiting:
            head = min(waiting, key=lambda q: q["arrived_s"])
            heads.append((head["task_id"], head["step"]))
    return heads


def test_on_the_simulated_pilot_footprint_fifo_never_overflows_and_never_overtakes(tmp_path):
    run_dir = pilot_run(tmp_path, "footprint_fifo")

    scored = score.score_run(run_dir)
    assert scored["pool"] == 0
    assert scored["overtakes"] == 0
    assert all(t["failure"] != "pool_exhausted" for t in read_jsonl(run_dir / "tasks.jsonl"))


def test_on_the_simulated_pilot_footprint_bypass1_passes_each_blocked_head_at_most_once(tmp_path):
    run_dir = pilot_run(tmp_path, "footprint_bypass1")

    scored = score.score_run(run_dir)
    assert scored["pool"] == 0
    assert all(t["failure"] != "pool_exhausted" for t in read_jsonl(run_dir / "tasks.jsonl"))
    heads = overtaken_heads(read_jsonl(run_dir / "requests.jsonl"))
    assert scored["overtakes"] == len(heads) > 0  # it did bypass
    assert max(Counter(heads).values()) == 1      # at most one overtake per blocked head
