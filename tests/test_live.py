"""End-to-end tests against a real local UniSim Design. Opt in with UNISIM_MCP_LIVE=1."""

from __future__ import annotations

import os
import shutil
import sys

import pytest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.server.mcpserver.exceptions import ToolError

from unisimconnect_mcp import _private_api
from unisimconnect_mcp.config import Settings
from unisimconnect_mcp.server import build_server
from unisimconnect_mcp.session import UniSimSession

from .conftest import SAMPLES_DIR

pytestmark = [
    pytest.mark.live,
    pytest.mark.anyio,
    pytest.mark.skipif(os.environ.get("UNISIM_MCP_LIVE") != "1", reason="set UNISIM_MCP_LIVE=1"),
]


async def test_stream_conditions_stdio():
    """Separate live test: verified writes, calculated-variable refusal, no save."""
    params = StdioServerParameters(command=sys.executable, args=["-m", "unisimconnect_mcp"])
    async with stdio_client(params) as (read, write), ClientSession(read, write) as client:
        await client.initialize()
        assert not (await client.call_tool("open_case", {"case_path": str(SAMPLES_DIR / "G-1.usc")})).is_error
        original = await client.call_tool("get_stream", {"name": "SOUR GAS"})
        changed = await client.call_tool("set_stream_conditions", {
            "name": "sour gas", "conditions": {"temperature_C": 32, "pressure_kPa": 6900, "molar_flow_kgmole_h": 1200},
        })
        assert not changed.is_error, changed.content
        assert changed.structured_content["after"] == {"temperature_C": 32, "pressure_kPa": 6900, "molar_flow_kgmole_h": 1200}
        checked = await client.call_tool("get_stream", {"name": "SOUR GAS"})
        assert checked.structured_content["temperature_C"] == 32
        assert checked.structured_content["pressure_kPa"] == 6900
        assert checked.structured_content["molar_flow_kgmole_h"] == 1200
        rejected = await client.call_tool("set_stream_conditions", {
            "name": "SWEET GAS", "conditions": {"temperature_C": 50},
        })
        assert rejected.is_error
        reopened = await client.call_tool("open_case", {"case_path": str(SAMPLES_DIR / "G-1.usc")})
        assert not reopened.is_error, reopened.content
        after = await client.call_tool("get_stream", {"name": "SOUR GAS"})
        assert after.structured_content == original.structured_content
        await client.call_tool("close_case", {})


async def test_sensitivity_stdio():
    """Separate live test: run two values, verify rows and original input restoration."""
    params = StdioServerParameters(command=sys.executable, args=["-m", "unisimconnect_mcp"])
    async with stdio_client(params) as (read, write), ClientSession(read, write) as client:
        await client.initialize()
        assert not (await client.call_tool("open_case", {"case_path": str(SAMPLES_DIR / "G-1.usc")})).is_error
        result = await client.call_tool("run_sensitivity_study", {
            "name": "SOUR GAS", "field": "temperature_C", "values": [29, 31],
            "output_streams": ["SOUR GAS", "SWEET GAS"], "timeout_s": 30,
        })
        assert not result.is_error, result.content
        data = result.structured_content
        assert data["completed_points"] == 2, data
        assert [row["outputs"][0]["temperature_C"] for row in data["rows"]] == [29, 31]
        assert all(row["solver"]["converged"] is None for row in data["rows"])
        assert data["input_restored"] and data["outputs_require_resolve"]
        after = await client.call_tool("get_stream", {"name": "SOUR GAS"})
        assert after.structured_content["temperature_C"] == 30
        await client.call_tool("close_case", {})


