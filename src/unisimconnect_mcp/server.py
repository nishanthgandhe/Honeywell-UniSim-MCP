"""MCP tool definitions. Each tool is a thin async wrapper over :class:`UniSimSession`."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Literal

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import StrictFloat, StrictInt

from . import __version__
from .cases import find_cases
from .session import UniSimError, UniSimSession
from .workflows import StreamWorkflows

READ_ONLY = ToolAnnotations(read_only_hint=True)

INSTRUCTIONS = """\
Drives a Honeywell UniSim Design process simulation.
Find cases with list_cases, open one with open_case, then inspect with list_objects / find_objects / get_stream.
The solver is held after opening; call solve to run it.
Stream values are in the units named by each field (e.g. temperature_C, pressure_kPa, molar_flow_kgmole_h).
"""


def build_server(session: UniSimSession) -> MCPServer:
    workflows = StreamWorkflows(session)
    @asynccontextmanager
    async def lifespan(_: MCPServer) -> AsyncIterator[None]:
        try:
            yield
        finally:
            session.close()

    mcp = MCPServer("unisim", version=__version__, instructions=INSTRUCTIONS, lifespan=lifespan)

    @mcp.tool(annotations=READ_ONLY)
    async def get_status() -> dict[str, Any]:
        """Server mode, this session's UniSim instance, and the open case.

        application_running is false until open_case starts UniSim on first use.
        It does not detect UniSim windows opened independently of this server.
        """
        return await session.run(session.status)

    @mcp.tool(annotations=READ_ONLY)
    async def list_cases(name_contains: str = "") -> dict[str, Any]:
        """Find UniSim Design case files (.usc) in the configured case folders, newest first.

        Args:
            name_contains: Optional case-insensitive filter on the file name, e.g. "gas".
        """
        return await asyncio.to_thread(find_cases, session.settings.case_dirs, name_contains)

    @mcp.tool()
    async def open_case(case_path: str) -> str:
        """Open a UniSim Design case. Starts UniSim on first use (takes ~10 s).

        Args:
            case_path: A path from list_cases, an absolute path to a .usc file,
                or a path relative to one of the case folders (e.g. "G-1.usc").
        """
        path = await session.run(session.open_case, case_path)
        return f"Opened {path} (solver on hold)"

    @mcp.tool()
    async def close_case() -> str:
        """Close the open case without saving. UniSim keeps running for the next open_case."""
        await session.run(session.close_case)
        return "Case closed"

    @mcp.tool(annotations=READ_ONLY)
    async def list_objects(
        kind: Literal["all", "unit_ops", "material_streams", "energy_streams"] = "all",
    ) -> list[dict[str, str]]:
        """List objects on the main flowsheet with their UniSim type."""
        return await session.run(session.list_objects, kind)

    @mcp.tool(annotations=READ_ONLY)
    async def check_object_names(
        pattern: str | None = None,
        kind: Literal["streams", "all", "unit_ops", "material_streams", "energy_streams"] = "streams",
        case_sensitive: bool = False,
    ) -> dict[str, Any]:
        """Check duplicate names and naming conventions on the main flowsheet.

        Defaults to material and energy streams; all also includes unit operations.
        Optional pattern is a whole-name shell wildcard, not a regex: * matches any
        text, ? one character, [0-9] one digit (e.g. S-??? or S-[0-9][0-9][0-9]).
        Matching and duplicate comparison are case-insensitive unless requested.
        Names are not trimmed; surrounding whitespace and blank names are flagged
        separately. Omit pattern to check duplicates/whitespace only. Returns all
        duplicate groups and violating names with reasons; passes applies only to
        these checks and this scope. Empty inventories pass with checked_count=0.
        Requires an open case. Does not rename, solve, save or search subflowsheets.
        """
        return await session.run(session.check_object_names, pattern, kind, case_sensitive)

    @mcp.tool(annotations=READ_ONLY)
    async def find_objects(
        query: str,
        kind: Literal["all", "unit_ops", "material_streams", "energy_streams"] = "all",
        exact: bool = False,
    ) -> dict[str, Any]:
        """Find streams and unit operations by name on the main flowsheet (#12).

        Matching is case-insensitive. By default query is a literal name fragment;
        exact=true requires the whole name. Surrounding query whitespace is ignored.
        Returns canonical names and UniSim types, with exact matches first, then
        alphabetical order. No matches returns an empty list. Requires an open case.
        Does not search subflowsheets, select objects in the UI, edit, solve, or save.
        """
        return await session.run(session.find_objects, query, kind, exact)

    @mcp.tool(annotations=READ_ONLY)
    async def get_stream(name: str) -> dict[str, Any]:
        """Conditions and composition of a material stream.

        Args:
            name: Stream name as shown on the flowsheet, e.g. "SOUR GAS".
        """
        return await session.run(session.get_stream, name)

    @mcp.tool(annotations=READ_ONLY)
    async def get_process_summary(max_streams: int = 20) -> dict[str, Any]:
        """Collect UniSim data for a process summary (wishlist #17).

        Requires an open case. Returns main-flowsheet object counts, equipment
        names/types, and up to max_streams material streams (1-100, default 20),
        alphabetically ordered, with conditions, flow rates and mole fractions.
        Units are named in each stream field, matching get_stream.
        Missing/non-finite numeric values become null and are listed in issues.
        Truncation and read failures are explicit; complete refers to data coverage,
        not convergence. Solver messages and running flags are included, but
        converged is null because a stopped solver does not prove convergence.
        Does not solve, edit or save. Call solve separately if execution is needed.
        Use the returned data to write a summary; do not invent feed/product roles,
        reaction details, equipment performance or industrial objectives.
        """
        return await session.run(session.get_process_summary, max_streams)

    @mcp.tool()
    async def set_stream_conditions(name: str, conditions: dict[str, StrictFloat]) -> dict[str, Any]:
        """Update existing editable stream specifications with verified readback.

        conditions accepts temperature_C (> -273.15), pressure_kPa (> 0), and
        molar_flow_kgmole_h (>= 0). Only already specified, editable main-flowsheet
        variables are supported. Requires idle solver/integrator and read_only=false.
        Holds the solver; does not solve or save. Restores original specifications
        on failure. Example: name="SOUR GAS", conditions={"temperature_C": 35}.
        """
        return await session.run(workflows.set_conditions, name, conditions)

    @mcp.tool()
    async def run_sensitivity_study(
        name: str, field: Literal["temperature_C", "pressure_kPa", "molar_flow_kgmole_h"],
        values: list[StrictFloat], output_streams: list[str], timeout_s: StrictInt = 60,
    ) -> dict[str, Any]:
        """Sweep one specified input, solve each point, and read selected streams (#6).

        Supply 1-20 finite values, 1-20 main-flowsheet material output streams and
        timeout_s=1-300 seconds per point. Same units/editability as set_stream_conditions.
        Requires read_only=false and stopped integrator/solver. Stops at first timeout
        or error. Solver diagnostics accompany unverified results; stopped is not
        proof of convergence. Restores original input and holds the solver, but
        calculated outputs require a fresh solve afterward. Does not save or create
        a persistent UniSim Case Study object. SDK calls themselves may still block.
        """
        return await session.run(workflows.sensitivity, name, field, values, output_streams, timeout_s)

    @mcp.tool(annotations=READ_ONLY)
    async def capture_process_snapshot(label: str, stream_names: list[str], replace: bool = False) -> dict[str, Any]:
        """Capture selected streams and main-flowsheet inventory for comparisons (#31).

        Supply a unique label (1-100 characters) and 1-50 material stream names.
        Retains at most 10 in-memory snapshots per MCP server; replace=true permits
        replacing a label. Captures explicit get_stream units, compositions, case
        path, time and diagnostics without claiming convergence. Requires idle
        solver/integrator; unavailable numeric data returns an error. Snapshots
        survive case changes but are lost on server restart. Never solves or saves.
        """
        return await session.run(workflows.capture, label, stream_names, replace)

    @mcp.tool(annotations=READ_ONLY)
    async def compare_process_snapshots(
        baseline: str, candidate: str, abs_tolerance: StrictFloat = 1e-6, rel_tolerance: StrictFloat = 1e-6,
    ) -> dict[str, Any]:
        """Compare two captured case/scenario snapshots (#31), without accessing UniSim.

        Reports inventory additions/removals and selected stream/composition changes
        with candidate-minus-baseline deltas. Numeric differences use non-negative
        absolute/relative math.isclose tolerances in the explicit field units.
        Names match exactly. Only captured streams are compared; matches is scoped
        to that data and inventory, not all equipment settings or full model topology.
        To compare cases, capture one, explicitly open another, capture it, then
        compare. Does not open/close cases, solve, save or infer convergence.
        """
        return await session.run(workflows.compare, baseline, candidate, abs_tolerance, rel_tolerance)

    @mcp.tool()
    async def solve(timeout_s: int | None = None) -> dict[str, Any]:
        """Run the steady-state solver, then put it back on hold. Returns status messages."""
        return await session.run(session.solve, timeout_s)

    @mcp.tool(annotations=READ_ONLY)
    async def diagnose_heat_exchanger(name: str, minimum_approach_K: StrictFloat | None = None) -> dict[str, Any]:
        """Read heat-exchanger evidence and flag possible thermal issues (wishlist #16).

        Requires an open case and a unique main-flowsheet HeatExch name (case-insensitive).
        Returns connected stream names, inlet/outlet temperatures in C, duty in kW,
        minimum approach and LMTD in K, raw status and application-level messages.
        Optional minimum_approach_K is a finite, non-negative review margin; it does
        not change the model. Flags negative/zero reported approach, a margin below
        the request, missing connections and non-positive LMTD. Thermal checks are
        skipped if the simulation is active or its activity state cannot be read.
        Missing values are null with data_issues, never a successful clean check.
        Findings include evidence and suggested reviews for the AI client to explain.
        Does not edit, hold, solve, save, establish convergence or automatically fix
        anything. A cold outlet warmer than the hot outlet alone is not a cross.
        """
        return await session.run(session.diagnose_heat_exchanger, name, minimum_approach_K)

    @mcp.tool(annotations=READ_ONLY)
    async def inspect_unit_op(name: str) -> dict[str, Any]:
        """Inspect a unit operation and its typed conversion details.

        This is useful when a setting name looks like a UI label but the underlying
        SDK exposes a different typed property name.
        """
        return await session.run(session.inspect_unit_op, name)

    @mcp.tool(annotations=READ_ONLY)
    async def check_unit_op_setting(
        name: str,
        setting_name: str,
        expected_value: int | float | str | bool | None,
        tolerance: int | float | None = None,
    ) -> dict[str, Any]:
        """Check whether a unit op has the expected value for a setting.

        Accepts SDK property names and matching display labels, e.g.
        name="REGENERATOR", setting_name="Number of Trays", expected_value=22.
        Use inspect_unit_op to discover the SDK properties for other settings.
        """
        return await session.run(session.check_unit_op_setting, name, setting_name, expected_value, tolerance)

    @mcp.tool(annotations=READ_ONLY)
    async def get_surge_curve(name: str) -> dict[str, Any]:
        """Read a main-flowsheet compressor's tabular surge curve (wishlist #11).

        Returns points, speed/head basis, dynamic Use Surge Curve flag, and
        steady-state enforcement flag. Empty cells are null. Flow is actual
        inlet m3/h, speed is rpm, and head is metres.
        """
        return await session.run(session.get_surge_curve, name)

    @mcp.tool()
    async def set_surge_curve(name: str, table: str, enabled: bool | None = None) -> dict[str, Any]:
        """Replace a compressor's surge table with pasted Excel TSV or CSV (#11).

        table must have headers speed_rpm,flow_m3_h OR head_m,flow_m3_h and
        2-1000 finite, positive, strictly monotonic data rows. Tabs and commas
        are accepted. Flow means actual inlet m3/h. For example:
        "speed_rpm,flow_m3_h\\n5000,1000\\n6000,1200\\n7000,1400".

        Sets the compressor's flow-limit basis, shared with the stonewall
        curve. Replaces existing surge points. enabled controls the dynamic
        Use Surge Curve flag; omit/null preserves it. Steady-state enforcement
        is preserved. Requires a stopped dynamic integrator and read_only=false.
        Holds the solver, reads back the result, and restores the original
        curve on failure. Does not solve or save the case.
        """
        return await session.run(session.set_surge_curve, name, table, enabled)

    return mcp


__all__ = ["build_server", "UniSimError"]
