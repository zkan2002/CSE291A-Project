"""Admission-policy interface, the Phase 1 baselines and Phase 2's footprint admission.

A policy is a pure decision over a snapshot of proxy state: given the pending
model requests (in proxy arrival order), the active ones, the agent tasks that
currently hold admission, the memory budget and the slot count, it returns
which pending model requests to admit now and on which slot.

One scoped exception (ADR-0005): ``footprint_bypass1`` keeps state across
decisions, the head of the queue whose bypass allowance is spent, keyed by its
``RequestRef``, because that allowance is not derivable from a snapshot. Every
other policy, ``footprint_fifo`` and ``footprint_ttl_fifo`` included, stays a pure
decision.

A policy may also define ``next_decision_s(state) -> float | None``: a time at which
it wants to decide again although no model request arrives or finishes. The proxy
then wakes up and calls ``decide`` at that time (``footprint_ttl_fifo``, whose
counted retained context expires).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Protocol


@dataclass(frozen=True)
class RequestRef:
    task_id: int
    step: int


@dataclass(frozen=True)
class PendingRequest:
    ref: RequestRef
    arrived_s: float
    n_prompt_tokens: int
    n_predict: int


@dataclass(frozen=True)
class ActiveRequest:
    ref: RequestRef
    slot: int | None
    n_prompt_tokens: int
    n_predict: int


@dataclass(frozen=True)
class RetainedContext:
    """The context an agent task under way left on a slot: its last model request was
    pinned there and succeeded at ``since_s``. It is the proxy's belief: the runtime may
    already have purged it (``try_clear_idle_slots``)."""
    task_id: int
    slot: int
    n_tokens: int
    """Prompt + output tokens of that model request."""
    since_s: float


@dataclass(frozen=True)
class ProxyState:
    now_s: float
    pending: tuple[PendingRequest, ...]
    active: tuple[ActiveRequest, ...]
    admitted_tasks: Mapping[int, int | None]
    """Agent tasks holding admission (first model request admitted, not yet
    finished), mapped to the slot their latest model request was admitted on."""
    memory_budget_tokens: int
    n_slots: int
    retained: tuple[RetainedContext, ...] = ()
    """Retained context of agent tasks under way, by the proxy's tracking."""


@dataclass(frozen=True)
class Admission:
    ref: RequestRef
    slot: int | None
    """Slot to pin the model request to (``id_slot``), or None to let the runtime choose."""


class AdmissionPolicy(Protocol):
    def decide(self, state: ProxyState) -> list[Admission]: ...


class TaskLevelFifo:
    """Task-level admission: an agent task holds one of ``concurrency`` slots
    from its first admission until it finishes, tool delays included. Waiting
    agent tasks are admitted in arrival order. With ``pin_slots`` every model
    request of an agent task is pinned (``id_slot``) to the slot it was admitted
    on, while there are slots to go round."""

    def __init__(self, concurrency: int, *, pin_slots: bool = True) -> None:
        self.concurrency = concurrency
        self.pin_slots = pin_slots

    def decide(self, state: ProxyState) -> list[Admission]:
        held = dict(state.admitted_tasks)
        admissions = []
        for req in state.pending:
            task = req.ref.task_id
            if task not in held:
                if len(held) >= self.concurrency:
                    continue
                held[task] = (_unpinned_slot(held.values(), state.n_slots)
                              if self.pin_slots else None)
            admissions.append(Admission(req.ref, held[task]))
        return admissions


class RequestLevelFifo:
    """Request-level admission: each model request is admitted on its own, in
    arrival order, with at most ``concurrency`` in flight. After its tool delay
    an agent task's next step joins the back of the queue.

    With ``pin_slots`` each model request is pinned (``id_slot``) where possible:
    to the slot of its agent task's previous step if that slot is free, else to
    a free slot no other agent task under way was last on (so as not to
    overwrite retained context), else to any free slot. With no slot free
    (``concurrency`` above the slot count) the runtime chooses."""

    def __init__(self, concurrency: int, *, pin_slots: bool = True) -> None:
        self.concurrency = concurrency
        self.pin_slots = pin_slots

    def decide(self, state: ProxyState) -> list[Admission]:
        return self._pin(state, self._select(state))

    def _select(self, state: ProxyState) -> list[PendingRequest]:
        """The pending model requests to admit now, in arrival order."""
        return list(state.pending[:self._free(state)])

    def _free(self, state: ProxyState) -> int:
        return max(0, self.concurrency - len(state.active))

    def _pin(self, state: ProxyState, admit: list[PendingRequest]) -> list[Admission]:
        if not self.pin_slots:
            return [Admission(req.ref, None) for req in admit]
        busy = {a.slot for a in state.active}
        last = dict(state.admitted_tasks)
        admissions = []
        for req in admit:
            task = req.ref.task_id
            slot = last.get(task)
            if slot is None or slot in busy:
                others = {s for t, s in last.items() if t != task}
                idle = [s for s in range(state.n_slots) if s not in busy]
                slot = next((s for s in idle if s not in others), idle[0] if idle else None)
            if slot is not None:
                busy.add(slot)
                last[task] = slot
            admissions.append(Admission(req.ref, slot))
        return admissions


