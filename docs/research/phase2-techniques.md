# Phase 2 techniques: primary-source comparison

Kickoff research, 2026-11-26. Companion to [`phase2-pilot-plan.md`](phase2-pilot-plan.md), which
defines the arms used below: **A** (request-level FIFO, N = 8), **B** (`footprint_fifo`, strict
footprint gate) and **C** (`footprint_bypass1`, one bypass per blocked head). Terms follow
[`GLOSSARY.md`](../../GLOSSARY.md). Where an HPC source says "job", that is its own term. It is not
an agent task.

**Conventions.**
- Every claim about a source cites a paper section or a code symbol at a pinned version.
- `[adaptation]` marks what *we* would do. It is never a claim about the source.
- `(unverified)` marks a claim we could not check against the primary source.
- **Setup P** is the setting every prediction refers to: simulator with calibrated timing, 16k
  budget, resident cache policy, 1 s median tool delay (log-normal, σ 0.5), request-level
  admission, N = 8 on 8 slots, development seeds 1–5, rates 0.025 and 0.05 agent tasks/s.
- **Metrics** come from the pilot scorer:
  - SLO-goodput (agent tasks within their task SLO per minute);
  - `pool_exhausted` failures and timeouts;
  - long-task completion and long-task mean wait (`*-long_out-many_steps` classes);
  - `cached_token_fraction`, overtakes, and `n_pending` per decision.

## 0. What our proxy can see and control (the baseline for every comparison)

From [`src/agentserve/policy.py`](../../src/agentserve/policy.py), [`src/agentserve/proxy.py`](../../src/agentserve/proxy.py)
and [`docs/pilot/pilot-findings.md`](../pilot/pilot-findings.md), at llama.cpp b11606:

