"""Unloaded completion time, and the task SLO and hard timeout derived from it.

Each agent task's unloaded completion time is measured by running it alone on
an otherwise idle runtime, through the same proxy and runtime interface as the
experiment itself, so it works for any runtime and clock. Agent tasks are run
one after another, never overlapping, under task-level admission with N=1, on
the reference runtime config (``agentserve.config.unloaded_reference``); the
measurement is therefore independent of the experiment's admission policy,
cache policy and memory budget, and every configuration is judged against the
same task SLOs.

- task SLO = ``SLO_MULTIPLE`` x unloaded completion time
- hard timeout = ``HARD_TIMEOUT_MULTIPLE`` x unloaded completion time

An agent task that fails even when run alone has no unloaded completion time,
task SLO or hard timeout (all ``None``) and its ``failure`` is recorded.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable

from agentserve.clock import Clock
from agentserve.policy import TaskLevelFifo
from agentserve.proxy import Proxy
from agentserve.recorder import TaskRecord
from agentserve.runtime import RequestTimeout, Runtime, ServerError
from agentserve.workload import AgentTaskSpec

SLO_MULTIPLE = 3.0
HARD_TIMEOUT_MULTIPLE = 10.0
TRANSIENT_FAILURES = frozenset({ServerError.kind, RequestTimeout.kind})
"""Failures of an agent task run alone that say nothing about the agent task (a
lost connection, an HTTP timeout): never cached. ``exceeds_context`` and
``pool_exhausted`` alone mean it does not fit, and are."""


@dataclass(frozen=True)
class UnloadedRecord:
    """One line of ``unloaded.jsonl``."""

    task_id: int
    task_class: str
    unloaded_completion_s: float | None
    slo_s: float | None
    hard_timeout_s: float | None
    failure: str | None

    @classmethod
    def from_measurement(cls, task_id: int, task_class: str, completion_s: float | None,
                         failure: str | None) -> UnloadedRecord:
        if failure is not None:
            completion_s = None
        return cls(task_id=task_id, task_class=task_class, unloaded_completion_s=completion_s,
                   slo_s=None if completion_s is None else SLO_MULTIPLE * completion_s,
                   hard_timeout_s=(None if completion_s is None
                                   else HARD_TIMEOUT_MULTIPLE * completion_s),
                   failure=failure)


OnRecord = Callable[["UnloadedRecord"], None]


def measure(tasks: list[AgentTaskSpec], *, clock: Clock, runtime: Runtime,
            memory_budget_tokens: int, n_slots: int,
            pin_slots: bool = True, on_record: OnRecord | None = None) -> list[UnloadedRecord]:
    """Run each agent task alone on ``runtime``, in task-ID order, on ``clock``,
    pinned to a slot or not as the cache policy has it (``pin_slots``).
    ``on_record`` gets each agent task's record as soon as it is measured, so a
    crash part-way through loses only the agent task being measured."""
    sink = _TaskSink()
    records: list[UnloadedRecord] = []

    async def main() -> None:
        for spec in sorted(tasks, key=lambda t: t.task_id):
            proxy = Proxy(policy=TaskLevelFifo(concurrency=1, pin_slots=pin_slots),
                          runtime=runtime, clock=clock,
                          recorder=sink, memory_budget_tokens=memory_budget_tokens,
                          n_slots=n_slots)
            await proxy.run([replace(spec, arrival_s=clock.now())])
            t = sink.tasks[-1]
            records.append(UnloadedRecord.from_measurement(
                t.task_id, t.task_class, t.completed_s - t.arrived_s, t.failure))
            if on_record is not None:
                on_record(records[-1])

    clock.run(main())
    return records


def cached(key: dict[str, Any], cache_dir: Path | None, tasks: list[AgentTaskSpec],
           measure_fn: Callable[[list[AgentTaskSpec], OnRecord], list[UnloadedRecord]]
           ) -> list[UnloadedRecord]:
    """Each agent task's unloaded measurement, cached per agent task in
    ``cache_dir`` under ``key``: the runtime config that determines how fast an
    agent task runs alone (not the admission policy, the arrival process or the
    slot count). An agent task is identified by its content (``task_digest``),
    so a run at a higher arrival rate, or with another N, reuses the
    measurements of the agent tasks it shares with earlier runs, and
    ``measure_fn`` measures only the rest. Only successes and structural
    failures (the agent task does not fit, even alone) are cached; a transient
    failure (``TRANSIENT_FAILURES``) is returned but measured again next time.
    ``measure_fn(tasks, on_record)`` passes ``on_record`` each record as it is
    measured, and each one is written to the cache then (atomically, so a crash
    leaves the previous file whole): a crashed run keeps what it measured.
    Returns one record per agent task, in task-ID order."""
    tasks = sorted(tasks, key=lambda t: t.task_id)
    if cache_dir is None:
        return measure_fn(tasks, lambda _: None)
    digest = hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()[:16]
    path = cache_dir / f"unloaded-{digest}.json"
    known: dict[str, dict] = {}
    if path.exists():
        entry = json.loads(path.read_text())
        if entry["key"] == key:
            known = {r["digest"]: r for r in entry["records"]}
    digests = {t.task_id: task_digest(t) for t in tasks}
    missing = [t for t in tasks if digests[t.task_id] not in known]
    if missing:
        measured: dict[str, dict] = {}

        def keep(r: UnloadedRecord) -> None:
            entry = {"digest": digests[r.task_id], "task_class": r.task_class,
                     "unloaded_completion_s": r.unloaded_completion_s, "failure": r.failure}
            measured[entry["digest"]] = entry
            if entry["failure"] not in TRANSIENT_FAILURES and known.get(entry["digest"]) != entry:
                known[entry["digest"]] = entry
                _write_atomically(path, {"key": key, "records": list(known.values())})

        for r in measure_fn(missing, keep):
            keep(r)  # writes nothing for a record measure_fn already passed to keep
        known = {**known, **measured}
    # Only the measurement is cached; task SLOs and hard timeouts are re-derived.
    return [UnloadedRecord.from_measurement(t.task_id, t.task_class,
                                            known[digests[t.task_id]]["unloaded_completion_s"],
                                            known[digests[t.task_id]]["failure"])
            for t in tasks]


def _write_atomically(path: Path, content: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(content, indent=1, sort_keys=True) + "\n")
    os.replace(tmp, path)


def task_digest(spec: AgentTaskSpec) -> str:
    """An agent task's content, not its ID or arrival time: what its model
    requests send and how long its tool delays are."""
    content = [spec.task_class, list(spec.initial_prompt),
               [[s.n_predict, list(s.tool_result_tokens), s.tool_delay_s] for s in spec.steps]]
    return hashlib.sha256(json.dumps(content).encode()).hexdigest()


class _TaskSink:
    """Recorder stand-in for measurement runs: keeps only the agent-task records."""

    def __init__(self) -> None:
        self.tasks: list[TaskRecord] = []

    def request(self, record) -> None:
        pass

    def prompt(self, task_id, step, prompt_tokens) -> None:
        pass

    def task(self, record: TaskRecord) -> None:
        self.tasks.append(record)

    def decision(self, **_) -> None:
        pass

    def kv(self, **_) -> None:
        pass
