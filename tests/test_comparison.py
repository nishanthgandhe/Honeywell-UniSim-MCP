import pytest

from unisimconnect_mcp.session import UniSimError
from .workflow_fakes import make_workflows


def test_snapshot_is_immutable_and_compare_reports_delta(monkeypatch):
    workflow, state, _ = make_workflows(monkeypatch)
    captured = workflow.capture("baseline", ["feed"])
    captured["streams"][0]["temperature_C"] = 999
    state["temperature_C"] = 40
    workflow.session._case_path = "other.usc"
    workflow.capture("candidate", ["FEED"])
    result = workflow.compare("baseline", "candidate")
    assert result["changes"] == [{"name": "FEED", "field": "temperature_C",
                                  "baseline": 30, "candidate": 40, "delta": 10}]
    assert result["baseline"]["case_path"] == "test.usc"
    assert result["candidate"]["case_path"] == "other.usc"
    workflow.session._usd = None
    assert workflow.compare("baseline", "baseline")["matches"] is True
    assert workflow.compare("baseline", "candidate", abs_tolerance=11)["matches"] is True


def test_inventory_counts_and_component_changes(monkeypatch):
    workflow, state, _ = make_workflows(monkeypatch)
    workflow.capture("a", ["FEED"])
    original = workflow.session.list_objects
    workflow.session.list_objects = lambda kind: original(kind) + ([{"name": "COOLER", "type": "Cooler"}] * 2 if kind == "all" else [])
    read = workflow.session.get_stream
    workflow.session.get_stream = lambda name: {**read(name), "composition_mole_fraction": {"Ethane": 1.0}}
    workflow.capture("b", ["FEED"])
    result = workflow.compare("a", "b")
    assert result["added_objects"] == [{"name": "COOLER", "type": "Cooler", "count": 2}]
    assert {item["field"] for item in result["changes"]} == {"composition_mole_fraction.Ethane", "composition_mole_fraction.Methane"}
    assert workflow.compare("b", "a")["removed_objects"] == result["added_objects"]


def test_snapshot_limits_missing_data_and_labels(monkeypatch):
    workflow, state, _ = make_workflows(monkeypatch)
    for label, names in [("", ["FEED"]), ("x", []), ("x", ["missing"])]:
        with pytest.raises(UniSimError):
            workflow.capture(label, names)
    for index in range(10):
        workflow.capture(str(index), ["FEED"])
    with pytest.raises(UniSimError, match="At most 10"):
        workflow.capture("eleventh", ["FEED"])
    with pytest.raises(UniSimError, match="exists"):
        workflow.capture("0", ["FEED"])
    workflow.capture("0", ["FEED"], replace=True)
    state["temperature_C"] = -32767
    with pytest.raises(UniSimError, match="unavailable"):
        workflow.capture("0", ["FEED"], replace=True)
    assert workflow.snapshots["0"]["streams"][0]["temperature_C"] == 30
    with pytest.raises(UniSimError, match="Capture both"):
        workflow.compare("missing", "0")
    with pytest.raises(UniSimError, match="non-negative"):
        workflow.compare("0", "1", -1)


def test_selection_differences_are_not_inventory_changes(monkeypatch):
    workflow, _, _ = make_workflows(monkeypatch)
    workflow.session.list_objects = lambda kind: [
        {"name": "FEED", "type": "ProcessStream"}, {"name": "PRODUCT", "type": "ProcessStream"}]
    workflow.capture("a", ["FEED"])
    workflow.capture("b", ["FEED", "PRODUCT"])
    result = workflow.compare("a", "b")
    assert result["streams_only_in_candidate_snapshot"] == ["PRODUCT"]
    assert result["added_objects"] == [] and result["removed_objects"] == []
    assert result["matches"] is False
