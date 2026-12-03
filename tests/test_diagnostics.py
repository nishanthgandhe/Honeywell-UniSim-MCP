"""Feature #16 thermal findings, incomplete evidence and read-only behavior."""

from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from unisimconnect_mcp import _private_api
from unisimconnect_mcp.config import Settings
from unisimconnect_mcp.server import build_server
from unisimconnect_mcp.session import UniSimSession


class FakeExchanger:
    PORTS = _private_api.HeatExchanger.PORTS

    def __init__(self):
        self.connections = dict(zip(self.PORTS, ["COLD FEED", "COLD PRODUCT", "HOT FEED", "HOT PRODUCT"]))
        # A valid countercurrent example: cold outlet exceeds hot outlet,
        # while both terminal approaches and the reported minimum are positive.
        self.values = {
            ("TubeInletTemperature", "C"): 20.0,
            ("TubeOutletTemperature", "C"): 110.0,
            ("ShellInletTemperature", "C"): 150.0,
            ("ShellOutletTemperature", "C"): 80.0,
            ("Duty", "kW"): 1500.0,
            ("MinimumApproach", "K"): 40.0,
            ("LMTDSteadyState", "K"): 49.326,
            ("ConvergenceStatus", ""): 2.0,
            ("CheckEndPointTemperatureCross", ""): 1.0,
        }

    def connection(self, port):
        value = self.connections[port]
        if isinstance(value, Exception):
            raise value
        return value

    def read(self, property_name, unit):
        value = self.values[property_name, unit]  # Wrong units fail the test.
        if isinstance(value, Exception):
            raise value
        return value


@pytest.fixture
def diagnostic_session(monkeypatch):
    session = UniSimSession(Settings(read_only=True))
    exchanger = FakeExchanger()
    activity = {"solver": False, "integrator": False}
    inventory = [{"name": "E-100", "type": "HeatExch"}]

    def mutation(*args, **kwargs):
        pytest.fail("Diagnostics must not mutate, solve, hold, close or save the case")

    session._usd = SimpleNamespace(
        is_solving=lambda: activity["solver"], solve=mutation, solve_hold=mutation,
        quit=mutation, simcase=SimpleNamespace(
            integrator=SimpleNamespace(is_integrating=lambda: activity["integrator"]),
            close=mutation, save=mutation,
        ),
    )
    session._case_path = "sample.usc"
    monkeypatch.setattr(session, "list_objects", lambda kind: deepcopy(inventory))
    monkeypatch.setattr(session, "status_messages", lambda: ["Warning: P-100 pump message"])

    def adapter(simcase, name):
        assert name == "E-100"
        return exchanger

    monkeypatch.setattr(_private_api, "HeatExchanger", adapter)
    yield session, exchanger, activity, inventory
    session._executor.shutdown(wait=True)


@pytest.mark.anyio
async def test_mcp_read_only_units_and_countercurrent_outlets(diagnostic_session):
    session, exchanger, _, _ = diagnostic_session
    before = deepcopy(exchanger.values)
    server = build_server(session)
    result = await server.call_tool("diagnose_heat_exchanger", {"name": "e-100"})
    data = result.structured_content
    assert not result.is_error
    assert data["name"] == "E-100" and data["data_complete"]
    assert data["assessment"] == "no_issues_detected"
    assert data["observations"]["duty_kW"] == 1500
    assert data["observations"]["minimum_approach_K"] == 40
    assert data["observations"]["endpoint_cross_check_enabled"] is True
    assert data["findings"] == []  # Neither the flag nor outlet ordering is an error.
    assert data["solver"]["converged"] is None
    assert data["solver"]["messages_scope"] == "application"
    assert data["solver"]["messages"] == ["Warning: P-100 pump message"]
    assert data["connections"]["tube_inlet"] == "COLD FEED"
    assert exchanger.values == before
    tools = {tool.name: tool for tool in await server.list_tools()}
    assert tools["diagnose_heat_exchanger"].annotations.read_only_hint is True


@pytest.mark.parametrize("approach,margin,code", [
    (-0.1, None, "reported_temperature_cross"),
    (0, None, "zero_minimum_approach"),
    (-1e-8, None, "zero_minimum_approach"),
    (3, 5, "below_requested_approach"),
    (5, 5, None),
    (3, None, None),  # No universal minimum margin is invented.
])
def test_approach_findings_have_evidence(diagnostic_session, approach, margin, code):
    session, exchanger, _, _ = diagnostic_session
    exchanger.values["MinimumApproach", "K"] = approach
    data = session.diagnose_heat_exchanger("E-100", margin)
    assert [finding["code"] for finding in data["findings"]] == ([code] if code else [])
    if code:
        assert data["assessment"] == "issues_detected"
        assert data["findings"][0]["evidence"]["minimum_approach_K"] == approach
        assert data["findings"][0]["suggested_checks"]


@pytest.mark.parametrize("value", [None, -32767.0, float("nan"), float("inf"), float("-inf"), True, "40"])
def test_unavailable_approach_is_not_a_clean_check(diagnostic_session, value):
    session, exchanger, _, _ = diagnostic_session
    exchanger.values["MinimumApproach", "K"] = value
    data = session.diagnose_heat_exchanger("E-100")
    assert data["observations"]["minimum_approach_K"] is None
    assert data["assessment"] == "inconclusive" and not data["data_complete"]
    assert "reported_minimum_approach" not in data["checks_performed"]
    assert any(issue["field"] == "minimum_approach_K" for issue in data["data_issues"])


