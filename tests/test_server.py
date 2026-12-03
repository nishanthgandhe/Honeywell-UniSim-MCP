"""Tool wiring tests against a fake UniSim instance (no UniSim install needed)."""

from __future__ import annotations

import sys

import pytest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.server.mcpserver.exceptions import ToolError

from unisimconnect_mcp.config import Settings
from unisimconnect_mcp.server import build_server
from unisimconnect_mcp.session import UniSimSession

pytestmark = pytest.mark.anyio


class FakeStream:
    temperature, pressure, vapour_fraction = 25.0, 101.3, 1.0
    molar_flow, mass_flow = 0.5, 10.0
    component_names = ["Methane", "Ethane"]
    components_molar_fraction = [0.9, 0.1]


class FakeUnitOp:
    def __init__(self, name, optype, settings):
        self.name = name
        self.optype = optype
        self._settings = settings

    def make_typed_op(self):
        return self

    def __getattr__(self, name):
        if name in self._settings:
            return self._settings[name]
        raise AttributeError(name)

    def get_value(self, setting_name):
        return self._settings[setting_name]


class FakeUsd:
    def __init__(self):
        self.held = False
        self._unit_ops = {
            "COLUMN": FakeUnitOp("COLUMN", "Column", {"Number of Trays": 22, "Condenser Type": "Total"}),
        }
        self.simcase = type(
            "SimCase",
            (),
            {"flowsheet": type("Flowsheet", (), {"find_objects": lambda self, kind: list(self._unit_ops.values())})()},
        )()
        self.simcase.flowsheet._unit_ops = self._unit_ops

    def solve_hold(self):
        self.held = True

    def get_stream(self, name):
        return FakeStream() if name == "FEED" else None


class FakeSession(UniSimSession):
    def _launch(self, case_path):
        return FakeUsd()


@pytest.fixture
def case_file(tmp_path):
    path = tmp_path / "case.usc"
    path.write_bytes(b"")
    return path


@pytest.fixture
def server():
    return build_server(FakeSession(Settings()))


async def test_tools_registered(server):
    names = {tool.name for tool in await server.list_tools()}
    assert names == {
        "get_status",
        "list_cases",
        "open_case",
        "close_case",
        "list_objects",
        "find_objects",
        "check_object_names",
        "get_stream",
        "get_process_summary",
        "solve",
        "set_stream_conditions",
        "run_sensitivity_study",
        "capture_process_snapshot",
        "compare_process_snapshots",
        "check_unit_op_setting",
        "inspect_unit_op",
        "diagnose_heat_exchanger",
        "get_surge_curve",
        "set_surge_curve",
    }


async def test_workflow_tools_through_mcp(monkeypatch):
    from .workflow_fakes import make_workflows
    from unisimconnect_mcp.workflows import StreamWorkflows

    fake, state, _ = make_workflows(monkeypatch)
    server = build_server(fake.session)
    monkeypatch.setattr(StreamWorkflows, "_solve", lambda self, timeout: {
        "timed_out": False, "is_solving": False, "converged": None, "messages": [],
    })
    try:
        baseline = await server.call_tool("capture_process_snapshot", {"label": "a", "stream_names": ["FEED"]})
        assert not baseline.is_error
        updated = await server.call_tool("set_stream_conditions", {"name": "FEED", "conditions": {"temperature_C": 40}})
        assert updated.structured_content["verified"] is True
        assert state["temperature_C"] == 40
        await server.call_tool("capture_process_snapshot", {"label": "b", "stream_names": ["FEED"]})
        comparison = await server.call_tool("compare_process_snapshots", {"baseline": "a", "candidate": "b"})
        assert comparison.structured_content["changes"][0]["delta"] == 10
        study = await server.call_tool("run_sensitivity_study", {
            "name": "FEED", "field": "temperature_C", "values": [20, 30], "output_streams": ["FEED"],
        })
        assert study.structured_content["completed_points"] == 2
        assert state["temperature_C"] == 40
        with pytest.raises(ToolError):
            await server.call_tool("set_stream_conditions", {"name": "FEED", "conditions": {"pressure_kPa": True}})
        tools = {tool.name: tool for tool in await server.list_tools()}
        assert tools["capture_process_snapshot"].annotations.read_only_hint is True
        assert tools["compare_process_snapshots"].annotations.read_only_hint is True
        assert tools["set_stream_conditions"].annotations is None
        assert tools["run_sensitivity_study"].annotations is None
    finally:
        fake.session.close()


