"""Recorder: writes one run directory. The format is described in docs/run-directory.md."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from agentserve import config as cfg

CONFIG_FILE = "config.json"
REQUESTS_FILE = "requests.jsonl"
TASKS_FILE = "tasks.jsonl"
PROMPTS_FILE = "prompts.jsonl"
UNLOADED_FILE = "unloaded.jsonl"
DECISIONS_FILE = "decisions.jsonl"
SAMPLES_FILE = "samples.jsonl"
METADATA_FILE = "metadata.json"
SERVER_LOG_FILE = "server.log"
WINDOW_FILE = "window.json"
COLD_START_FILE = "cold_start.json"
KV_FILE = "kv.jsonl"


@dataclass(frozen=True)
class RequestRecord:
    task_id: int
    step: int
    arrived_s: float
    admitted_s: float | None
    first_token_s: float | None
    completed_s: float
    n_prompt_tokens: int
    n_cached_tokens: int | None
    n_predict: int
    n_output_tokens: int
    slot: int | None
    error: str | None
    prompt_s: float | None = None
    """The runtime's own prefill time (llama-server ``timings.prompt_ms``); None if failed."""
    decode_s: float | None = None
    """The runtime's own decode time (llama-server ``timings.predicted_ms``); None if failed."""


@dataclass(frozen=True)
class TaskRecord:
    task_id: int
    task_class: str
    arrived_s: float
    step_admitted_s: list[float]
    completed_s: float
    failure: str | None


def measured_window(config: dict[str, Any]) -> dict[str, float]:
    """The run protocol's measured window: agent tasks arriving in
    ``[run.warmup_s, run.duration_s)``. Earlier arrivals are the warm-up (run and
    logged, never measured); nothing arrives after ``duration_s``, and the run
    then drains until every agent task has finished or timed out."""
    run = config["run"]
    warmup_s = run.get("warmup_s", 0.0)
    if not 0 <= warmup_s < run["duration_s"]:
        raise ValueError(f"run.warmup_s ({warmup_s}) must be in [0, run.duration_s "
                         f"({run['duration_s']}))")
    return {"start_s": warmup_s, "end_s": run["duration_s"]}


class Recorder:
    def __init__(self, run_dir: Path, config: dict[str, Any]) -> None:
        """Creates ``run_dir``; ``prompts.jsonl`` too if the config records prompts."""
        run_dir.mkdir(parents=True, exist_ok=False)
        self._run_dir = run_dir
        (run_dir / CONFIG_FILE).write_text(json.dumps(config, indent=2, sort_keys=True) + "\n")
        (run_dir / WINDOW_FILE).write_text(json.dumps(measured_window(config), sort_keys=True)
                                           + "\n")
        self._requests = _open(run_dir / REQUESTS_FILE)
        self._tasks = _open(run_dir / TASKS_FILE)
        self._prompts = (_open(run_dir / PROMPTS_FILE) if cfg.record_prompts(config)
                         else None)
        self._decisions = _open(run_dir / DECISIONS_FILE)
        self._kv = _open(run_dir / KV_FILE)
        self._samples = None

    def request(self, record: RequestRecord) -> None:
        _write_line(self._requests, record)

    def task(self, record: TaskRecord) -> None:
        _write_line(self._tasks, record)

    def prompt(self, task_id: int, step: int, prompt_tokens: tuple[int, ...]) -> None:
        """The exact token array of one model request; a no-op unless prompts are recorded."""
        if self._prompts is not None:
            _write_line(self._prompts, {"task_id": task_id, "step": step,
                                        "prompt_tokens": list(prompt_tokens)})

    def decision(self, *, t_s: float, decision_s: float, n_pending: int, n_admitted: int) -> None:
        """One admission-policy decision: when (run clock), how long it took (wall time,
        so this file is not reproducible byte for byte), and how many model requests
        were pending and admitted."""
        _write_line(self._decisions, {"t_s": t_s, "decision_s": decision_s,
                                      "n_pending": n_pending, "n_admitted": n_admitted})

    def kv(self, *, t_s: float, admitted_tokens: int, in_flight_tokens: int,
           retained_tokens: int, runtime_kv_tokens: int | None) -> None:
        """KV occupancy at a change: the token footprint the proxy has admitted (in
        flight plus pinned retained context) and, if known, the runtime's own."""
        _write_line(self._kv, {"t_s": t_s, "admitted_tokens": admitted_tokens,
                               "in_flight_tokens": in_flight_tokens,
                               "retained_tokens": retained_tokens,
                               "runtime_kv_tokens": runtime_kv_tokens})

    def system_sample(self, sample: dict[str, Any]) -> None:
        """One system sample (real runs only; the file is created on the first sample)."""
        if self._samples is None:
            self._samples = _open(self._run_dir / SAMPLES_FILE)
        _write_line(self._samples, sample)

    def metadata(self, metadata: dict[str, Any]) -> None:
        """Run metadata: pinned versions, hashes and launch arguments (real runs only)."""
        (self._run_dir / METADATA_FILE).write_text(
            json.dumps(metadata, indent=2, sort_keys=True) + "\n")

    def cold_start(self, launches: list[dict[str, Any]]) -> None:
        """Every server launch of a real run so far: role, launch to healthy, first
        model requests (rewritten after each launch)."""
        (self._run_dir / COLD_START_FILE).write_text(
            json.dumps({"launches": launches}, indent=2, sort_keys=True) + "\n")

    def unloaded(self, records) -> None:
        """Each agent task's unloaded completion time, task SLO and hard timeout
        (``agentserve.unloaded.UnloadedRecord``), one line per agent task."""
        with _open(self._run_dir / UNLOADED_FILE) as f:
            for record in records:
                _write_line(f, record)

    def close(self) -> None:
        self._requests.close()
        self._tasks.close()
        self._decisions.close()
        self._kv.close()
        for f in (self._prompts, self._samples):
            if f is not None:
                f.close()


def _open(path: Path):
    return open(path, "w", encoding="utf-8", newline="\n")


def _write_line(f, record) -> None:
    line = record if isinstance(record, dict) else asdict(record)
    f.write(json.dumps(line, sort_keys=True) + "\n")
    f.flush()
