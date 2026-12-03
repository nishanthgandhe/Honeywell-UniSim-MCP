import pytest

from unisimconnect_mcp.session import UniSimError
from .workflow_fakes import make_workflows


def test_update_multiple_conditions_and_canonical_name(monkeypatch):
    workflow, state, _ = make_workflows(monkeypatch)
    result = workflow.set_conditions("feed", {"temperature_C": -20, "pressure_kPa": 250})
    assert result["name"] == "FEED"
    assert result["before"] == {"temperature_C": 30, "pressure_kPa": 100}
    assert result["after"] == {"temperature_C": -20, "pressure_kPa": 250}
    assert state["molar_flow_kgmole_h"] == 10
    assert result["saved"] is False and result["solved"] is False


@pytest.mark.parametrize("conditions", [{}, {"bad": 1}, {"temperature_C": -273.15},
                         {"pressure_kPa": 0}, {"molar_flow_kgmole_h": -1},
                         {"temperature_C": float("nan")}, {"pressure_kPa": True}])
def test_invalid_changes_never_write(monkeypatch, conditions):
    workflow, state, _ = make_workflows(monkeypatch)
    before = dict(state)
    with pytest.raises(UniSimError):
        workflow.set_conditions("FEED", conditions)
    assert state == before


@pytest.mark.parametrize("blocked", ["read_only", "calculated", "integrating", "solving", "missing"])
def test_write_preconditions(monkeypatch, blocked):
    workflow, state, controls = make_workflows(monkeypatch, read_only=blocked == "read_only")
    if blocked == "calculated":
        controls["editable"] = False
    if blocked == "integrating":
        workflow.session._usd.simcase.integrator.is_integrating = lambda: True
    if blocked == "solving":
        workflow.session._usd.solving = True
    with pytest.raises(UniSimError):
        workflow.set_conditions("missing" if blocked == "missing" else "FEED", {"temperature_C": 40})
    assert state["temperature_C"] == 30


def test_partial_write_restores_all_original_specs(monkeypatch):
    workflow, state, controls = make_workflows(monkeypatch)
    before = dict(state)
    controls["fail_field"] = "pressure_kPa"
    with pytest.raises(UniSimError, match="restored and verified"):
        workflow.set_conditions("FEED", {"temperature_C": 40, "pressure_kPa": 250})
    assert state == before


def test_restore_failure_is_explicit(monkeypatch):
    workflow, _, controls = make_workflows(monkeypatch)
    controls.update(fail_field="temperature_C", fail_restore=True)
    with pytest.raises(UniSimError, match="Close and reopen"):
        workflow.set_conditions("FEED", {"temperature_C": 40})