async def test_get_stream_requires_open_case(server):
    with pytest.raises(ToolError, match="open_case"):
        await server.call_tool("get_stream", {"name": "FEED"})


@pytest.mark.sdk
async def test_check_unit_op_setting(server, case_file):
    await server.call_tool("open_case", {"case_path": str(case_file)})
    result = await server.call_tool(
        "check_unit_op_setting",
        {"name": "COLUMN", "setting_name": "Number of Trays", "expected_value": 22},
    )
    assert not result.is_error
    assert result.structured_content["matches"] is True
    assert result.structured_content["actual"] == 22


@pytest.mark.sdk
async def test_check_unit_op_setting_accepts_sdk_aliases(case_file):
    session = FakeSession(Settings())
    server = build_server(session)
    await server.call_tool("open_case", {"case_path": str(case_file)})
    session._usd._unit_ops["COLUMN"] = FakeUnitOp(
        "COLUMN",
        "Column",
        {"NumberOfTheoreticalTrays": 22, "Condenser Type": "Total"},
    )
    result = await server.call_tool(
        "check_unit_op_setting",
        {"name": "COLUMN", "setting_name": "Number of Trays", "expected_value": 22},
    )
    assert not result.is_error
    assert result.structured_content["matches"] is True
    assert result.structured_content["actual"] == 22


@pytest.mark.sdk
async def test_check_unit_op_setting_honors_mutating_make_typed_op(case_file):
    class TypedColumnOp:
        def __init__(self, value):
            self.NumberOfTheoreticalTrays = value

    class ConversionAwareUnitOp(FakeUnitOp):
        def __init__(self, name, optype, settings):
            super().__init__(name, optype, settings)
            self.op = self

        def make_typed_op(self):
            self.op = TypedColumnOp(self._settings["NumberOfTheoreticalTrays"])
            return self.op

    session = FakeSession(Settings())
    server = build_server(session)
    await server.call_tool("open_case", {"case_path": str(case_file)})
    session._usd._unit_ops["COLUMN"] = ConversionAwareUnitOp(
        "COLUMN",
        "Column",
        {"NumberOfTheoreticalTrays": 33, "Condenser Type": "Total"},
    )

    result = await server.call_tool(
        "check_unit_op_setting",
        {"name": "COLUMN", "setting_name": "Number of Trays", "expected_value": 33},
    )
    assert not result.is_error
    assert result.structured_content["matches"] is True
    assert result.structured_content["actual"] == 33


