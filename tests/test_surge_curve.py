"""Feature #11 parser, MCP schema, and update failure/rollback tests."""
from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from unisimconnect_mcp import _private_api
from unisimconnect_mcp.config import Settings
from unisimconnect_mcp.server import build_server
from unisimconnect_mcp.session import UniSimSession
from unisimconnect_mcp.surge_curve import parse_table


SPEED_TABLE = "speed_rpm\tflow_m3_h\n5000\t1000\n6000\t1200\n7000\t1400"


def test_excel_and_csv_units_and_column_order():
    basis, points = parse_table(SPEED_TABLE)
    assert basis == "speed"
    assert points[0] == {"speed_rpm": 5000, "flow_m3_h": 1000}
    assert parse_table("flow_m3_h,head_m\r\n1200,200\r\n1000,100")[0] == "head"


@pytest.mark.parametrize("table", [
    "", "speed,flow\n1,2\n3,4", "speed_rpm,flow_m3_h\n1,2",
    "speed_rpm,flow_m3_h\n1,2\n1,3", "speed_rpm,flow_m3_h\n1,2\n3,2",
    "speed_rpm,flow_m3_h\n1,2\n3,4\n2,5", "speed_rpm,flow_m3_h\n0,2\n3,4",
    "speed_rpm,flow_m3_h\n1,-2\n3,4", "speed_rpm,flow_m3_h\nNaN,2\n3,4",
    "speed_rpm,flow_m3_h\n1,Infinity\n3,4", "speed_rpm,flow_m3_h\nx,2\n3,4",
    "speed_rpm,flow_m3_h\n1,2,3\n3,4", "speed_rpm,flow_m3_h\n1,\n3,4",
])
def test_bad_tables_rejected(table):
    with pytest.raises(ValueError):
        parse_table(table)


class MemoryCurve:
    COLUMNS = _private_api.SurgeCurve.COLUMNS
    describe = staticmethod(_private_api.SurgeCurve.describe)

    def __init__(self):
        self.state = {
            "basis": "head", "enabled": False, "steady_state_enforce": True,
            "columns": {key: [] for key in self.COLUMNS},
        }
        self.writes = 0
        self.fail = None

    def read(self):
        return deepcopy(self.state)

    def replace(self, state):
        self.writes += 1
        self.state = deepcopy(state)
        if self.fail == "write" and self.writes == 1:
            raise RuntimeError("injected SDK failure")
        if self.fail == "readback" and self.writes == 1:
            self.state["columns"]["flow_m3_h"][0] = 123
        if self.fail == "rollback":
            raise RuntimeError("injected persistent failure")


@pytest.fixture
def curve_session():
    session = UniSimSession(Settings())
    curve = MemoryCurve()
    session._usd = SimpleNamespace(
        solve_hold=lambda: None,
        simcase=SimpleNamespace(integrator=SimpleNamespace(is_integrating=lambda: False)),
    )
    session._case_path = "in-memory.usc"
    session._surge_curve = lambda name: ("K-100", curve)
    yield session, curve
    session._executor.shutdown(wait=True)


@pytest.mark.anyio
async def test_tools_replace_read_and_preserve_flags(curve_session):
    session, curve = curve_session
    server = build_server(session)
    result = await server.call_tool("set_surge_curve", {"name": "k-100", "table": SPEED_TABLE})
    data = result.structured_content
    assert data["verified"] is True
    assert data["saved"] is False
    assert data["enabled"] is False
    assert data["steady_state_enforce"] is True
    assert data["point_count"] == 3
    assert data["points"][0] == {"speed_rpm": 5000, "flow_m3_h": 1000, "head_m": None, "pressure_ratio": None}
    result = await server.call_tool("get_surge_curve", {"name": "K-100"})
    assert result.structured_content["points"] == data["points"]
    session.set_surge_curve("K-100", "head_m,flow_m3_h\n100,1000\n200,1200", True)
    assert curve.state["basis"] == "head"
    assert len(curve.state["columns"]["head_m"]) == 2
    assert curve.state["enabled"] is True


@pytest.mark.parametrize("failure", ["write", "readback"])
def test_failed_update_restores_and_verifies_original(curve_session, failure):
    session, curve = curve_session
    before = curve.read()
    curve.fail = failure
    with pytest.raises(ToolError, match="Original curve restored and verified"):
        session.set_surge_curve("K-100", SPEED_TABLE, True)
    assert curve.read() == before


def test_failed_restore_reports_partial_case(curve_session):
    session, curve = curve_session
    curve.fail = "rollback"
    with pytest.raises(ToolError, match="close and reopen it without saving"):
        session.set_surge_curve("K-100", SPEED_TABLE)


def test_invalid_input_and_running_integrator_do_not_write(curve_session):
    session, curve = curve_session
    with pytest.raises(ToolError, match="Headers"):
        session.set_surge_curve("K-100", "bad")
    session.usd.simcase.integrator.is_integrating = lambda: True
    with pytest.raises(ToolError, match="Stop the dynamic integrator"):
        session.set_surge_curve("K-100", SPEED_TABLE)
    assert curve.writes == 0


def test_read_only_prevents_updates(curve_session):
    session, curve = curve_session
    session.settings = Settings(read_only=True)
    with pytest.raises(ToolError, match="UNISIM_MCP_READ_ONLY"):
        session.set_surge_curve("K-100", SPEED_TABLE)
    assert session.get_surge_curve("K-100")["point_count"] == 0
    assert curve.writes == 0


@pytest.mark.sdk
def test_requires_open_case_and_rejects_noncompressor():
    session = UniSimSession(Settings())
    try:
        with pytest.raises(ToolError, match="open_case"):
            session.get_surge_curve("K-100")
        session._get_unit_op = lambda name: SimpleNamespace(optype="ColumnOp")
        with pytest.raises(ToolError, match="not a compressor"):
            session.get_surge_curve("REGENERATOR")
    finally:
        session._executor.shutdown(wait=True)