async def test_comparison_stdio(tmp_path):
    """Separate live test: compare snapshots across case reopen, without implicit switching."""
    params = StdioServerParameters(command=sys.executable, args=["-m", "unisimconnect_mcp"])
    other_case = tmp_path / "G-1-copy.usc"
    shutil.copyfile(SAMPLES_DIR / "G-1.usc", other_case)
    async with stdio_client(params) as (read, write), ClientSession(read, write) as client:
        await client.initialize()
        assert not (await client.call_tool("open_case", {"case_path": str(SAMPLES_DIR / "G-1.usc")})).is_error
        baseline = await client.call_tool("capture_process_snapshot", {"label": "baseline", "stream_names": ["SOUR GAS"]})
        assert not baseline.is_error, baseline.content
        updated = await client.call_tool("set_stream_conditions", {"name": "SOUR GAS", "conditions": {"temperature_C": 35}})
        assert not updated.is_error, updated.content
        solved = await client.call_tool("solve", {"timeout_s": 30})
        assert not solved.is_error, solved.content
        candidate = await client.call_tool("capture_process_snapshot", {"label": "candidate", "stream_names": ["SOUR GAS"]})
        assert not candidate.is_error, candidate.content
        comparison = await client.call_tool("compare_process_snapshots", {"baseline": "baseline", "candidate": "candidate"})
        assert not comparison.is_error, comparison.content
        assert comparison.structured_content["matches"] is False
        temperature = next(change for change in comparison.structured_content["changes"] if change["field"] == "temperature_C")
        assert temperature["baseline"] == 30 and temperature["candidate"] == 35 and temperature["delta"] == 5
        assert not (await client.call_tool("open_case", {"case_path": str(other_case)})).is_error
        restored = await client.call_tool("capture_process_snapshot", {"label": "reopened", "stream_names": ["SOUR GAS"]})
        assert not restored.is_error, restored.content
        await client.call_tool("close_case", {})
        same = await client.call_tool("compare_process_snapshots", {"baseline": "baseline", "candidate": "reopened"})
        assert not same.is_error, same.content
        assert same.structured_content["matches"] is True
        assert same.structured_content["baseline"]["case_path"] != same.structured_content["candidate"]["case_path"]


async def test_g1_case_end_to_end():
    session = UniSimSession(Settings())
    server = build_server(session)
    try:
        result = await server.call_tool("open_case", {"case_path": str(SAMPLES_DIR / "G-1.usc")})
        assert not result.is_error, result.content

        result = await server.call_tool("list_objects", {"kind": "material_streams"})
        assert not result.is_error, result.content
        names = {obj["name"] for obj in result.structured_content["result"]}
        assert "SOUR GAS" in names

        result = await server.call_tool("get_stream", {"name": "SOUR GAS"})
        assert not result.is_error, result.content
        stream = result.structured_content
        assert 0.99 < sum(stream["composition_mole_fraction"].values()) < 1.01
        # G-1.usc specifies SOUR GAS at 30 C / 1000 psia; guards against unit mix-ups.
        assert stream["temperature_C"] == pytest.approx(30.0)
        assert stream["pressure_kPa"] == pytest.approx(6894.76, rel=1e-4)

        result = await server.call_tool("solve", {})
        assert not result.is_error, result.content
    finally:
        session.close()


