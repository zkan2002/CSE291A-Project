# Sweeps

```sh
python -m uv run agentserve sweep configs/phase1-dev.toml --out results/phase1-dev --dry-run  # list sweep runs
python -m uv run agentserve sweep configs/phase1-dev.toml --out results/phase1-dev            # run / resume
python -m uv run agentserve report results/phase1-dev --out results/phase1-dev/report
```

One command runs a whole grid. Rerunning the same command resumes an interrupted
sweep: sweep runs already complete are skipped, everything else runs. The sweep is
serial (one GPU), and each run starts fresh llama-server processes and stops them
(cold start, unloaded measurement, experiment; see [`run-directory.md`](run-directory.md)),
so no cached state carries over between configurations. Before and after every
real sweep run the runner checks that no server answers on the configured port, and
refuses to go on if one does.

## Sweep config

```toml
[sweep]
seeds = [1, 2, 3, 4, 5]
# slots = 8             # default: the runtime's slot count follows N

[[grid]]                # one or more; their sweep runs are unioned (a shared one runs once)
policy = ["task_level_fifo", "request_level_fifo"]
concurrency = [1, 2, 4, 8]
memory_budget = [16384]
arrival_rate = [0.1]
cache_policy = ["resident"]
# tool_delay = [1.0, 4.0] # median tool delay (s); omit to keep the base config's
# seeds = [1, 2]        # overrides [sweep] seeds for this grid

[base.run]              # every table of an `agentserve run` config, under `base.`
...
```

A grid that leaves an axis out keeps the base config's value.

| Axis | Sets |
| --- | --- |
| `policy` | `policy.name` |
| `concurrency` | `policy.concurrency` (N), and the slot count (`server.slots` / `runtime.n_slots`) unless `[sweep] slots` fixes it |
| `memory_budget` | `server.memory_budget` (real) or `runtime.memory_budget_tokens` (simulated) |
| `arrival_rate` | `workload.arrival_rate_per_s` |
| `cache_policy` | `resident`: `cache_idle_slots = false`, agent tasks pinned with `id_slot`. `offload`: `cache_idle_slots = true` (needs the base's host-RAM cache, `cache_ram_mib` / `cache_ram_tokens`), not pinned. `off`: `cache_prompt = false` and no host-RAM cache. See pilot amendment 6. |
| `tool_delay` | `workload.tool_delay_median_s` (seconds), for every task class; refused if a class sets its own. At one seed, every median draws the same agent tasks with their tool delays scaled, so runs at different delays are paired. |

## Sweep directory

| Path | Contents |
| --- | --- |
| `runs/<sweep-run>/` | One complete run directory per sweep run, named `<policy>-n<N>-b<budget>-r<rate>-<cache>-s<seed>`; a grid with a `tool_delay` axis adds `-d<delay>` before `-s<seed>`, so sweeps without one keep their names. |
| `runs/<sweep-run>.partial/`, `runs/<sweep-run>.<k>.partial/` | A sweep run in progress, or an attempt that failed or was interrupted (kept for inspection, retried on the next invocation). `report` ignores them. |
| `sweep.json` | The sweep config and its list of sweep runs (`sweep_runs`), as last invoked. |
| `sweep.jsonl` | One line per attempt at a sweep run: `sweep_run` (its name), `status` (`complete`, `skipped`, `failed`, `interrupted`), `at`, `wall_s`, `error`, and `fresh_servers` for real sweep runs. |
| `unloaded-cache/` | Unloaded completion times per agent task, measured on the reference runtime config, so shared by every sweep run whatever its policy, cache policy and budget (see `unloaded.jsonl` and `--unloaded-cache`). |

A failed sweep run (for example a server that won't start) is recorded and the sweep
moves on; the command then exits with status 1. Resuming with a sweep config
whose sweep runs differ from the complete ones already in the directory is refused:
sweep into a new directory instead.

## Crashes and checkpoints

What a crash (llama-server, the sweep process, or the pod) costs:

- **Complete sweep runs: nothing.** A run directory is renamed from `.partial` only once
  the run is complete, and is never rerun.
- **The run in progress: that run.** A run is one measurement on fresh servers (cold start,
  warm-up, arrival window, drain), so it is not resumed part-way; it is rerun from the start
  on the next invocation, and the failed attempt is kept as `<sweep-run>.<k>.partial`.
  A run whose llama-server (cold-start, unloaded or experiment) exited before the run
  stopped it fails the same way, even though every agent task was recorded: its model
  requests failed because of the crash, so it is not a measurement and is never promoted.
- **Unloaded measurements: at most one agent task.** Each agent task's unloaded completion
  time is written to `unloaded-cache/` as soon as it is measured, atomically (written to a
  `.tmp` file, then renamed), so a crash never leaves a truncated cache file. This matters at
  long tool delays, where the unloaded measurement of one seed takes tens of minutes.

`scripts/sweep-until-done.sh CONFIG OUT` (on the pod, inside tmux) reruns the sweep until
every sweep run is complete, up to `PASSES` passes (default 4), and builds `OUT/report`; it
exits 0 only if both succeeded. It refuses to start while a server already answers on the
sweep's port (another sweep may own it), and between passes stops only the llama-servers its
own sweep started, found by an environment tag they inherit. If the pod restarts, rerun it.
`scripts/tool-delay-sweep.sh` builds on it: the equivalence check against machine B first,
the delay sweep only if it passes, then a report of the delay runs with exactly the matched
machine-B runs. On a pod without a network volume, run
`scripts/pull-results.sh POD REMOTE_OUT LOCAL_OUT [INTERVAL_MIN]` on the desktop: every
`INTERVAL_MIN` minutes (default 30) it copies the complete runs not yet there, plus
`sweep.json`, `sweep.jsonl` and `unloaded-cache/`, through a staging directory, so a
dropped connection never leaves a half-copied run.

A report refuses two runs of one configuration with the same seed (for example an
equivalence rerun reported together with the machine it was checked against): a seed counts
once in a confidence interval. Report such runs separately, or pass run directories
explicitly.
