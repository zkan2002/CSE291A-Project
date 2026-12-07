"""TTL-counted retained context (option (b) of docs/research/phase2-techniques.md §4):
``footprint_ttl_fifo``.

Policy-seam tests build the policy through ``build_policy`` and check the admissions its
``decide`` returns, and the re-decision time ``next_decision_s`` asks for, for a given
``ProxyState``. The proxy-seam test runs two agent tasks through ``Proxy`` on the simulated
runtime and checks when the blocked one is admitted. The simulator-seam test runs one sweep run of
the TTL pilot (configs/phase2-ttl-pilot.toml) and checks it with the pilot's scorer.
"""

import importlib.util
import random
from pathlib import Path

import pytest

from agentserve.analysis import read_jsonl
from agentserve.clock import VirtualClock
from agentserve.experiment import admission_policy, run_experiment
from agentserve.policy import (ActiveRequest, PendingRequest, ProxyState, RequestRef,
                               RetainedContext, build_policy)
from agentserve.proxy import Proxy
from agentserve.recorder import Recorder
from agentserve.simulated import SimulatedRuntime
from agentserve.sweep import expand, load_sweep
from agentserve.workload import AgentStepSpec, AgentTaskSpec

BUDGET = 16384
TTL = 2.0


def pending(task: int, prompt: int, n_predict: int = 100, *, step: int = 0) -> PendingRequest:
    return PendingRequest(RequestRef(task, step), float(task), prompt, n_predict)


def active(task: int, prompt: int, n_predict: int = 100, *, slot: int) -> ActiveRequest:
    return ActiveRequest(RequestRef(task, 0), slot, prompt, n_predict)


def kept(task: int, tokens: int, *, slot: int, since: float) -> RetainedContext:
    return RetainedContext(task_id=task, slot=slot, n_tokens=tokens, since_s=since)


def state(pend, act=(), ret=(), *, now: float = 1.0) -> ProxyState:
    admitted = {a.ref.task_id: a.slot for a in act} | {r.task_id: r.slot for r in ret}
    return ProxyState(now_s=now, pending=tuple(pend), active=tuple(act), admitted_tasks=admitted,
                      memory_budget_tokens=BUDGET, n_slots=8, retained=tuple(ret))


def ttl_policy(ttl: float = TTL):
    return build_policy("footprint_ttl_fifo", concurrency=8, retained_ttl_s=ttl)


def refs(admissions) -> list[RequestRef]:
    return [a.ref for a in admissions]


# --- policy seam ----------------------------------------------------------------------------

def test_retained_context_within_its_ttl_counts_against_the_budget():
    # task 1 idle in tool delay with 9,000 retained tokens since t=0; the head needs 8,100
    s = state([pending(2, 8000)], ret=[kept(1, 9000, slot=0, since=0.0)], now=1.0)

    assert ttl_policy().decide(s) == []
    assert refs(build_policy("footprint_fifo", concurrency=8).decide(s)) == [RequestRef(2, 0)]


def test_retained_context_stops_counting_once_its_ttl_has_passed():
    s = state([pending(2, 8000)], ret=[kept(1, 9000, slot=0, since=0.0)], now=TTL)

    assert refs(ttl_policy().decide(s)) == [RequestRef(2, 0)]


def test_a_tasks_retained_context_is_released_once_its_next_model_request_is_pending():
    # task 1's next step (its retained 9,000 tokens + tool result) is pending: counting the
    # retained context as well would count it twice, and would block it behind itself
    s = state([pending(1, 9200, step=1)], [active(3, 6000, slot=1)],
              [kept(1, 9000, slot=0, since=0.5)], now=1.0)

    assert refs(ttl_policy().decide(s)) == [RequestRef(1, 1)]


def test_strict_order_holds_behind_a_head_blocked_by_retained_context():
    # the later model request would fit, but nothing passes the blocked head
    s = state([pending(2, 8000), pending(3, 500)], ret=[kept(1, 9000, slot=0, since=0.0)])

    assert ttl_policy().decide(s) == []


def test_a_head_blocked_by_counted_retained_context_asks_for_a_decision_at_the_first_expiry():
    policy = ttl_policy()
    blocked = state([pending(3, 8000)], ret=[kept(1, 5000, slot=0, since=0.5),
                                             kept(2, 4000, slot=1, since=0.2)], now=1.0)
    clear = state([pending(3, 1000)], ret=[kept(1, 5000, slot=0, since=0.5)], now=1.0)
    by_flight = state([pending(3, 9000)], [active(4, 9000, slot=2)], now=1.0)

    assert policy.decide(blocked) == []
    assert policy.next_decision_s(blocked) == pytest.approx(0.2 + TTL)
    assert policy.next_decision_s(clear) is None      # nothing blocked
    assert policy.next_decision_s(by_flight) is None  # only a completion can unblock it