async def test_comploop_surge_curve_stdio():
    """Excel paste -> UniSim -> independent MCP read; never saves the sample."""
    params = StdioServerParameters(command=sys.executable, args=["-m", "unisimconnect_mcp"])
    async with stdio_client(params) as (read, write), ClientSession(read, write) as client:
        await client.initialize()
        opened = await client.call_tool("open_case", {"case_path": str(SAMPLES_DIR / "comploop.usc")})
        assert not opened.is_error, opened.content
        before = await client.call_tool("get_surge_curve", {"name": "K-100"})
        assert not before.is_error, before.content
        for table, basis, count in [
            ("speed_rpm\tflow_m3_h\n5000\t1000\n6000\t1200\n7000\t1400", "speed", 3),
            ("speed_rpm,flow_m3_h\n5000,1000\n6000,1200", "speed", 2),
            ("head_m,flow_m3_h\n100,1000\n200,1200\n300,1400", "head", 3),
        ]:
            result = await client.call_tool("set_surge_curve", {"name": "K-100", "table": table, "enabled": True})
            assert not result.is_error, result.content
            data = result.structured_content
            assert data["verified"] is True
            assert data["saved"] is False
            assert data["basis"] == basis
            assert data["point_count"] == count
            assert data["enabled"] is True
            checked = await client.call_tool("get_surge_curve", {"name": "K-100"})
            assert checked.structured_content["points"] == data["points"]

        invalid = await client.call_tool("set_surge_curve", {
            "name": "K-100", "table": "speed_rpm,flow_m3_h\n5000,1000\n5000,1200",
        })
        assert invalid.is_error
        checked_again = await client.call_tool("get_surge_curve", {"name": "K-100"})
        assert checked_again.structured_content == checked.structured_content
        reopened = await client.call_tool("open_case", {"case_path": str(SAMPLES_DIR / "comploop.usc")})
        assert not reopened.is_error, reopened.content
        restored = await client.call_tool("get_surge_curve", {"name": "K-100"})
        assert restored.structured_content == before.structured_content


async def test_surge_curve_restores_after_sdk_failure(monkeypatch):
    session = UniSimSession(Settings())
    try:
        await session.run(session.open_case, str(SAMPLES_DIR / "comploop.usc"))
        table = "speed_rpm,flow_m3_h\n5000,1000\n6000,1200\n7000,1400"
        await session.run(session.set_surge_curve, "K-100", table, True)
        before = await session.run(session.get_surge_curve, "K-100")
        original_write = _private_api.SurgeCurve._write
        injected = False

        def fail_once(curve, path, value, unit=""):
            nonlocal injected
            if not injected and path.endswith(":ActGasFlow.100.1"):
                injected = True
                raise RuntimeError("injected mid-table SDK failure")
            original_write(curve, path, value, unit)

        monkeypatch.setattr(_private_api.SurgeCurve, "_write", fail_once)
        with pytest.raises(ToolError, match="Original curve restored and verified"):
            await session.run(session.set_surge_curve, "K-100", table.replace("1200", "1300"), False)
        after = await session.run(session.get_surge_curve, "K-100")
        assert injected
        assert after == before
    finally:
        session.close()


async def test_stdio_with_minimal_client_environment():
    """MCP clients may launch servers with a stripped environment (no ProgramFiles)."""
    # No env passed: the MCP SDK then uses its minimal default environment.
    params = StdioServerParameters(command=sys.executable, args=["-m", "unisimconnect_mcp"])
    async with stdio_client(params) as (read, write), ClientSession(read, write) as client:
        await client.initialize()
        result = await client.call_tool("open_case", {"case_path": str(SAMPLES_DIR / "G-1.usc")})
        assert not result.is_error, result.content
        result = await client.call_tool("get_stream", {"name": "SOUR GAS"})
        assert not result.is_error, result.content
        result = await client.call_tool(
            "check_unit_op_setting",
            {"name": "REGENERATOR", "setting_name": "Number of Trays", "expected_value": 20},
        )
        assert not result.is_error, result.content
        assert result.structured_content["actual"] == 20
        assert result.structured_content["matches"] is True


async def test_g1_regenerator_setting():
    """Exercise feature #2 with the SDK's real generic/typed operation objects."""
    session = UniSimSession(Settings(case_dirs=(SAMPLES_DIR,)))
    server = build_server(session)
    try:
        result = await server.call_tool("get_status", {})
        assert result.structured_content["application_running"] is False
        await server.call_tool("open_case", {"case_path": "G-1.usc"})
        result = await server.call_tool("get_status", {})
        assert result.structured_content["application_running"] is True

        result = await server.call_tool("inspect_unit_op", {"name": "REGENERATOR"})
        assert not result.is_error, result.content
        assert result.structured_content["typed_object_type"] == "UsdColumnOp"
        assert "NumberOfTheoreticalTrays" in result.structured_content["candidate_names"]
        result = await server.call_tool(
            "check_unit_op_setting",
            {"name": "REGENERATOR", "setting_name": "Number of Trays", "expected_value": 22, "tolerance": None},
        )
        assert not result.is_error, result.content
        # The bundled G-1 case has 20 theoretical trays; 22 is a valid mismatch.
        assert result.structured_content["actual"] == 20
        assert result.structured_content["matches"] is False

        result = await server.call_tool(
            "check_unit_op_setting",
            {"name": "REGENERATOR", "setting_name": "NumberOfTheoreticalTrays", "expected_value": 20},
        )
        assert result.structured_content["actual"] == 20
        assert result.structured_content["matches"] is True
    finally:
        session.close()


