"""The pilot runner's pressure gate (scripts/phase2-sim-pilot.sh).

The runner is driven with a stand-in ``python`` on PATH that records each call, makes the
sweep directories it is asked for, and prints canned gate lines with a chosen exit code. No
sweep is simulated.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).parents[1]
BASH = shutil.which("bash")

GATE_LINES = ("GATE rate 0.025: pool failures on 3/5 seeds, 23.2% of tasks -> PASS\n"
              "GATE rate 0.05: pool failures on 0/5 seeds, 0.0% of tasks -> FAIL\n")

FAKE_PYTHON = r"""#!/usr/bin/env bash
echo "$*" >> "$FAKE_LOG"
case " $* " in
  *" --gate "*) printf '%s' "$FAKE_GATE_OUT"; exit "$FAKE_GATE_EXIT" ;;
  *" sweep "*) while [ $# -gt 0 ]; do [ "$1" = --out ] && mkdir -p "$2"; shift; done ;;
esac
exit 0
"""

pytestmark = pytest.mark.skipif(BASH is None, reason="needs bash")


def run_pilot(tmp_path: Path, gate_exit: int) -> tuple[subprocess.CompletedProcess, Path, str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "python"
    fake.write_text(FAKE_PYTHON, newline="\n")
    fake.chmod(0o755)
    log = tmp_path / "calls.log"
    out = tmp_path / "run"
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
           "FAKE_LOG": str(log), "FAKE_GATE_OUT": GATE_LINES, "FAKE_GATE_EXIT": str(gate_exit)}
    proc = subprocess.run([BASH, "scripts/phase2-sim-pilot.sh", str(out)], cwd=REPO, env=env,
                          capture_output=True, text=True)
    return proc, out, log.read_text() if log.exists() else ""


def test_the_gate_lines_are_kept_in_gate_txt_and_still_printed(tmp_path):
    proc, out, calls = run_pilot(tmp_path, gate_exit=0)

    assert proc.returncode == 0, proc.stderr
    assert (out / "gate.txt").read_text() == GATE_LINES
    assert GATE_LINES in proc.stdout
    assert "phase2-sim-pilot.toml" in calls  # the pilot sweep ran after the gate


def test_a_failed_gate_stops_the_runner_with_its_exit_code_and_gate_txt_written(tmp_path):
    proc, out, calls = run_pilot(tmp_path, gate_exit=2)

    assert proc.returncode == 2
    assert (out / "gate.txt").read_text() == GATE_LINES
    assert "phase2-sim-pilot.toml" not in calls  # nothing ran after the gate