@pytest.mark.sdk
async def test_setting_uses_public_wrapper_for_flowsheet_interface(case_file, monkeypatch):
    from unisimconnect import usdops

    session = FakeSession(Settings())
    server = build_server(session)
    await server.call_tool("open_case", {"case_path": str(case_file)})

    class InterfaceUnitOp:
        name = "REGENERATOR"
        optype = "ColumnOp"

        def make_typed_op(self):
            pytest.fail("find_objects returns IUsdOperation, which cannot be converted")

    class PublicColumn:
        usd_type = "ColumnOpObject"
        CondenserType = "Total"

        @property
        def AzeoCondenserType(self):
            pytest.fail("Exact CondenserType must take precedence over partial matches")

        def __init__(self, simcase, name):
            assert simcase is session._usd.simcase
            assert name == "REGENERATOR"

        @property
        def NumberOfTheoreticalTrays(self):
            return 22.0

        def get_value(self, name):
            # Like the SDK, get_value takes a variable name, not a UI label.
            if name == "NumberOfTheoreticalTrays":
                return self.NumberOfTheoreticalTrays
            return -32767.0

    monkeypatch.setattr(usdops, "UsdColumnOp", PublicColumn)
    session._usd._unit_ops["REGENERATOR"] = InterfaceUnitOp()
    for setting_name, expected, tolerance, matches in [
        ("Number of Trays", 22, None, True),
        ("NumberOfTheoreticalTrays", 23, None, False),
        ("number_of_trays", 22.05, 0.1, True),
        ("Number of Trays", 22.2, 0.1, False),
    ]:
        result = await server.call_tool(
            "check_unit_op_setting",
            {"name": "regenerator", "setting_name": setting_name,
             "expected_value": expected, "tolerance": tolerance},
        )
        assert not result.is_error
        assert result.structured_content["actual"] == 22.0
        assert result.structured_content["matches"] is matches

    result = await server.call_tool("inspect_unit_op", {"name": "REGENERATOR"})
    assert result.structured_content["raw_object_type"] == "InterfaceUnitOp"
    assert result.structured_content["typed_object_type"] == "PublicColumn"
    assert "NumberOfTheoreticalTrays" in result.structured_content["candidate_names"]

    result = await server.call_tool(
        "check_unit_op_setting",
        {"name": "REGENERATOR", "setting_name": "Condenser Type", "expected_value": "Total"},
    )
    assert result.structured_content["matches"] is True

    with pytest.raises(ToolError, match="Could not read setting 'Missing Setting'"):
        await server.call_tool(
            "check_unit_op_setting",
            {"name": "REGENERATOR", "setting_name": "Missing Setting", "expected_value": -32767},
        )


@pytest.mark.sdk
async def test_setting_unwraps_task_after_in_place_conversion(case_file):
    class Task:
        Result = 22.0

    class TypedOperation:
        NumberOfTheoreticalTrays = Task()

    class GenericOperation(FakeUnitOp):
        def make_typed_op(self):
            self.op = TypedOperation()
            # SDK make_typed_op mutates .op and returns None.

    session = FakeSession(Settings())
    server = build_server(session)
    await server.call_tool("open_case", {"case_path": str(case_file)})
    session._usd._unit_ops["COLUMN"] = GenericOperation("COLUMN", "Column", {})
    result = await server.call_tool(
        "check_unit_op_setting",
        {"name": "COLUMN", "setting_name": "Number of Trays", "expected_value": 22},
    )
    assert result.structured_content["actual"] == 22.0
    assert result.structured_content["matches"] is True


async def test_check_unit_op_setting_requires_case(server):
    with pytest.raises(ToolError, match="open_case"):
        await server.call_tool(
            "check_unit_op_setting",
            {"name": "REGENERATOR", "setting_name": "Number of Trays", "expected_value": 22},
        )


async def test_status_tracks_session_start(server, case_file):
    result = await server.call_tool("get_status", {})
    assert result.structured_content["application_running"] is False
    assert result.structured_content["case_path"] is None
    await server.call_tool("open_case", {"case_path": str(case_file)})
    result = await server.call_tool("get_status", {})
    assert result.structured_content["application_running"] is True
    assert result.structured_content["case_path"] == str(case_file)


@pytest.mark.sdk
async def test_inspect_unit_op_reports_typed_details(case_file):
    session = FakeSession(Settings())
    server = build_server(session)
    await server.call_tool("open_case", {"case_path": str(case_file)})
    session._usd._unit_ops["COLUMN"] = FakeUnitOp(
        "COLUMN",
        "Column",
        {"NumberOfTheoreticalTrays": 22, "Condenser Type": "Total"},
    )

    result = await server.call_tool("inspect_unit_op", {"name": "COLUMN"})
    assert not result.is_error
    payload = result.structured_content
    assert payload["name"] == "COLUMN"
    assert payload["type"] == "Column"
    assert "NumberOfTheoreticalTrays" in payload["candidate_names"]
    assert payload["typed_object_type"] in {"FakeUnitOp", "Column"}