async def test_check_object_names_stdio():
    """Audit real names and demonstrate convention failures without renaming."""
    params = StdioServerParameters(command=sys.executable, args=["-m", "unisimconnect_mcp"])
    async with stdio_client(params) as (read, write), ClientSession(read, write) as client:
        await client.initialize()
        opened = await client.call_tool("open_case", {"case_path": str(SAMPLES_DIR / "G-1.usc")})
        assert not opened.is_error, opened.content
        before = await client.call_tool("list_objects", {"kind": "material_streams"})
        energy = await client.call_tool("list_objects", {"kind": "energy_streams"})
        assert not before.is_error and not energy.is_error
        baseline = await client.call_tool("check_object_names", {"pattern": "*"})
        assert not baseline.is_error, baseline.content
        data = baseline.structured_content
        assert data["scope"] == "main_flowsheet"
        assert data["checked_count"] == len(before.structured_content["result"]) + len(energy.structured_content["result"])
        assert data["violation_count"] == 0, data["violations"]
        checked = await client.call_tool("check_object_names", {
            "kind": "material_streams", "pattern": "sour *",
        })
        assert not checked.is_error, checked.content
        data = checked.structured_content
        assert data["passes"] is False
        bad_names = {obj["name"] for obj in data["violations"]}
        assert "SOUR GAS" not in bad_names
        assert "SWEET GAS" in bad_names
        strict = await client.call_tool("check_object_names", {
            "kind": "material_streams", "pattern": "sour *", "case_sensitive": True,
        })
        assert not strict.is_error, strict.content
        assert "SOUR GAS" in {obj["name"] for obj in strict.structured_content["violations"]}
        after = await client.call_tool("list_objects", {"kind": "material_streams"})
        assert after.structured_content == before.structured_content
        closed = await client.call_tool("close_case", {})
        assert not closed.is_error, closed.content


async def test_find_objects_stdio():
    """Feature #12 finds real objects through the MCP transport without editing."""
    params = StdioServerParameters(command=sys.executable, args=["-m", "unisimconnect_mcp"])
    async with stdio_client(params) as (read, write), ClientSession(read, write) as client:
        await client.initialize()
        opened = await client.call_tool("open_case", {"case_path": str(SAMPLES_DIR / "G-1.usc")})
        assert not opened.is_error, opened.content
        for query, kind, name in [("sour gas", "material_streams", "SOUR GAS"),
                                  ("regenerator", "unit_ops", "REGENERATOR")]:
            result = await client.call_tool("find_objects", {"query": query, "kind": kind, "exact": True})
            assert not result.is_error, result.content
            assert result.structured_content["match_count"] == 1
            assert result.structured_content["matches"][0]["name"] == name
        result = await client.call_tool("find_objects", {"query": "gas", "kind": "material_streams"})
        assert "SOUR GAS" in {obj["name"] for obj in result.structured_content["matches"]}
        result = await client.call_tool("find_objects", {"query": "__missing_feature_12__"})
        assert result.structured_content["matches"] == []
        closed = await client.call_tool("close_case", {})
        assert not closed.is_error, closed.content


