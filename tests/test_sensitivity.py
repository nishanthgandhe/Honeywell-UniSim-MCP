import pytest

from unisimconnect_mcp.session import UniSimError
from .workflow_fakes import make_workflows


def solver_result(timed_out=False):
    return {"timed_out": timed_out, "is_solving": False, "converged": None,
            "messages": ["diagnostic"]}


def test_sweep_reads_each_point_and_restores_input(monkeypatch):
    workflow, state, _ = make_workflows(monkeypatch)
    monkeypatch.setattr(workflow, "_solve", lambda timeout: solver_result())
    result = workflow.sensitivity("FEED", "temperature_C", [20, 40], ["feed"])
    assert [row["outputs"][0]["temperature_C"] for row in result["rows"]] == [20, 40]
    assert state["temperature_C"] == 30
    assert result["completed_points"] == 2
    assert result["input_restored"] and result["outputs_require_resolve"]
    assert result["convergence_verified"] is False


def test_timeout_stops_sweep_and_restores(monkeypatch):
    workflow, state, _ = make_workflows(monkeypatch)
    monkeypatch.setattr(workflow, "_solve", lambda timeout: solver_result(True))
    result = workflow.sensitivity("FEED", "temperature_C", [20, 40], ["FEED"])
    assert len(result["rows"]) == 1 and result["completed_points"] == 0
    assert result["rows"][0]["outputs"] is None
    assert state["temperature_C"] == 30


def test_failed_solve_restores_input(monkeypatch):
    workflow, state, _ = make_workflows(monkeypatch)
    def fail(timeout):
        raise RuntimeError("solver failure")
    monkeypatch.setattr(workflow, "_solve", fail)
    with pytest.raises(UniSimError, match="Original input restored"):
        workflow.sensitivity("FEED", "temperature_C", [40], ["FEED"])
    assert state["temperature_C"] == 30


@pytest.mark.parametrize("values,outputs,timeout", [([], ["FEED"], 60), ([1] * 21, ["FEED"], 60),
                         ([40], [], 60), ([40], ["missing"], 60), ([40], ["FEED"], 0),
                         ([float("inf")], ["FEED"], 60)])
def test_invalid_study_does_not_write(monkeypatch, values, outputs, timeout):
    workflow, state, _ = make_workflows(monkeypatch)
    with pytest.raises(UniSimError):
        workflow.sensitivity("FEED", "temperature_C", values, outputs, timeout)
    assert state["temperature_C"] == 30


def test_deadline_is_seconds_and_solver_is_held(monkeypatch):
    workflow, _, _ = make_workflows(monkeypatch)
    elapsed = [0.0]
    monkeypatch.setattr("unisimconnect_mcp.workflows.time.monotonic", lambda: elapsed[0])
    monkeypatch.setattr("unisimconnect_mcp.workflows.time.sleep", lambda seconds: elapsed.__setitem__(0, elapsed[0] + seconds))
    workflow.session._usd.is_solving = lambda: workflow.session._usd.can_solve
    result = workflow._solve(1)
    assert result["timed_out"] is True
    assert 1 <= result["elapsed_s"] < 1.2
    assert workflow.session._usd.can_solve is False


def test_still_running_solver_prevents_restoration(monkeypatch):
    workflow, state, _ = make_workflows(monkeypatch)
    def stuck(timeout):
        workflow.session._usd.solving = True
        raise RuntimeError("cannot stop")
    monkeypatch.setattr(workflow, "_solve", stuck)
    with pytest.raises(UniSimError, match="restoration failed"):
        workflow.sensitivity("FEED", "temperature_C", [40], ["FEED"])
    assert state["temperature_C"] == 40


def test_read_only_study_and_failed_output_are_safe(monkeypatch):
    workflow, state, _ = make_workflows(monkeypatch, read_only=True)
    with pytest.raises(UniSimError, match="READ_ONLY"):
        workflow.sensitivity("FEED", "temperature_C", [40], ["FEED"])
    assert state["temperature_C"] == 30
    workflow, state, _ = make_workflows(monkeypatch)
    monkeypatch.setattr(workflow, "_solve", lambda timeout: solver_result())
    original_read = workflow.session.get_stream
    workflow.session.get_stream = lambda name: {**original_read(name), "pressure_kPa": -32767.0}
    with pytest.raises(UniSimError, match="Original input restored"):
        workflow.sensitivity("FEED", "temperature_C", [40], ["FEED"])
    assert state["temperature_C"] == 30