@pytest.mark.sdk
async def test_check_unit_op_setting_missing_setting_is_error(case_file):
    session = FakeSession(Settings())
    server = build_server(session)
    await server.call_tool("open_case", {"case_path": str(case_file)})

    with pytest.raises(ToolError, match="Could not read setting 'Missing Setting'"):
        await server.call_tool(
            "check_unit_op_setting",
            {"name": "COLUMN", "setting_name": "Missing Setting", "expected_value": 0},
        )


async def test_open_case_then_get_stream(server, case_file):
    result = await server.call_tool("open_case", {"case_path": str(case_file)})
    assert not result.is_error

    result = await server.call_tool("get_stream", {"name": "FEED"})
    assert not result.is_error
    data = result.structured_content
    assert data["temperature_C"] == 25.0
    assert data["composition_mole_fraction"] == {"Methane": 0.9, "Ethane": 0.1}


async def test_open_case_rejects_unknown_relative_path(server):
    with pytest.raises(ToolError, match="list_cases"):
        await server.call_tool("open_case", {"case_path": "case.usc"})


async def test_list_cases_then_open_by_relative_path(case_file):
    server = build_server(FakeSession(Settings(case_dirs=(case_file.parent,))))
    result = await server.call_tool("list_cases", {})
    assert [c["name"] for c in result.structured_content["cases"]] == ["case.usc"]

    result = await server.call_tool("open_case", {"case_path": "case.usc"})
    assert str(case_file) in result.content[0].text


@pytest.mark.sdk
async def test_sdk_exceptions_become_tool_errors(case_file):
    session = FakeSession(Settings())
    server = build_server(session)
    await server.call_tool("open_case", {"case_path": str(case_file)})
    # Remove the simcase to mimic the real SDK failure mode where list_objects
    # cannot access the flowsheet data structure.
    session._usd.simcase = None
    with pytest.raises(ToolError, match="AttributeError"):
        await server.call_tool("list_objects", {})


async def test_stdio_handshake():
    """Start the real entry point and list tools over stdio; catches stray stdout writes."""
    params = StdioServerParameters(command=sys.executable, args=["-m", "unisimconnect_mcp"])
    async with stdio_client(params) as (read, write), ClientSession(read, write) as client:
        await client.initialize()
        tools = await client.list_tools()
    assert "open_case" in {tool.name for tool in tools.tools}


@pytest.mark.sdk
async def test_check_names_requires_case(server):
    with pytest.raises(ToolError, match="open_case"):
        await server.call_tool("check_object_names", {})


@pytest.mark.parametrize("pattern", ["", "  ", "x" * 257])
async def test_check_names_invalid_pattern(server, pattern):
    with pytest.raises(ToolError, match="pattern must"):
        await server.call_tool("check_object_names", {"pattern": pattern})


async def test_check_names_duplicate_policy_and_kind(case_file, monkeypatch):
    session = FakeSession(Settings())
    server = build_server(session)
    try:
        await server.call_tool("open_case", {"case_path": str(case_file)})
        inventory = {
            "material_streams": [{"name": "Feed", "type": "ProcessStream"}],
            "energy_streams": [{"name": "FEED", "type": "EnergyStream"}],
            "unit_ops": [{"name": "Feed", "type": "ColumnOp"}],
        }
        def list_objects(kind):
            if kind == "all":
                return [obj for group in inventory.values() for obj in group]
            if kind not in inventory:
                raise ToolError("Invalid kind")
            return list(inventory[kind])
        monkeypatch.setattr(session, "list_objects", list_objects)
        session._usd.solve_hold = lambda: pytest.fail("Name checks must not change solver state")
        result = await server.call_tool("check_object_names", {})
        data = result.structured_content
        assert data["checked_count"] == 2
        assert data["duplicate_group_count"] == 1
        assert data["duplicate_groups"][0]["objects"] == [inventory["energy_streams"][0], inventory["material_streams"][0]]
        assert data["pattern_checked"] is False
        assert data["passes"] is False
        result = await server.call_tool("check_object_names", {"case_sensitive": True})
        assert result.structured_content["passes"] is True
        result = await server.call_tool("check_object_names", {"kind": "all", "case_sensitive": True})
        assert result.structured_content["duplicate_groups"][0]["count"] == 2
        for kind in inventory:
            result = await server.call_tool("check_object_names", {"kind": kind})
            assert result.structured_content["passes"] is True
            assert result.structured_content["checked_count"] == 1
        tools = {tool.name: tool for tool in await server.list_tools()}
        assert tools["check_object_names"].annotations.read_only_hint is True
    finally:
        session.close()