async def test_process_summary_stdio():
    """Feature #17 reports real stream data without claiming convergence."""
    params = StdioServerParameters(command=sys.executable, args=["-m", "unisimconnect_mcp"])
    async with stdio_client(params) as (read, write), ClientSession(read, write) as client:
        await client.initialize()
        opened = await client.call_tool("open_case", {"case_path": str(SAMPLES_DIR / "G-1.usc")})
        assert not opened.is_error, opened.content
        result = await client.call_tool("get_process_summary", {"max_streams": 100})
        assert not result.is_error, result.content
        summary = result.structured_content
        assert summary["scope"] == "main_flowsheet"
        assert summary["solver"]["converged"] is None
        assert summary["streams_omitted_by_limit"] == 0
        assert summary["counts"]["material_streams"] == len(summary["streams"]), summary["issues"]
        streams = {stream["name"]: stream for stream in summary["streams"]}
        assert streams["SOUR GAS"]["temperature_C"] == pytest.approx(30)
        assert streams["SOUR GAS"]["pressure_kPa"] == pytest.approx(6894.76, rel=1e-4)
        assert sum(streams["SOUR GAS"]["composition_mole_fraction"].values()) == pytest.approx(1)
        direct = await client.call_tool("get_stream", {"name": "SOUR GAS"})
        assert streams["SOUR GAS"] == direct.structured_content
        assert "REGENERATOR" in {op["name"] for op in summary["unit_operations"]}
        limited = await client.call_tool("get_process_summary", {"max_streams": 1})
        assert not limited.is_error, limited.content
        assert len(limited.structured_content["streams"]) == 1
        assert limited.structured_content["streams_omitted_by_limit"] == summary["counts"]["material_streams"] - 1
        assert limited.structured_content["complete"] is False
        closed = await client.call_tool("close_case", {})
        assert not closed.is_error, closed.content


async def test_heat_exchanger_diagnostics_stdio():
    """Feature #16 reads E-100 with explicit units and leaves stored results unchanged."""
    params = StdioServerParameters(command=sys.executable, args=["-m", "unisimconnect_mcp"])
    async with stdio_client(params) as (read, write), ClientSession(read, write) as client:
        await client.initialize()
        opened = await client.call_tool("open_case", {"case_path": str(SAMPLES_DIR / "G-1.usc")})
        assert not opened.is_error, opened.content
        result = await client.call_tool("diagnose_heat_exchanger", {"name": "e-100"})
        assert not result.is_error, result.content
        data = result.structured_content
        assert data["name"] == "E-100" and data["data_complete"], data
        assert data["assessment"] == "no_issues_detected", data
        assert data["solver"]["converged"] is None
        observations = data["observations"]
        assert observations["duty_kW"] == pytest.approx(1754.068574, rel=1e-5)
        assert observations["minimum_approach_K"] == pytest.approx(30.441518, rel=1e-5)
        assert observations["lmtd_K"] == pytest.approx(30.720008, rel=1e-5)
        for port, stream_name in data["connections"].items():
            stream = await client.call_tool("get_stream", {"name": stream_name})
            assert not stream.is_error, stream.content
            assert observations[port + "_temperature_C"] == pytest.approx(stream.structured_content["temperature_C"])
        # A legitimate countercurrent outlet ordering must not cause a cross warning.
        assert observations["tube_outlet_temperature_C"] > observations["shell_outlet_temperature_C"]
        reviewed = await client.call_tool("diagnose_heat_exchanger", {"name": "E-100", "minimum_approach_K": 40})
        assert not reviewed.is_error, reviewed.content
        assert reviewed.structured_content["observations"] == observations
        assert reviewed.structured_content["solver"]["after"] == data["solver"]["before"]
        assert [f["code"] for f in reviewed.structured_content["findings"]] == ["below_requested_approach"]
        unsupported = await client.call_tool("diagnose_heat_exchanger", {"name": "P-100"})
        assert unsupported.is_error
        closed = await client.call_tool("close_case", {})
        assert not closed.is_error, closed.content
