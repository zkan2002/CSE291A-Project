---
status: accepted
---

# Footprint admission counts in-flight requests only, and a blocked head can be bypassed once

Phase 2's footprint-based admission holds a model request when its in-flight footprint
(prompt + `n_predict`), added to that of every model request in flight, would exceed the memory
budget. That raises three questions. They were settled before the simulator pilot
(`docs/research/phase2-pilot-plan.md`, decisions D1–D3):

- **What counts against the budget: in-flight model requests only.** Each admitted model request
  reserves its prompt + `n_predict` until it completes. Retained context of agent tasks in their
  tool delay is not counted.
  - The runtime purges idle slots before it aborts, so that context is reclaimable.
  - Counting it could leave the head of the queue waiting on context that frees only when a
    continuation queued behind the head runs.
  - vLLM V1, SGLang and llama-server all treat cached-but-idle KV as free in the same way
    (`docs/research/phase2-techniques.md` §4).
  - The cost is recomputed prefixes. The pilot measures it as `cached_token_fraction`.
- **Bypass, in the bypass variant: one in total per blocked head.** While the head is blocked by
  the footprint test, one later model request may be admitted past it. The allowance stays spent
  when that request finishes, until the head is admitted.
  - A one-in-flight bound would let a stream of small model requests keep passing the same head.
  - This is the "limited number of jobs to leapfrog" of Mu'alem & Feitelson (2001), with the
    limit set to 1.
- **Which request bypasses: the first later one, in arrival order, that fits.** This tests the
  value of bypass while keeping arrival order among eligible requests. Smallest-first would add
  a second scheduling policy (shortest-job ordering) to the same comparison.

**Consequence for the policy interface.** `policy.py` describes a policy as "a pure decision over
a snapshot of proxy state". The bypass allowance is not derivable from a `ProxyState` snapshot,
so `footprint_bypass1` keeps state across decisions: the head it last let a request pass, keyed by
its `RequestRef`.

- **Scope.** This departs from the contract for this policy only. Strict footprint admission
  (`footprint_fifo`) stays pure.
- **Check.** The pilot's scorer independently counts overtakes from `requests.jsonl` (model
  requests admitted while an earlier-arrived one waited). The count must be 0 for both FIFO
  policies, and at most one per blocked head for bypass.

Whether bypass is kept at all is decided by the pilot's pre-registered selection rule, not here.