async def test_check_names_pattern_whitespace_and_empty(case_file, monkeypatch):
    session = FakeSession(Settings())
    server = build_server(session)
    try:
        await server.call_tool("open_case", {"case_path": str(case_file)})
        names = ["S-001", "s-002", "S-abc", "S-001-extra", " S-003 ", "", "   "]
        objects = [{"name": name, "type": "ProcessStream"} for name in names]
        monkeypatch.setattr(session, "list_objects", lambda kind: list(objects))
        result = await server.call_tool("check_object_names", {
            "kind": "material_streams", "pattern": "S-[0-9][0-9][0-9]",
        })
        data = result.structured_content
        assert data["checked_count"] == 7
        assert data["violation_count"] == 5
        assert data["duplicate_group_count"] == 0
        violations = {obj["name"]: obj["reasons"] for obj in data["violations"]}
        assert "S-001" not in violations and "s-002" not in violations
        assert violations["S-abc"] == ["pattern_mismatch"]
        assert violations[" S-003 "] == ["surrounding_whitespace", "pattern_mismatch"]
        assert "blank_name" in violations[""] and "blank_name" in violations["   "]
        strict = await server.call_tool("check_object_names", {
            "kind": "material_streams", "pattern": "S-*", "case_sensitive": True,
        })
        assert "s-002" in {obj["name"] for obj in strict.structured_content["violations"]}
        monkeypatch.setattr(session, "list_objects", lambda kind: [])
        empty = await server.call_tool("check_object_names", {})
        assert empty.structured_content["checked_count"] == 0
        assert empty.structured_content["passes"] is True
        def fail_inventory(kind):
            raise RuntimeError("Inventory unavailable")
        monkeypatch.setattr(session, "list_objects", fail_inventory)
        with pytest.raises(ToolError, match="Inventory unavailable"):
            await server.call_tool("check_object_names", {})
    finally:
        session.close()


@pytest.mark.sdk
async def test_find_objects_requires_case(server):
    with pytest.raises(ToolError, match="open_case"):
        await server.call_tool("find_objects", {"query": "feed"})


@pytest.mark.sdk
async def test_find_objects_filters_and_preserves_names(case_file):
    session = FakeSession(Settings())
    server = build_server(session)
    try:
        await server.call_tool("open_case", {"case_path": str(case_file)})
        from unisimconnect.usdapi.unisimdesignapi import ObjectTypeFilterEnum as F
        objects = {
            F.MaterialStreams: [FakeUnitOp("FEED GAS", "MaterialStream", {}),
                                FakeUnitOp("Feed", "MaterialStream", {})],
            F.UnitOps: [FakeUnitOp("FEED COOLER", "Cooler", {})],
            F.EnergyStreams: [FakeUnitOp("Q-FEED", "EnergyStream", {})],
        }
        session._usd.simcase.flowsheet.find_objects = lambda kind: (
            [obj for group in objects.values() for obj in group] if kind == F.All else objects[kind])
        result = await server.call_tool("find_objects", {"query": " feed "})
        data = result.structured_content
        assert data["match_count"] == 4
        assert data["scope"] == "main_flowsheet"
        assert [obj["name"] for obj in data["matches"]] == ["Feed", "FEED COOLER", "FEED GAS", "Q-FEED"]
        for kind, count in [("material_streams", 2), ("unit_ops", 1), ("energy_streams", 1)]:
            result = await server.call_tool("find_objects", {"query": "feed", "kind": kind})
            assert result.structured_content["match_count"] == count
        result = await server.call_tool("find_objects", {"query": "fEEd", "exact": True})
        assert result.structured_content["matches"] == [{"name": "Feed", "type": "MaterialStream"}]
        for query in ["missing", "feed*", ".*"]:
            result = await server.call_tool("find_objects", {"query": query})
            assert result.structured_content["matches"] == []
        with pytest.raises(ToolError, match="non-whitespace"):
            await server.call_tool("find_objects", {"query": "  "})
        tools = {tool.name: tool for tool in await server.list_tools()}
        assert tools["find_objects"].annotations.read_only_hint is True
    finally:
        session.close()