@pytest.mark.parametrize("mode", ["solver", "integrator", "unknown", "changed"])
def test_active_or_unknown_state_skips_thermal_inference(diagnostic_session, mode, monkeypatch):
    session, exchanger, activity, _ = diagnostic_session
    exchanger.values["MinimumApproach", "K"] = -10
    if mode in {"solver", "integrator"}:
        activity[mode] = True
    elif mode == "unknown":
        activity["solver"] = None
    else:
        original = exchanger.read
        def read(*args):
            activity["solver"] = True
            return original(*args)
        monkeypatch.setattr(exchanger, "read", read)
    data = session.diagnose_heat_exchanger("E-100")
    assert data["assessment"] == "inconclusive"
    assert data["checks_performed"] == []
    assert [f["code"] for f in data["findings"]] == ["simulation_not_confirmed_idle"]


def test_failed_reads_are_partial_evidence_not_disconnections(diagnostic_session, monkeypatch):
    session, exchanger, _, _ = diagnostic_session
    exchanger.values["Duty", "kW"] = RuntimeError("Duty unavailable")
    exchanger.connections["tube_inlet"] = RuntimeError("Connection API failed")
    def fail():
        raise RuntimeError("Messages unavailable")
    monkeypatch.setattr(session, "status_messages", fail)
    data = session.diagnose_heat_exchanger("E-100")
    assert data["assessment"] == "inconclusive"
    assert data["connections"]["tube_inlet"] is None
    assert data["observations"]["duty_kW"] is None
    assert data["solver"]["messages"] is None
    assert data["findings"] == []
    assert {issue["field"] for issue in data["data_issues"]} == {"duty_kW", "connections.tube_inlet", "solver.messages"}


def test_missing_connection_and_invalid_lmtd(diagnostic_session):
    session, exchanger, _, _ = diagnostic_session
    exchanger.connections["shell_outlet"] = None
    exchanger.values["LMTDSteadyState", "K"] = 0
    data = session.diagnose_heat_exchanger("E-100")
    assert not data["data_complete"] and data["assessment"] == "issues_detected"
    assert {f["code"] for f in data["findings"]} == {"missing_connection", "nonpositive_lmtd"}


def test_invalid_temperature_and_negative_duty(diagnostic_session):
    session, exchanger, _, _ = diagnostic_session
    exchanger.values["TubeInletTemperature", "C"] = -274
    exchanger.values["Duty", "kW"] = -1500
    data = session.diagnose_heat_exchanger("E-100")
    assert data["observations"]["tube_inlet_temperature_C"] is None
    assert data["observations"]["duty_kW"] == -1500  # Signed duties are preserved.
    assert data["assessment"] == "inconclusive"


@pytest.mark.anyio
@pytest.mark.parametrize("margin", [-1, True, float("nan"), float("inf"), "5"])
async def test_invalid_margin_rejected_through_mcp(diagnostic_session, margin):
    session, _, _, _ = diagnostic_session
    with pytest.raises(ToolError):
        await build_server(session).call_tool("diagnose_heat_exchanger", {"name": "E-100", "minimum_approach_K": margin})


@pytest.mark.anyio
async def test_target_errors_through_mcp(diagnostic_session):
    session, _, _, inventory = diagnostic_session
    server = build_server(session)
    with pytest.raises(ToolError, match="name must"):
        await server.call_tool("diagnose_heat_exchanger", {"name": " "})
    with pytest.raises(ToolError, match="No main-flowsheet"):
        await server.call_tool("diagnose_heat_exchanger", {"name": "MISSING"})
    inventory.append({"name": "e-100", "type": "HeatExch"})
    with pytest.raises(ToolError, match="ambiguous"):
        await server.call_tool("diagnose_heat_exchanger", {"name": "E-100"})
    inventory.pop()
    inventory[0]["type"] = "CoolerOp"
    with pytest.raises(ToolError, match="not a supported heat exchanger"):
        await server.call_tool("diagnose_heat_exchanger", {"name": "E-100"})
    session._case_path = None
    with pytest.raises(ToolError, match="open_case"):
        await server.call_tool("diagnose_heat_exchanger", {"name": "E-100"})


def test_native_connection_adapter_distinguishes_null_and_failure():
    adapter = object.__new__(_private_api.HeatExchanger)
    adapter.operation = SimpleNamespace(get_TubeSideFeed=lambda: SimpleNamespace(
        get_actual_stream=lambda: SimpleNamespace(Name="FEED")))
    assert adapter.connection("tube_inlet") == "FEED"
    adapter.operation.get_TubeSideFeed = lambda: SimpleNamespace(get_actual_stream=lambda: None)
    assert adapter.connection("tube_inlet") is None
    adapter.operation.get_TubeSideFeed = lambda: SimpleNamespace(get_actual_stream=lambda: SimpleNamespace(Name=""))
    with pytest.raises(ValueError, match="name is unavailable"):
        adapter.connection("tube_inlet")


@pytest.mark.parametrize("raw,expected", [(0.0, False), (1.0, True), (2.0, None), (0.5, None)])
def test_endpoint_cross_flag_is_strict_0_or_1(diagnostic_session, raw, expected):
    # Regression: the endpoint-cross setting must not be truthiness-coerced, and
    # enabling/disabling the check must never itself produce a finding.
    session, exchanger, _, _ = diagnostic_session
    exchanger.values["CheckEndPointTemperatureCross", ""] = raw
    data = session.diagnose_heat_exchanger("E-100")
    assert data["observations"]["endpoint_cross_check_enabled"] is expected
    assert data["findings"] == []
    if expected is None:
        assert data["assessment"] == "inconclusive" and not data["data_complete"]
        assert [i["field"] for i in data["data_issues"]] == ["endpoint_cross_check_enabled"]
    else:
        assert data["assessment"] == "no_issues_detected" and data["data_complete"]