class FootprintFifo(RequestLevelFifo):
    """Strict footprint admission: request-level FIFO admission (at most
    ``concurrency`` in flight, the same slot pinning), where a pending model
    request is also held unless the in-flight footprint plus its own fits the
    memory budget. The in-flight footprint is prompt + ``n_predict`` summed over
    the model requests in flight and those admitted earlier in the same decision;
    retained context is not counted (ADR-0005). The scan stops at the first
    model request that fails the test, so nothing passes a blocked head."""

    def _select(self, state: ProxyState) -> list[PendingRequest]:
        free = self._free(state)
        used = self._base_footprint(state)
        admit = []
        for i, req in enumerate(state.pending):
            if len(admit) >= free:
                break
            if used + _footprint(req) > state.memory_budget_tokens:
                bypasser = self._bypasser(state, i, used)
                if bypasser is not None:
                    admit.append(bypasser)
                break
            admit.append(req)
            used += _footprint(req)
        return admit

    def _base_footprint(self, state: ProxyState) -> int:
        """The footprint the test starts from: here the in-flight footprint alone (D1)."""
        return _in_flight_footprint(state)

    def _bypasser(self, state: ProxyState, head: int, used: int) -> PendingRequest | None:
        """A later pending model request to admit past ``state.pending[head]``, which the
        footprint test blocks with ``used`` tokens in flight; strict FIFO admits none."""
        return None


class FootprintBypass(FootprintFifo):
    """Footprint admission with bounded bypass: as ``FootprintFifo``, but while the
    head is blocked by the footprint test, the first later pending model request
    (arrival order) that fits is admitted past it, at most once in total per
    blocked head (ADR-0005). The allowance stays spent after that model request
    finishes and resets only when the head is admitted. It is the one policy that
    keeps state across decisions: the head it last let a model request pass."""

    def __init__(self, concurrency: int, *, pin_slots: bool = True) -> None:
        super().__init__(concurrency, pin_slots=pin_slots)
        self._passed: RequestRef | None = None
        """The head whose bypass allowance is spent."""

    def _bypasser(self, state: ProxyState, head: int, used: int) -> PendingRequest | None:
        head_ref = state.pending[head].ref
        if self._passed == head_ref:
            return None
        bypasser = next((r for r in state.pending[head + 1:]
                         if used + _footprint(r) <= state.memory_budget_tokens), None)
        if bypasser is not None:
            self._passed = head_ref
        return bypasser


class FootprintTtlFifo(FootprintFifo):
    """Strict footprint admission that counts retained context for a while (option (b) of
    docs/research/phase2-techniques.md §4, after Continuum's TTL pins): as ``FootprintFifo``,
    but the footprint the test starts from also counts each agent task's retained context for
    ``retained_ttl_s`` after the model request that left it finished. Its count is released
    at once when that agent task's next model request is pending, since that request's prompt
    already contains it: counting both would count it twice and block the request behind its
    own context. The TTL bounds every wait on retained context, so it cannot deadlock strict
    FIFO the way counting all retained context can. ``next_decision_s`` asks the proxy to
    decide again when the first counted retained context expires while the head is blocked."""

    def __init__(self, concurrency: int, *, retained_ttl_s: float, pin_slots: bool = True) -> None:
        super().__init__(concurrency, pin_slots=pin_slots)
        if not retained_ttl_s > 0:
            raise ValueError(f"retained_ttl_s must be > 0, not {retained_ttl_s!r}")
        self.retained_ttl_s = retained_ttl_s

    def _counted(self, state: ProxyState) -> list[RetainedContext]:
        waiting = {p.ref.task_id for p in state.pending}
        return [r for r in state.retained
                if r.task_id not in waiting and state.now_s < self._expiry(r)]

    def _expiry(self, r: RetainedContext) -> float:
        """When ``r`` stops counting; ``decide`` and ``next_decision_s`` both compare against
        this one expression, so a decision at the requested time sees it expired."""
        return r.since_s + self.retained_ttl_s

    def _base_footprint(self, state: ProxyState) -> int:
        return _in_flight_footprint(state) + sum(r.n_tokens for r in self._counted(state))

    def next_decision_s(self, state: ProxyState) -> float | None:
        counted = self._counted(state)
        if not counted:
            return None
        used, free = self._base_footprint(state), self._free(state)
        for i, req in enumerate(state.pending):
            if i >= free:
                return None  # held by N, not by the footprint: a completion decides again
            if used + _footprint(req) > state.memory_budget_tokens:
                return min(self._expiry(r) for r in counted)
            used += _footprint(req)
        return None


def _footprint(req: PendingRequest | ActiveRequest) -> int:
    return req.n_prompt_tokens + req.n_predict


def _in_flight_footprint(state: ProxyState) -> int:
    return sum(_footprint(a) for a in state.active)


def _unpinned_slot(pinned, n_slots: int) -> int | None:
    taken = set(pinned)
    return next((s for s in range(n_slots) if s not in taken), None)


def build_policy(name: str, *, concurrency: int, pin_slots: bool = True,
                 retained_ttl_s: float | None = None) -> AdmissionPolicy:
    """``retained_ttl_s`` is required by ``footprint_ttl_fifo`` and refused by the others."""
    if name == "footprint_ttl_fifo":
        if retained_ttl_s is None:
            raise ValueError("footprint_ttl_fifo needs retained_ttl_s")
        return FootprintTtlFifo(concurrency, retained_ttl_s=retained_ttl_s, pin_slots=pin_slots)
    if retained_ttl_s is not None:
        raise ValueError(f"{name!r} does not take retained_ttl_s")
    if name == "task_level_fifo":
        return TaskLevelFifo(concurrency, pin_slots=pin_slots)
    if name == "request_level_fifo":
        return RequestLevelFifo(concurrency, pin_slots=pin_slots)
    if name == "footprint_fifo":
        return FootprintFifo(concurrency, pin_slots=pin_slots)
    if name == "footprint_bypass1":
        return FootprintBypass(concurrency, pin_slots=pin_slots)
    raise ValueError(f"unknown admission policy: {name!r}")