| Aspect | Our proxy in front of llama-server |
| --- | --- |
| Policy input (`ProxyState`) | Pending model requests in arrival order: `task_id`, `step`, `arrived_s`, `n_prompt_tokens`, `n_predict`. Active ones: `slot`, `n_prompt_tokens`, `n_predict` (**no admission time**). `admitted_tasks` → last slot. `memory_budget_tokens`. `n_slots`. |
| Not in `ProxyState`, but the proxy has it | Retained context per pinned agent task (`Proxy._retained`: slot, prompt + output tokens), and `n_cached_tokens` and slot per completed model request. The remaining agent steps of each task (`AgentTaskSpec.steps`) are also known to the proxy but never shown to the policy. |
| Output length | Exact: `n_predict`, with EOS ignored. Peak footprint is therefore known **before** admission. This is a simplification: Orca, vLLM, TGI and SGLang all face unknown output lengths. |
| Decision | Admit now, and optionally pin with `id_slot`. A model request pinned to a busy slot waits for that slot (pilot, clause 1). |
| Cannot | Preempt, evict, swap, or read KV occupancy: `/slots` and `/metrics` have no KV gauge (pilot, clause 9). |
| Runtime under pressure | `try_clear_idle_slots()` purges **one** idle slot per retry, the first in index order (not LRU), and discards its KV. Then `n_batch` is halved. At `n_batch == 1` it sends "Context size has been exceeded." to **every** processing slot, which is the overflow abort. Source: [`server-context.cpp` L1813–1838, L4192–4235 @1b70350c](https://github.com/ggml-org/llama.cpp/blob/1b70350c92563449576bcbbf552994b1d1ed847d/tools/server/server-context.cpp#L4192-L4235). The source itself carries `TODO: try to terminate only the largest active slot/sequence and continue with the rest`. |
| Cache levers | `id_slot` pinning (resident). `--cache-idle-slots`: idle slots are saved to host RAM and cleared when a new task starts, and pinned requests then get 0 cached tokens (pilot, clause 5). `--cache-ram N` (MiB, default 8192). `cache_prompt` (default true). `--cache-reuse N` (KV-shift reuse of non-prefix chunks; irrelevant here, since our prompts extend exactly). `POST /slots/{id}?action=save\|restore\|erase` exists, but **every slot action requires `--slot-save-path`** ([L5300](https://github.com/ggml-org/llama.cpp/blob/1b70350c92563449576bcbbf552994b1d1ed847d/tools/server/server-context.cpp#L5300)), and a save or erase on a busy slot is deferred (L2901–2925, L3025–3045). The pilot did not exercise these actions. |

Two interface gaps matter below. An EASY-style shadow time needs each active model request's
admission time. Counting retained context needs `_retained` in `ProxyState`. Both are small
additions, but they change the policy contract.

---

## 1. Token-budget (memory-footprint) admission

| System | Source | What it knows or controls | Admission test | When the test fails |
| --- | --- | --- | --- | --- |
| **Orca** | Yu et al., OSDI'22, §4.2, Algorithm 1 | Its own K/V manager with `n_slots` token slots ("a slot is … memory required for storing an Attention key and value for a single token"; not our slot). Per-request `max_tokens` ("the maximum number of tokens that a request can have after processing"). | On first scheduling, `new_n_rsrv ← n_rsrv + req.max_tokens`. Reserving the maximum guarantees the manager "can allocate buffers … until the request finishes". | `if new_n_rsrv > n_slots then break` (line 25). Strict arrival order ("iteration-level FCFS"), no bypass, no preemption needed. |
| **vLLM / PagedAttention** (paper) | Kwon et al., SOSP'23, §4.5 | Per-block KV allocation, block tables, a CPU swap pool. | Allocates blocks on demand instead of "reserving the memory for the maximum possible generated sequence length". | Preemption: "the latest requests are preempted first", "all-or-nothing eviction", by **swap** or **recompute**. With swap, "vLLM stops accepting new requests until all preempted sequences are completed". |
| **vLLM V0 scheduler** | [`block_manager_v1.py` `can_allocate` L284–315 @v0.6.3](https://github.com/vllm-project/vllm/blob/v0.6.3/vllm/core/block_manager_v1.py#L284-L315); [`scheduler.py` L911–916, L563–585, L1455–1481](https://github.com/vllm-project/vllm/blob/v0.6.3/vllm/core/scheduler.py#L911-L916) | Exact free-block count. A `watermark` (default 0.01 of blocks). | Prompt blocks only: `OK` if `free − required ≥ watermark_blocks`, `LATER` if not, `NEVER` if it could never fit. | `LATER` → `break` (strict FCFS head-of-line). While running, `_can_append_slots` failure → preempt `running_queue.pop()` (lowest priority), recompute by default, swap for multi-sequence groups. |
| **vLLM V1 scheduler** | [`v1/core/sched/scheduler.py` L1497–1523, L940–993 @v0.34.0](https://github.com/vllm-project/vllm/blob/v0.34.0/vllm/v1/core/sched/scheduler.py#L1497-L1523); [`config/scheduler.py` L171, L202, L208](https://github.com/vllm-project/vllm/blob/v0.34.0/vllm/config/scheduler.py#L202-L213) | Exact blocks. `max_num_batched_tokens` (per-step **compute**). `scheduler_reserve_full_isl` (default True) checks "the full input sequence length fits … rather than only the first chunk". `watermark` defaults to 0.0. | `kv_cache_manager.allocate_slots(...)` for the prompt (input sequence), not the output. | `new_blocks is None` → `break`. A running model request that cannot grow preempts `self.running[-1]` (FCFS), or `max(priority, arrival_time)` under `policy="priority"`. `_preempt_request` frees blocks and sets `num_computed_tokens = 0` (recompute). |
| **HF TGI router** | [`backends/v3/src/queue.rs` `State::next_batch` L237–390 @b4adbf2f](https://github.com/huggingface/text-generation-inference/blob/b4adbf2f6e2e721280bd0ea5f91d70f7d033f5ed/backends/v3/src/queue.rs#L311-L328); [`backend.rs` L173–205](https://github.com/huggingface/text-generation-inference/blob/b4adbf2f6e2e721280bd0ea5f91d70f7d033f5ed/backends/v3/src/backend.rs#L173-L205); [`launcher/src/main.rs` L684–755](https://github.com/huggingface/text-generation-inference/blob/b4adbf2f6e2e721280bd0ea5f91d70f7d033f5ed/launcher/src/main.rs#L684-L755) | `BlockAllocator` sized by `max_batch_total_tokens` ("the total amount of potential tokens within a batch"). `max_total_tokens` is the per-request cap, documented as "the 'memory budget' of running clients requests". | `block_allocator.allocate(input_length + max_new_tokens + speculate − 1, …)`: the **full peak**, Orca-style. With padding (no allocator): `prefill_tokens + decode_tokens > token_budget`, where `token_budget = max_batch_total_tokens − batch.max_tokens`. | "Over budget: not enough free blocks" → `push_front`, `break 'entry_loop`: strict FIFO. `waiting_served_ratio` (default 0.3) and `max_waiting_tokens` (20) only decide **when** to pause decoding to prefill waiting entries. They are latency knobs, not memory knobs, and are "ignored" with prefill chunking. We found no preemption path in these files. |
| **SGLang** | [`schedule_policy.py` L785–795, L1395–1412 @v0.5.23](https://github.com/sgl-project/sglang/blob/v0.5.23/python/sglang/srt/managers/schedule_policy.py#L785-L795); [`scheduler.py` L4204–4300, L4469–4540](https://github.com/sgl-project/sglang/blob/v0.5.23/python/sglang/srt/managers/scheduler.py#L4469-L4540); [`new_token_ratio_tracker.py`](https://github.com/sgl-project/sglang/blob/v0.5.23/python/sglang/srt/managers/scheduler_components/new_token_ratio_tracker.py); [`environ.py` L646–649](https://github.com/sgl-project/sglang/blob/v0.5.23/python/sglang/srt/environ.py#L646-L649) | Exact token pool plus the radix-cache evictable size. The new request is counted at `extend_input_len + min(max_new_tokens, CLIP_MAX_NEW_TOKENS=4096)`. Each running request is counted at its remaining `max_new_tokens × new_token_ratio`. | `new_token_ratio` starts at `0.7 × schedule_conservativeness` (default 1.0), decays to `0.7 × 0.14` over 600 steps, and is re-estimated after a retraction. **For `ignore_eos` requests the ratio is 1.0** ("Fixed-length requests cannot benefit from the early-EOS estimate"). | `AddReqResult.NO_TOKEN` → `break` (no skip-ahead past a non-fitting request). In decode, if `check_decode_mem()` fails, `retract_decode()` re-queues requests. The default `retraction_policy="length"` "retracts short-output, long-input requests first". If even one request cannot fit, it is aborted. |
| **Sarathi-Serve** | Agrawal et al., OSDI'24, §4.2–4.3, Algorithm 1 | Chunked prefill with a per-iteration **token budget τ**, chosen from the TBT SLO and chunking overhead ("The token budget is determined based on two competing factors — TBT SLO requirement and chunked-prefills overhead"). | Line 14: `while can_allocate_request(R_new) ∧ n_t < τ`. Memory admission (`can_allocate_request`) is a **separate** test from τ. | τ is a **compute** budget per engine iteration, **not a memory budget**. It does not bound KV footprint. |
| **llama-server b11606** | [`get_available_slot` L1688](https://github.com/ggml-org/llama.cpp/blob/1b70350c92563449576bcbbf552994b1d1ed847d/tools/server/server-context.cpp#L1688); pilot clauses 1–4 | Slot count only. | A free slot. There is no fit check, and `--kv-unified` lets one sequence use the whole pool. | Purge idle slots, halve the batch, then the overflow abort (§0). Prompt + `n_predict` > pool → HTTP 200 with truncated output. |

**Reading across the family.** Two designs exist.
- **Full-reservation** systems (Orca, TGI) count every admitted model request at its peak and
  never need to preempt.
- **Optimistic** systems (vLLM by prompt only; SGLang by a discounted `new_token_ratio`) admit
  more, and recover by preemption or retraction.

Our runtime has no recovery path, so only the full-reservation design is safe for us. SGLang
itself falls back to full reservation (ratio 1.0) for `ignore_eos` model requests, which is
exactly our workload. Every system above stops at the first model request that does not fit
(`break`), so none of them backfills by default.

**[adaptation] What we build.** Arm B is Orca Algorithm 1 at request level:
- `max_tokens` becomes `n_prompt_tokens + n_predict`, and `n_slots` becomes `memory_budget_tokens`;
- strict arrival order with `break`, as in Orca, TGI, vLLM and SGLang;
- the existing `id_slot` pinning is kept.

What differs from the sources:
- **We cannot reclaim memory.** The sources' engines can preempt or retract. We cannot, so the
  projection must be a hard upper bound.
- **Our peak is exact.** Their `max_tokens` is an upper bound, which is why vLLM's Orca baselines
  are "Oracle/Pow2/Max".
- **A model request grows gradually.** Its real occupancy rises linearly from the prompt to the
  peak, so a full-peak gate holds back work during the ramp. This explains why about 28% of
  Phase 1's over-budget spells ended safely.

**Predictions (Setup P).**
- **P1.1 (Orca/TGI full reservation = arm B).** Pooled B − A SLO-goodput is > 0, with the 95% CI
  excluding 0, and not negative at either rate. *Refuted* if the CI includes 0 or either rate is
  negative.
  - On GPU, B has 0 `pool_exhausted` failures at 0.05/s. Any abort there would mean that
    accounting or KV-cell fragmentation lets real occupancy exceed the projection.
  - In the simulator, 0 pool failures holds by construction, so it does not test anything there.
- **P1.2 (vLLM/SGLang optimistic admission, [adaptation] arm "B-r0.7").** Admit if
  in-flight Σ(prompt + 0.7·`n_predict`) + new prompt + `n_predict` ≤ budget, with no recovery
  path. This produces `pool_exhausted` failures on ≥ 2 of 5 seeds at 0.05/s and lower SLO-goodput
  than B. *Refuted* if B-r0.7 has 0 pool failures on all seeds, which would make the discount free
  here.
- **P1.3 (Sarathi's compute budget).** Under B, timeouts stay at 0 at both rates (A already has 0).
  Compute, which τ manages, is therefore not binding at 0.025–0.05/s, and a compute cap is not a
  Phase 2 lever at these rates (it bears on H2 at 0.1/s). *Refuted* if B produces timeouts at
  either rate.
- **P1.4 (llama-server native = arm A).** Not a new arm. A reproduces Phase 1's pool-failure
  shares within the CIs (pilot plan §2: 23% and 29% calibrated).

---

## 2. Backfilling with starvation protection

| Technique | Source | What it knows | Rule | Starvation guard |
| --- | --- | --- | --- | --- |
| **EASY (aggressive) backfilling** | Lifka, JSSPP'95, LNCS 949, pp. 295–303. **Full text not reached** (Springer paywall); algorithm taken from Mu'alem & Feitelson §2.2, which cites Lifka as [17]. | User runtime **estimates** for each job (HPC term). Processors freed only at job termination. | "Find the shadow time and extra nodes": sort running jobs by expected termination, accumulate freed nodes until the **first queued job** fits (the shadow time); leftover nodes are "extra nodes". A later job may start if it "will terminate by the shadow time", or uses no more than min(free, extra) nodes. | Only the head is guaranteed: it is "aggressive" and "allows short jobs to skip ahead provided they do not delay *the job at the head of the queue*". Other queued jobs can see "unbounded queueing delays". |
| **Conservative backfilling** | Mu'alem & Feitelson, IEEE TPDS 12(6), 2001, §2.1 | Same estimates. A profile of future processor usage. | Each arriving job gets an anchor point (the earliest time it fits for its whole estimated runtime). A job may move forward only "if [it does] not delay *any* previous job in the queue". | Reservation for every queued job: "there is no danger of starvation". When jobs end early, they "compress" the schedule rather than re-backfill. Finding: EASY wins on SP2 workloads; elsewhere the two are similar. |
| **Bounded leapfrogging** | Mu'alem & Feitelson §1 (describing earlier non-FCFS practice) | No estimates needed. | "allow only a limited number of jobs to leapfrog a job that cannot be serviced, and then start to reserve (and idle) the processors anyway". | Bypass counter. This is arm C. |
| **Slurm `sched/backfill`** | [sched_config](https://slurm.schedmd.com/sched_config.html), [slurm.conf](https://slurm.schedmd.com/slurm.conf.html) (Slurm 26.11 docs, read 2026-11-26) | Job time limits as runtime estimates ("reasonably accurate time limits are important for backfill scheduling to work well"). | Start a lower-priority job if "doing so does not delay the expected start time" of any higher-priority job, else reserve its resources. `bf_window` (default 1440 min) is how far ahead it plans. `bf_resolution` (60 s) sets its time granularity. | `bf_window` ≥ the longest time limit "to prevent job starvation". **`bf_min_age_reserve`**: no reservation for a pending job until it has waited N s, which "can be valuable if jobs lack time limits". `bf_min_prio_reserve`. `PriorityWeightAge` (age in the priority score). |
| **FastServe skip-join MLFQ** | Wu et al., arXiv:2305.05920 (v3, 2024), §4.1 | Input length (sets the first queue). No output length. Preempts at token granularity, with proactive KV swap (§4.2). | New jobs "skip-join" a queue set by their prefill time. They are demoted when their quantum runs out. | "the scheduler periodically examines the starved jobs and promotes them to the highest priority queue". |
| **Agentix (= Autellix)** | Luo et al., NSDI'26 (bib `luo2026agentix`; arXiv:2502.13965 as "Autellix"), §4.1–4.2 | Program-level attained service (PLAS: summed runtime of a program's earlier calls). Preemption with GPU↔CPU swap. | Discretized MLFQ over PLAS priorities. | Promote a call to Q1 when (W_p + W_c)/(T_p + T_c) exceeds a threshold β. The authors note that naive wait-threshold promotion "reduces Agentix to naive MLFQ". |
| **SGLang order policies** | Paper §3 (arXiv:2312.07104); [`schedule_policy.py` L304–315, L460–492 @v0.5.23](https://github.com/sgl-project/sglang/blob/v0.5.23/python/sglang/srt/managers/schedule_policy.py#L460-L492) | Prefix-match length per waiting request. | Paper Algorithm 1 (longest prefix first) is **first-fit**: `if req.size() + current_size < available_size then append`, with no break. Current source defaults to `schedule_policy="fcfs"`, and memory failure `break`s. `lpm` and `hrrn` fall back to FCFS above 128 waiting requests. | Paper: greedy cache-aware scheduling "can lead to starvation". Source `hrrn`: "Highest Response Ratio Next, with token-based aging" (ratio = waited prefill tokens / uncached tokens). |
| **vLLM / TGI** | §1 rows above | — | No backfill: `break` on the first non-fitting request. vLLM V1 skips waiting requests only for non-memory reasons (LoRA limits, pending KV loads, …). | FCFS itself, which the vLLM paper describes as "ensuring fairness and preventing starvation". |
| **Continuum program-level FCFS** | Li et al., arXiv:2511.02230, §5.1 | Program (agent task) arrival time. TTL pins. | Waiting order: preempted first, then within-TTL pinned, then "program-level arrival time". | Ordering by the agent task's arrival, not the model request's. |

**The key mismatch.**
- **What the HPC methods rest on.** HPC backfilling relies on *runtime estimates* and gives the
  head a *reservation* at a predictable shadow time. Processors are released only at job end,
  which is also true of our in-flight footprint: it falls only when a model request completes.
- **Our estimate is not given.** We are not given a runtime estimate, but we can compute one
  (`[adaptation]`): remaining time ≈ uncached prefill + remaining `n_predict` × decode time per
  token. The pilot plan's machine-B calibration gives a median of 0.0171 s per output token
  (p90 0.023) and 0.00048 s per uncached prompt token.
- **Our estimate is correlated with load.** Decode time per token grows with the number of
  model requests in flight, so admitting a bypasser slows everything, including the head's
  shadow time. The HPC sources assume a job's runtime does not depend on its co-runners.
- **The proxy lacks one input.** It cannot compute elapsed time per active model request,
  because `ActiveRequest` has no admission time.
- **The starving unit is the agent task, not the model request.** A reservation protects one
  model request. A long agent task then re-queues after every tool delay, behind newer arrivals,
  so per-request reservations do not bound its total wait (H3). Program-level ordering
  (Continuum, Agentix) addresses that unit. EASY and Slurm do not.

**[adaptation] Candidates for arm C and beyond.**
- **C (bounded leapfrog, as planned).** After the first bypass, stop. This needs policy state,
  which is decision D2.
- **C-EASY.** Compute the head's shadow time from active model requests' estimated completions.
  Admit a later model request only if (i) it fits now and its estimated completion ≤ the shadow
  time, or (ii) it fits within the "extra" tokens: budget − head's footprint − the footprint
  still in flight at the shadow time.
- **C-age (Slurm `bf_min_age_reserve`).** Any fitting model request may pass the head until the
  head has waited T_age. After that, strict FIFO.
- **Program-FCFS.** Order pending model requests by their agent task's arrival time, then step.

**Predictions (Setup P).**
- **P2.1 (bounded leapfrog = C).** Pooled C − B is below δ = 0.125 tasks/min, or its CI includes
  0, at 0.025/s. Blocked episodes are rare at that rate: Phase 1's mean admitted footprint was
  21–35% of the budget. *Refuted* if C − B ≥ δ with a CI lower bound > 0 at 0.025/s.
- **P2.2 (EASY-style reservation).** Long-task mean wait under C-EASY ≤ under C at 0.05/s, and
  long-task completion under C-EASY ≥ under B. *Refuted* if C-EASY's long-task completion is
  lower than B's at either rate. That would mean estimate error, from batch-dependent decode,
  lets bypassers delay the head.
- **P2.3 (conservative vs EASY).** At blocked decisions, median `n_pending` ≤ 2 at both rates,
  so conservative and EASY backfilling make the same choice on most decisions. A conservative
  arm is then not worth building. *Refuted* if median `n_pending` at blocked decisions is > 2 at
  0.05/s.
- **P2.4 (Slurm age threshold, C-age with T_age = 10 s).** Lower mean queueing than B, but
  long-task completion lower than B at 0.05/s (unguarded passing favours short agent tasks).
  *Refuted* if long-task completion under C-age ≥ B at 0.05/s.
- **P2.5 (FastServe/Agentix promotion).** No arm proposed. Both rely on preemption to act on a
  promoted job's priority, which we lack, so promotion reduces to reordering the queue, which is
  P2.6.
- **P2.6 (Continuum/Agentix program-level order, Program-FCFS on top of B).** Long-task
  completion under Program-FCFS ≥ B at 0.05/s, and SLO-goodput not lower. *Refuted* if either is
  lower with a CI excluding 0.

---

## 3. KV retention across tool calls

| Technique | Source | What it knows or controls | Policy |
| --- | --- | --- | --- |
| **InferCept** | Abhyankar et al., ICML'24 (PMLR 235), §3.2, §4.3–4.4 (arXiv:2402.01869) | Engine-internal (built on vLLM). Exact context size C per paused request. Profiled T_fwd and T_swap. Chunked recompute and swap. | Memory waste per interception: **Preserve** = T_INT × C × M (Eq. 2). **Discard** = T_fwd(C) × (C + C_other) × M (Eq. 1). **Swap** = 2 × T_swap(C) × C_batch × M (Eq. 3). Sort by min(Preserve, ChunkDiscard) descending, swap up to the swap budget, and preserve or discard the rest by Eq. 5. Unknown durations are estimated as "T̂_INT = t_now − t_call", which reached "93% of the performance compared with using an oracle". Resumed requests are served FCFS by original arrival. |
| **Continuum** | Li et al., arXiv:2511.02230 (2025; v7 read; venue unverified), §4–5 | Engine-internal (built on vLLM). Parses tool calls. Per-tool duration history. Offline prefill/reload profile. | "pins the KV cache in GPU memory" for a TTL chosen from a cost-benefit model of reload cost and per-turn queueing delay. Unpins at expiry unless the program's next request is already waiting. **Deadlock guard**: when a new request cannot be scheduled, it "selects victims from pinned_requests with the latest program arrival time to unpin". It criticises InferCept for pinning "until the next request arrives", which breaks under variable tool durations. |
| **CachedAttention / AttentionStore** | Gao et al., USENIX ATC'24, §3.3 | HBM–DRAM–SSD hierarchy. The job queue. | "scheduler-aware" prefetch and eviction: look-ahead windows over the job queue, evicting items not needed soon instead of using LRU/FIFO, which "solely rely on the historical access information". |
| **SGLang RadixAttention** | Zheng et al., NeurIPS'24, §3 | Radix tree with reference counts. | "A node is evictable if its reference counter is zero." "We let the cached tokens and the currently running requests share the same memory pool", and the tree is an LRU cache ("treating the KV cache as a tree-based LRU cache"). |
| **KVFlow** | Pan et al., arXiv:2507.07400 (2025; venue unverified) | An "Agent Step Graph" of the workflow. | Evict by "steps-to-execution" instead of LRU, with overlapped prefetch. |
| **Agentix** | Luo et al., NSDI'26, §4.2 | Preemptive engine with a batched swap kernel. | Swaps KV on preemption. Continuum describes it as using "end-of-turn eviction" (we did not find an explicit statement in Agentix: unverified). |
| **llama-server** | README @1b70350c; pilot clauses 4–5 | `id_slot`, `cache_prompt`, `--cache-ram`, `--cache-idle-slots`, `/slots` save/restore/erase (needs `--slot-save-path`). | Implicit preserve: an idle slot keeps its KV until reused, purged in slot-index order under pressure, or offloaded by `--cache-idle-slots`. |

**What we actually control.** Three cache policies are available today, and the proxy chooses only
where each model request lands:
- **Resident** (preserve, with `--no-cache-idle-slots` and pinning). This is the policy Phase 1
  favoured over off by 4.8–5.9×.
- **Offload** (swap to host RAM with `--cache-idle-slots`). It must run unpinned, because pinned
  requests get 0 cached tokens.
- **Off** (discard).

The proxy has no per-task choice of preserve, discard or swap without `--slot-save-path` and
`/slots/{id}?action=erase|save|restore`. Those actions are synchronous HTTP calls deferred while
a slot is busy, and the pilot did not test them.

**[adaptation] InferCept's rule with our numbers.** Ignoring C_other, which only favours preserve
further, preserve beats discard when T_INT < T_fwd(C). We approximate T_fwd(C) as
0.00048 s/token × C.
- At T_INT = 1 s the break-even context is about 2,100 tokens.
- Long-context agent tasks (≥ 4,000 tokens) are preserve cases.
- Early steps of short-context agent tasks (500–1,000 tokens) are discard cases when the batch is
  otherwise empty.
- The tool delay's p90 is about 1.9 s (break-even about 4,000 tokens). The tool-delay sweep's
  4 s median moves break-even to about 8,300 tokens, so most contexts flip to discard or swap.

**[adaptation] Scheduler-aware eviction (CachedAttention, KVFlow) without eviction control.**
llama-server purges the *first idle slot in index order*. The proxy can choose which slot a task
is pinned to, and so can place retained context it would least mind losing in low-index slots.
Candidates are the largest T_INT so far (InferCept's estimator), or the smallest C (cheapest to
recompute). This uses only `id_slot`.

**Predictions (Setup P).**
- **P3.1 (InferCept preserve vs discard).** Under B, the share of step ≥ 2 model requests whose
  retained context was purged (`n_cached_tokens` < the previous step's prompt + output − 64) is
  < 5% at both rates. Any per-task retention rule can then move SLO-goodput only within that
  margin. *Refuted* if the purged share is ≥ 5% at 0.05/s.
- **P3.2 (Continuum TTL, as accounting).** See P4.2.
- **P3.3 (CachedAttention/KVFlow-style slot placement).** No detectable SLO-goodput difference
  from B (CI includes 0) at either rate, because purges are rare (P3.1). *Refuted* if the
  difference is significant at 0.05/s.
- **P3.4 (RadixAttention-style evictable cache = resident without counting).** This is
  arm B as specified, and is covered by P4.1.
- **P3.5 (llama-server offload = swap).** Under B with pinning off for offload, offload − resident
  SLO-goodput has a CI including 0 at both rates, matching Phase 1 under FIFO. *Refuted* if
  either sign is significant. The 4 s median from the tool-delay sweep is where the sources
  predict that offload gains.

---

## 4. Retained context and footprint accounting

**Phase 1 accounting.** The footprint counts only model requests in flight. Retained context of
agent tasks in tool delay also occupies the pool under resident caching. The proxy records it
(`retained_tokens` in `kv.jsonl`), but the policy never sees it. An agent task's own retained
context is part of its next prompt, and `_schedule` pops it at admission, so adding it would not
double count.

**What the sources imply.** They split by who owns eviction.

- **Do not count it (vLLM V1, SGLang).**
  - *vLLM V1.* Cached blocks with `ref_cnt = 0` stay in `free_block_queue` "including eviction
    candidates when caching is enabled"
    ([`block_pool.py` @v0.34.0](https://github.com/vllm-project/vllm/blob/v0.34.0/vllm/v1/core/block_pool.py#L105-L153)),
    so they count as free.
  - *SGLang.* Admission uses `available_size = T.evictable_size() + P.available_size()` (paper,
    Algorithm 1), and the source notes `rem_total_tokens` "INCLUDES `full_evictable_size()`".
  - *Why this is safe for them.* Unreferenced KV is evictable on demand, and eviction runs
    before failure.
  - *Our runtime matches.* `try_clear_idle_slots()` runs before any abort. So with in-flight
    footprint ≤ budget, the running model requests always fit once idle slots are purged. The
    exception is KV-cell fragmentation in llama.cpp's unified cache (unverified). The cost
    shows up as recomputed prefixes, not as an overflow abort.
- **Count it while pinned (InferCept Preserve, Continuum).** Pinned KV is held memory. Continuum
  must then add a deadlock guard, because "the entire scheduling loop could be stuck" when pins
  fill memory.
  - *How the deadlock arises for us.* The head is task X's next step. Task Y is in tool delay
    with counted retained context. Y's next model request queues behind X. X cannot fit while
    Y's retained context is counted, and Y's context is only released when Y runs. Under strict
    FIFO, X and Y wait on each other.
  - *We cannot pin.* The runtime will purge "pinned" context regardless. Counting retained
    context therefore protects reuse only indirectly: the gate keeps total demand low enough
    that no purge is needed.

**[adaptation] Options.**
- **(a) In-flight only.** Arm B, decision D1 as settled (ADR-0005).
- **(b) In-flight + retained, with a TTL.** Continuum-style: stop counting a task's retained
  context T after its last completion, for example T = p90 tool delay ≈ 1.9 s. Release it at
  once if that task's next model request is pending, to break the X/Y cycle above.
- **(c) In-flight + all retained.** Do not use it: it can deadlock strict FIFO.

**Predictions (Setup P).**
- **P4.1 (in-flight only = B).** `cached_token_fraction` under B is within 3 percentage points of
  A at both rates. Purges needed only to satisfy the gate are rare, since Phase 1 found nothing
  idle at aborts. *Refuted* if B is more than 3 points below A at either rate.
- **P4.2 (TTL-counted retained, option b).** Compared with B: mean queueing is higher,
  `cached_token_fraction` is higher by at most 3 points, and SLO-goodput is not higher (CI
  includes 0 or is negative) at both rates. *Refuted* if option (b) beats B on SLO-goodput with a
  CI excluding 0. That would mean purges cost more than they appear to.
- **P4.3 (option c).** At least one run at 0.05/s shows a stall: a pending head never admitted
  until its hard timeout while the in-flight footprint is 0. *Refuted* if no stall occurs. This
  tests the deadlock argument above, not a candidate policy.

---

## 5. Open questions the sources do not settle

1. **KV-cell fragmentation.** Does in-flight footprint ≤ budget guarantee no overflow abort on
   llama-server's unified KV cache, given cell fragmentation? The engine-internal sources count
   blocks, not tokens. Only the GPU run can answer this.
2. **Load-dependent estimates.** How should a shadow time be estimated when decode time per token
   depends on how many model requests are in flight? EASY and Slurm assume a job's runtime does
   not depend on its co-runners.
3. **Bypass bound.** How many bypasses per blocked head? Mu'alem & Feitelson say "a limited
   number" but give no value, and our k = 1 is a choice, not a sourced one.
4. **Reservation unit.** Should reservations attach to the model request or to the agent task?
   Program-level ordering (Continuum, Agentix) and per-request reservation (EASY) have not been
   compared for multi-step tasks with tool delays.
5. **Waiting tasks' retained context.** Should the retained context of a task whose next model
   request is already pending count against the budget? Continuum keeps such pins; no source
   frames this as an admission-accounting question.
6. **Retention vs admission under long tool delays.** At long tool delays, does preserve vs
   discard (InferCept's rule) interact with admission? Phase 1 says aborts occur with nothing
   idle at 1 s, so the sources' retention gains may only appear at the sweep's longer delays.
7. **SGLang's change of design.** Why did SGLang move from the paper's first-fit Algorithm 1 to a
   `break` on `NO_TOKEN`? The change is not documented in what we read (unverified rationale).

---

## 6. References

All URLs were accessed 2026-11-26. Code permalinks pin the commit or tag read.

- **[yu2022orca]** G.-I. Yu, J. S. Jeong, G.-W. Kim, S. Kim, B.-G. Chun. *Orca: A Distributed
  Serving System for Transformer-Based Generative Models.* OSDI 2022.
  https://www.usenix.org/system/files/osdi22-yu.pdf
- **[kwon2023pagedattention]** W. Kwon et al. *Efficient Memory Management for Large Language
  Model Serving with PagedAttention.* SOSP 2023. https://arxiv.org/abs/2309.06180
- **vLLM source.**
  - v0.6.3, V0 scheduler:
    https://github.com/vllm-project/vllm/blob/v0.6.3/vllm/core/scheduler.py and
    https://github.com/vllm-project/vllm/blob/v0.6.3/vllm/core/block_manager_v1.py
  - v0.34.0, V1 scheduler:
    https://github.com/vllm-project/vllm/blob/v0.34.0/vllm/v1/core/sched/scheduler.py
  - v0.34.0, scheduler config:
    https://github.com/vllm-project/vllm/blob/v0.34.0/vllm/config/scheduler.py
  - v0.34.0, block pool:
    https://github.com/vllm-project/vllm/blob/v0.34.0/vllm/v1/core/block_pool.py
- **TGI source** at commit b4adbf2f6e2e721280bd0ea5f91d70f7d033f5ed (Hugging Face
  text-generation-inference): `backends/v3/src/queue.rs`, `backends/v3/src/backend.rs`,
  `launcher/src/main.rs`.
  https://github.com/huggingface/text-generation-inference/tree/b4adbf2f6e2e721280bd0ea5f91d70f7d033f5ed
- **[zheng2024sglang]** L. Zheng et al. *SGLang: Efficient Execution of Structured Language Model
  Programs.* NeurIPS 2024. https://arxiv.org/abs/2312.07104
- **SGLang source**, tag v0.5.23: `managers/schedule_policy.py`, `managers/scheduler.py`,
  `managers/schedule_batch.py`, `managers/scheduler_components/new_token_ratio_tracker.py`,
  `environ.py`, `arg_groups/fields/schedule.py`.
  https://github.com/sgl-project/sglang/tree/v0.5.23/python/sglang/srt
- **[agrawal2024sarathi]** A. Agrawal et al. *Taming Throughput-Latency Tradeoff in LLM Inference
  with Sarathi-Serve.* OSDI 2024. https://arxiv.org/abs/2403.02310
- **[llamacpp]** ggml-org. *llama.cpp*, release b11606, commit
  1b70350c92563449576bcbbf552994b1d1ed847d: `tools/server/server-context.cpp` and
  `tools/server/README.md`.
  https://github.com/ggml-org/llama.cpp/tree/1b70350c92563449576bcbbf552994b1d1ed847d/tools/server
- D. A. Lifka. *The ANL/IBM SP Scheduling System.* JSSPP 1995, LNCS 949, pp. 295–303.
  doi:10.1007/3-540-60153-8_35. **Full text not reached (paywall).** Metadata verified via
  Crossref. The algorithm is cited through Mu'alem & Feitelson.
- A. W. Mu'alem, D. G. Feitelson. *Utilization, Predictability, Workloads, and User Runtime
  Estimates in Scheduling the IBM SP2 with Backfilling.* IEEE TPDS 12(6):529–543, 2001.
  doi:10.1109/71.932708. Author copy: https://www.cse.huji.ac.il/~feit/papers/SP2backfil01TPDS.pdf
- SchedMD. *Slurm Scheduler Configuration Guide* and *slurm.conf(5)*, Slurm 26.11 documentation.
  https://slurm.schedmd.com/sched_config.html, https://slurm.schedmd.com/slurm.conf.html
- B. Wu, Y. Zhong, Z. Zhang, S. Liu, F. Liu, Y. Sun, G. Huang, X. Liu, X. Jin. *Fast Distributed
  Inference Serving for Large Language Models* (FastServe). arXiv:2305.05920v3, 2024.
  https://arxiv.org/abs/2305.05920
- **[luo2026agentix]** M. Luo, X. Shi, C. Cai, T. Zhang, J. Wong, Y. Wang, C. Wang, Y. Huang,
  Z. Chen, J. E. Gonzalez, I. Stoica. *Agentix: An Efficient Serving Engine for LLM Agents as
  General Programs.* NSDI 2026 (preprint titled *Autellix*, arXiv:2502.13965).
  https://www.usenix.org/system/files/conference/nsdi26/nsdi26spring_luo_prepub.pdf
- R. Abhyankar, Z. He, V. Srivatsa, H. Zhang, Y. Zhang. *InferCept: Efficient Intercept Support for
  Augmented Large Language Model Inference.* ICML 2024, PMLR 235.
  https://arxiv.org/abs/2402.01869
- H. Li, R. He, Q. Mang, Q. Zhang, H. Mao, X. Chen, H. Zhou, H. Zhang, A. Cheung, J. Gonzalez,
  I. Stoica. *Continuum: Efficient and Robust Multi-Turn LLM Agent Scheduling with KV Cache
  Time-to-Live.* arXiv:2511.02230, 2025 (v7 read; the PDF is set in a PVLDB template; venue
  unverified). https://arxiv.org/abs/2511.02230
- B. Gao, Z. He, P. Sharma, Q. Kang, D. Jevdjic, J. Deng, X. Yang, Z. Yu, P. Zuo. *Cost-Efficient
  Large Language Model Serving for Multi-turn Conversations with CachedAttention.* USENIX ATC 2024.
  https://www.usenix.org/conference/atc24/presentation/gao-bin-cost
- Z. Pan et al. *KVFlow: Efficient Prefix Caching for Accelerating LLM-Based Multi-Agent
  Workflows.* arXiv:2507.07400, 2025. https://arxiv.org/abs/2507.07400
