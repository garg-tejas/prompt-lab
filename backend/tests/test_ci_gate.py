"""The GitHub Action's pass/fail decision, including runs that finished with little data."""
import importlib.util
from pathlib import Path

import pytest

GATE = Path(__file__).parents[2] / ".github/actions/promptlab-eval/gate.py"
if not GATE.exists():
    pytest.skip("the action is not part of this checkout", allow_module_level=True)
spec = importlib.util.spec_from_file_location("gate", GATE)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


def finished(mean=0.9, scored=20, eligible=20, status="completed"):
    return {"status": status, "results_summary": {
        "total_samples": 20,
        "metrics": {"answer_correctness": {"mean": mean, "n": scored}},
        "metric_eligible_rows": {"answer_correctness": [str(i) for i in range(eligible)]},
    }}


@pytest.mark.parametrize("run, passed, reason", [
    (finished(), True, "0.9000"),
    (finished(mean=0.6), False, "below the floor"),
    (finished(mean=1.0, scored=1), False, "too few rows"),
    (finished(scored=10, eligible=10), True, "10/10"),
    (finished(status="failed"), False, "ended as failed"),
    ({"status": "completed", "results_summary": {"metrics": {}}}, False, "no scores"),
])
def test_gate_verdict(run, passed, reason):
    ok, message = gate.verdict(run, "answer_correctness", 0.7, 0.95)
    assert ok is passed
    assert reason in message


def test_gate_waits_through_retries(monkeypatch):
    states = iter([{"status": "running"}, {"status": "retrying"}, finished()])
    monkeypatch.setattr(gate, "call", lambda *_: next(states))
    assert gate.wait("id", timeout_s=5, interval_s=0)["status"] == "completed"