def test_no_decision_admits_past_the_budget_with_counted_retained_context():
    rng = random.Random(19)
    policy = ttl_policy()
    admitted_any = 0
    for _ in range(500):
        now = rng.uniform(0, 5)
        act = [active(t, rng.randint(200, 6000), rng.choice([50, 400]), slot=t)
               for t in rng.sample(range(4), rng.randint(0, 3))]
        act = [a for i, a in enumerate(act) if sum(x.n_prompt_tokens + x.n_predict
                                                   for x in act[:i + 1]) <= BUDGET]
        ret = [kept(10 + i, rng.randint(500, 9000), slot=4 + i, since=rng.uniform(now - 4, now))
               for i in range(rng.randint(0, 3))]
        pend = [pending(100 + i, rng.randint(200, 9000), rng.choice([50, 400]))
                for i in range(rng.randint(1, 5))]
        s = state(pend, act, ret, now=now)
        admitted = {a.ref for a in policy.decide(s)}
        admitted_any += len(admitted)
        if not admitted:
            continue  # in flight + counted retained may already be over (retained is not admitted)
        counted = sum(r.n_tokens for r in ret if now - r.since_s < TTL)
        assert (sum(a.n_prompt_tokens + a.n_predict for a in act) + counted
                + sum(p.n_prompt_tokens + p.n_predict for p in pend if p.ref in admitted)) <= BUDGET
    assert admitted_any > 0


def test_without_retained_context_it_admits_as_footprint_fifo():
    rng = random.Random(20)
    ttl, strict = ttl_policy(), build_policy("footprint_fifo", concurrency=8)
    for _ in range(300):
        act = [active(t, rng.randint(200, 5000), 400, slot=t)
               for t in rng.sample(range(8), rng.randint(0, 3))]
        pend = [pending(100 + i, rng.randint(200, 9000)) for i in range(rng.randint(1, 6))]
        s = state(pend, act)
        assert ttl.decide(s) == strict.decide(s)


def test_the_ttl_is_required_by_footprint_ttl_fifo_and_refused_by_the_others():
    with pytest.raises(ValueError):
        build_policy("footprint_ttl_fifo", concurrency=8)
    with pytest.raises(ValueError):
        build_policy("footprint_fifo", concurrency=8, retained_ttl_s=1.0)


@pytest.mark.parametrize("median, sigma, expected", [(1.0, 0.5, 1.898), (10.0, 0.5, 18.980)])
def test_the_default_ttl_is_the_p90_tool_delay(median, sigma, expected):
    config = {"policy": {"name": "footprint_ttl_fifo", "concurrency": 8},
              "workload": {"mix": "default", "arrival_rate_per_s": 0.05,
                           "tool_delay_median_s": median, "tool_delay_sigma": sigma},
              "runtime": {"kind": "simulated"}}

    assert admission_policy(config).retained_ttl_s == pytest.approx(expected, abs=1e-3)
    config["policy"]["retained_ttl_s"] = 5.0
    assert admission_policy(config).retained_ttl_s == 5.0


# --- proxy seam -----------------------------------------------------------------------------

def test_the_proxy_admits_a_head_blocked_by_retained_context_when_the_ttl_expires(tmp_path):
    # task 1 (9,000-token prompt) finishes step 0 at about 0.95 s, then waits 10 s on its tool;
    # task 2 arrives at 1 s and needs 8,100 tokens: it fits only once task 1's 9,050 retained
    # tokens stop counting, at task 1's completion + TTL. Nothing else happens until 10.95 s.
    clock = VirtualClock()
    runtime = SimulatedRuntime(clock, n_slots=8, pool_tokens=BUDGET,
                               prompt_token_s=0.0001, output_token_s=0.001)
    recorder = Recorder(tmp_path / "run", {"run": {"warmup_s": 0, "duration_s": 100}})
    tasks = [
        AgentTaskSpec(1, "t", 0.0, tuple(range(9000)),
                      (AgentStepSpec(50, tuple(range(50_000, 50_200)), 10.0),
                       AgentStepSpec(50, (), 0.0))),
        AgentTaskSpec(2, "t", 1.0, tuple(range(100_000, 108_000)), (AgentStepSpec(100, (), 0.0),)),
    ]
    proxy = Proxy(policy=ttl_policy(3.0), runtime=runtime, clock=clock, recorder=recorder,
                  memory_budget_tokens=BUDGET, n_slots=8)
    try:
        clock.run(proxy.run(tasks))
    finally:
        recorder.close()

    reqs = {(r["task_id"], r["step"]): r for r in read_jsonl(tmp_path / "run" / "requests.jsonl")}
    assert all(r["error"] is None for r in reqs.values())
    assert reqs[(2, 0)]["admitted_s"] == pytest.approx(reqs[(1, 0)]["completed_s"] + 3.0)


# --- simulator seam -------------------------------------------------------------------------

_spec = importlib.util.spec_from_file_location(
    "phase2_pilot_score", Path(__file__).parents[1] / "scripts" / "phase2_pilot_score.py")
score = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(score)

PILOT = Path(__file__).parents[1] / "configs" / "phase2-ttl-pilot.toml"


def test_on_the_simulated_ttl_pilot_footprint_ttl_fifo_never_overflows_and_never_overtakes(tmp_path):
    [sweep_run] = [r for r in expand(load_sweep(PILOT))
                   if r.config["policy"]["name"] == "footprint_ttl_fifo"
                   and r.config["run"]["seed"] == 36
                   and r.config["workload"]["arrival_rate_per_s"] == 0.05]
    run_experiment(sweep_run.config, tmp_path / sweep_run.name,
                   unloaded_cache_dir=tmp_path / "unloaded-cache")

    scored = score.score_run(tmp_path / sweep_run.name)
    assert scored["pool"] == 0
    assert scored["overtakes"] == 0
