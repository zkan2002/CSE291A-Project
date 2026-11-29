"""The GPU strict-footprint diagnostic's frozen analysis rules (scripts/gpu_strict_diagnostic.py)."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import gpu_strict_diagnostic as diag  # noqa: E402


def test_direction_names_agreement_reversal_and_ties():
    assert diag.direction(0.5, 0.25) == "agree"
    assert diag.direction(-0.5, -2.0) == "agree"
    assert diag.direction(0.5, -0.25) == "REVERSE"
    assert diag.direction(0.0, 0.25) == "tie (GPU)"
    assert diag.direction(0.5, 0.0) == "tie (sim)"
    assert diag.direction(0.0, 0.0) == "tie (both)"


def _req(task, step, slot, arrived, admitted, cached, prompt=1000, out=100, error=None, prompt_s=0.1):
    return {"task_id": task, "step": step, "slot": slot, "arrived_s": arrived, "admitted_s": admitted,
            "first_token_s": None if error else admitted + prompt_s, "completed_s": admitted + 2.0,
            "n_prompt_tokens": prompt, "n_cached_tokens": None if error else cached, "n_predict": out,
            "n_output_tokens": 0 if error else out, "error": error, "prompt_s": None if error else prompt_s}


def _run(tmp_path: Path, tasks, requests) -> Path:
    d = tmp_path / "run"
    d.mkdir()
    (d / "window.json").write_text(json.dumps({"start_s": 60.0, "end_s": 600.0}))
    (d / "tasks.jsonl").write_text("".join(json.dumps(t) + "\n" for t in tasks))
    (d / "requests.jsonl").write_text("".join(json.dumps(r) + "\n" for r in requests))
    return d


def test_returning_requests_queued_lost_and_reassigned(tmp_path):
    task = lambda i, arrived: {"task_id": i, "task_class": "c", "arrived_s": arrived,  # noqa: E731
                               "step_admitted_s": [], "completed_s": 0.0, "failure": None}
    requests = [
        # task 1: step 1 waits 0.5 s, keeps its context (1000 + 100 - 64 <= 1050)
        _req(1, 0, 0, 100.0, 100.0, 0), _req(1, 1, 0, 103.0, 103.5, 1050),
        # task 1 step 2 waits 3 s and loses it in place (its slot untouched): queued, lost
        _req(1, 2, 0, 107.0, 110.0, 0, prompt=1300, prompt_s=0.9),
        # task 2: step 1 loses its context because task 3 took slot 1 in between
        _req(2, 0, 1, 120.0, 120.0, 0), _req(3, 0, 1, 122.5, 122.5, 0), _req(2, 1, 1, 123.0, 125.0, 0),
        # task 2 step 2 failed: neither it nor a step after it is a returning request
        _req(2, 2, 1, 130.0, 130.0, 0, error="pool_exhausted"),
        # task 4 arrived in the warm-up: not measured
        _req(4, 0, 2, 10.0, 10.0, 0), _req(4, 1, 2, 13.0, 20.0, 0),
    ]
    run = _run(tmp_path, [task(1, 100.0), task(2, 120.0), task(3, 122.5), task(4, 10.0)], requests)

    rs = diag.returning(run)
    assert [(r["wait_s"], r["lost"], r["reassigned"]) for r in rs] == [
        (0.5, False, False), (3.0, True, False), (2.0, True, True)]
    m = diag.mechanism(rs)
    assert (m["n"], m["n_q"], m["lost_q"], m["n_nq"], m["lost_nq"]) == (3, 2, 2, 1, 0)
    assert (m["lost_in_place"], m["lost_reassigned"]) == (1, 1)
    assert m["prompt_med_q"] == pytest.approx(0.5) and m["prompt_med_nq"] == pytest.approx(0.1)
    assert m["prompt_mean"] == pytest.approx((0.1 + 0.9 + 0.1) / 3)
