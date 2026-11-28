"""Overtakes attributed to the blocked head they passed (scripts/phase2_overtakes_per_head.py).

The #15 sanity check: bypass (footprint_bypass1) lets at most one model request pass each blocked head.
"""

import importlib.util
import json
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "phase2_overtakes_per_head", Path(__file__).parents[1] / "scripts" / "phase2_overtakes_per_head.py")
oph = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(oph)


def _req(task_id, arrived, admitted, completed=None, step=0):
    return {"task_id": task_id, "step": step, "arrived_s": arrived, "admitted_s": admitted,
            "completed_s": completed if completed is not None else (admitted or arrived) + 1.0}


def test_fifo_admissions_have_no_overtakes():
    reqs = [_req(0, 0.0, 0.0), _req(1, 1.0, 3.0), _req(2, 2.0, 4.0)]
    assert oph.overtakes_by_head(reqs) == {}


def test_a_bypass_is_charged_to_the_earliest_waiting_request_only():
    # task 1 (head) and task 2 wait; task 3 is admitted past both at t=5
    reqs = [_req(1, 1.0, 9.0), _req(2, 2.0, 9.5), _req(3, 3.0, 5.0)]
    assert oph.overtakes_by_head(reqs) == {(1, 0): 1}


def test_two_requests_passing_the_same_head_count_twice():
    reqs = [_req(1, 1.0, 9.0), _req(2, 2.0, 4.0), _req(3, 3.0, 6.0)]
    assert oph.overtakes_by_head(reqs) == {(1, 0): 2}


def test_sweep_summary_reports_each_run_from_its_requests_file(tmp_path):
    run = tmp_path / "runs" / "footprint_bypass1-n8-r0.05-s1"
    run.mkdir(parents=True)
    (tmp_path / "runs" / "half.partial").mkdir()
    reqs = [_req(1, 1.0, 9.0), _req(2, 2.0, 4.0), _req(5, 10.0, 12.0), _req(6, 11.0, 11.5)]
    (run / "requests.jsonl").write_text("".join(json.dumps(r) + "\n" for r in reqs))
    assert oph.sweep_summary(tmp_path) == {
        "footprint_bypass1-n8-r0.05-s1": {"overtakes": 2, "heads": 2, "max_per_head": 1}}