async def test_process_summary_requires_case(server):
    with pytest.raises(ToolError, match="open_case"):
        await server.call_tool("get_process_summary", {})


@pytest.mark.parametrize("limit", [0, 101, -1])
async def test_process_summary_rejects_invalid_limit(server, limit):
    with pytest.raises(ToolError, match="between 1 and 100"):
        await server.call_tool("get_process_summary", {"max_streams": limit})


@pytest.mark.parametrize("mode", ["normal", "missing_stream", "missing_value", "missing_messages", "running", "empty"])
async def test_process_summary_data_coverage(case_file, monkeypatch, mode):
    session = FakeSession(Settings())
    server = build_server(session)
    try:
        await server.call_tool("open_case", {"case_path": str(case_file)})
        session._usd.is_solving = lambda: mode == "running"
        inventories = {
            "material_streams": [{"name": "FEED", "type": "ProcessStream"},
                                 {"name": "BROKEN", "type": "ProcessStream"}],
            "energy_streams": [{"name": "Q", "type": "EnergyStream"}],
            "unit_ops": [{"name": "COLUMN", "type": "ColumnOp"}],
        }
        if mode == "empty":
            inventories = {kind: [] for kind in inventories}
        monkeypatch.setattr(session, "list_objects", lambda kind: inventories[kind])
        def read_stream(name):
            if mode == "missing_stream" and name == "BROKEN":
                raise RuntimeError("Unreadable stream")
            return {"name": name, "temperature_C": -20.0,
                    "pressure_kPa": -32767.0 if mode == "missing_value" else 101.3,
                    "composition_mole_fraction": {"Methane": float("nan") if mode == "missing_value" else 1.0}}
        monkeypatch.setattr(session, "get_stream", read_stream)
        def messages():
            if mode == "missing_messages":
                raise RuntimeError("Diagnostics unavailable")
            return ["example diagnostic"]
        monkeypatch.setattr(session, "status_messages", messages)
        session._usd.solve_hold = lambda: pytest.fail("Summary must not hold or run the solver")
        result = await server.call_tool("get_process_summary", {})
        assert not result.is_error
        data = result.structured_content
        assert data["solver"]["converged"] is None
        assert data["complete"] is (mode in {"normal", "empty"})
        assert data["counts"]["material_streams"] == (0 if mode == "empty" else 2)
        assert data["streams_omitted_by_limit"] == 0
        if mode == "normal":
            assert [stream["name"] for stream in data["streams"]] == ["BROKEN", "FEED"]
            assert data["streams"][0]["temperature_C"] == -20
            assert data["unit_operations"] == inventories["unit_ops"]
            limited = await server.call_tool("get_process_summary", {"max_streams": 1})
            assert limited.structured_content["streams_omitted_by_limit"] == 1
            assert limited.structured_content["complete"] is False
            assert len(limited.structured_content["streams"]) == 1
        if mode == "missing_stream":
            assert len(data["streams"]) == 1
            assert data["issues"][0]["stream"] == "BROKEN"
        if mode == "missing_value":
            assert data["streams"][0]["pressure_kPa"] is None
            assert data["streams"][0]["composition_mole_fraction"]["Methane"] is None
        if mode == "missing_messages":
            assert data["solver"]["messages"] is None
        tools = {tool.name: tool for tool in await server.list_tools()}
        assert tools["get_process_summary"].annotations.read_only_hint is True
    finally:
        session.close()
