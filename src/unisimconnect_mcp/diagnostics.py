"""Evidence-based, read-only heat-exchanger diagnostics (wishlist #16)."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any, Callable

from . import _private_api
from .session import UniSimError

if TYPE_CHECKING:
    from .session import UniSimSession


# K denotes a temperature difference for MinimumApproach and LMTD, not an
# absolute temperature. SDK units verified against E-100 in G-1.usc/R521.
FIELDS = {
    "tube_inlet_temperature_C": ("TubeInletTemperature", "C"),
    "tube_outlet_temperature_C": ("TubeOutletTemperature", "C"),
    "shell_inlet_temperature_C": ("ShellInletTemperature", "C"),
    "shell_outlet_temperature_C": ("ShellOutletTemperature", "C"),
    "duty_kW": ("Duty", "kW"),
    "minimum_approach_K": ("MinimumApproach", "K"),
    "lmtd_K": ("LMTDSteadyState", "K"),
    "convergence_status_raw": ("ConvergenceStatus", ""),
    "endpoint_cross_check_enabled": ("CheckEndPointTemperatureCross", ""),
}
TEMPERATURE_TOLERANCE_K = 1e-6


def _number(value: Any) -> float:
    if value is None or isinstance(value, (bool, str, bytes)):
        raise ValueError("Expected a numeric SDK value.")
    number = float(value)
    if not math.isfinite(number) or number == -32767:
        raise ValueError("UniSim value is unavailable or non-finite.")
    return number


def diagnose_heat_exchanger(
    session: UniSimSession, name: str, minimum_approach_K: float | None = None,
) -> dict[str, Any]:
    """Collect current evidence without solving, editing, holding or saving."""
    if not isinstance(name, str) or not name.strip():
        raise UniSimError("name must contain a heat-exchanger name.")
    if minimum_approach_K is not None:
        try:
            minimum_approach_K = _number(minimum_approach_K)
        except (ValueError, TypeError, OverflowError) as err:
            raise UniSimError("minimum_approach_K must be a finite, non-negative number.") from err
        if minimum_approach_K < 0:
            raise UniSimError("minimum_approach_K must be a finite, non-negative number.")

    usd = session.usd  # Require an open case before querying the inventory.
    matches = [obj for obj in session.list_objects("unit_ops") if obj["name"].casefold() == name.casefold()]
    if not matches:
        raise UniSimError(f"No main-flowsheet unit operation named {name!r}.")
    if len(matches) != 1:
        raise UniSimError(f"Unit operation name {name!r} is ambiguous; use a unique name.")
    obj = matches[0]
    if obj["type"] != "HeatExch":
        raise UniSimError(f"{obj['name']!r} is a {obj['type']}, not a supported heat exchanger (HeatExch).")
    exchanger = _private_api.HeatExchanger(usd.simcase, obj["name"])
    issues: list[dict[str, str]] = []
    findings: list[dict[str, Any]] = []

    def read(field: str, getter: Callable[[], Any]) -> Any:
        try:
            return getter()
        except Exception as err:
            issues.append({"field": field, "error": f"{type(err).__name__}: {err}"})
            return None

    def activity() -> dict[str, bool | None]:
        def flag(value: Any) -> bool:
            if value is None or isinstance(value, (str, bytes)) or value not in (False, True):
                raise ValueError("Simulation activity state is unavailable.")
            return bool(value)

        return {
            "is_solving": read("solver.is_solving", lambda: flag(usd.is_solving())),
            "is_integrating": read("solver.is_integrating", lambda: flag(usd.simcase.integrator.is_integrating())),
        }

    def finding(code: str, severity: str, message: str, evidence: dict[str, Any], checks: list[str]) -> None:
        findings.append({"code": code, "severity": severity, "message": message,
                         "evidence": evidence, "suggested_checks": checks})

    before = activity()
    connections = {port: read(f"connections.{port}", lambda port=port: exchanger.connection(port))
                   for port in exchanger.PORTS}
    for port, connected_name in connections.items():
        failed = any(issue["field"] == f"connections.{port}" for issue in issues)
        if connected_name is None and not failed:
            finding("missing_connection", "warning", f"The {port} connection is missing.", {"port": port},
                    ["Check the exchanger's Connections page and assign the intended stream."])

    def numeric(field: str, property_name: str, unit: str) -> float | bool:
        value = _number(exchanger.read(property_name, unit))
        if field.endswith("_temperature_C") and value < -273.15:
            raise ValueError("Reported temperature is below absolute zero.")
        if field == "endpoint_cross_check_enabled":
            if value not in (0, 1):
                raise ValueError("Expected a 0/1 setting for the endpoint-cross check.")
            return bool(value)
        return value

    observations = {field: read(field, lambda field=field, prop=prop, unit=unit: numeric(field, prop, unit))
                    for field, (prop, unit) in FIELDS.items()}
    messages = read("solver.messages", session.status_messages)
    after = activity()
    idle = all(value is False for state in (before, after) for value in state.values())
    checks_performed = []
    if idle:
        approach = observations["minimum_approach_K"]
        if approach is not None:
            checks_performed.append("reported_minimum_approach")
            evidence = {"minimum_approach_K": approach}
            guidance = [
                "Review temperature, duty and UA specifications together with the inlet conditions.",
                "Re-solve separately and inspect the exchanger's temperature profile before changing specifications.",
            ]
            if approach < -TEMPERATURE_TOLERANCE_K:
                finding("reported_temperature_cross", "warning",
                        "UniSim reports a negative minimum temperature approach; review a possible temperature cross.",
                        evidence, guidance)
            elif abs(approach) <= TEMPERATURE_TOLERANCE_K:
                finding("zero_minimum_approach", "warning",
                        "The reported minimum temperature approach is zero within numerical tolerance.", evidence, guidance)
            elif minimum_approach_K is not None and approach < minimum_approach_K - TEMPERATURE_TOLERANCE_K:
                finding("below_requested_approach", "warning",
                        "The reported minimum approach is below the caller's requested margin.",
                        {**evidence, "requested_minimum_approach_K": minimum_approach_K}, guidance)
        lmtd = observations["lmtd_K"]
        if lmtd is not None:
            checks_performed.append("reported_lmtd")
            if lmtd <= 0:
                finding("nonpositive_lmtd", "warning", "The reported LMTD is non-positive.", {"lmtd_K": lmtd},
                        ["Review the exchanger model, specifications and temperature profile, then re-solve separately."])
    else:
        finding("simulation_not_confirmed_idle", "info",
                "Thermal checks were skipped because the solver or integrator was active or its state was unavailable.",
                {"before": before, "after": after}, ["Stop the simulation separately and repeat this diagnostic."])

    data_complete = not issues and all(value is not None for value in connections.values())
    assessment = ("inconclusive" if not idle else "issues_detected" if findings
                  else "inconclusive" if not data_complete else "no_issues_detected")
    return {
        "name": obj["name"], "type": obj["type"], "scope": "main_flowsheet", "case_path": session._case_path,
        "connections": connections, "observations": observations,
        "requested_minimum_approach_K": minimum_approach_K,
        "solver": {"before": before, "after": after, "converged": None,
                   "messages_scope": "application", "messages": messages},
        "assessment": assessment, "data_complete": data_complete, "checks_performed": checks_performed,
        "findings": findings, "data_issues": issues,
        "limitations": [
            "Stored results may be stale; this tool does not solve or verify convergence or engineering validity.",
            "Before/after activity checks cannot guarantee an atomic snapshot or detect every intervening change.",
            "Minimum approach and LMTD are reported by UniSim; no temperature profile is reconstructed.",
            "Outlet-temperature ordering alone does not establish a cross in a countercurrent exchanger.",
            "The endpoint-cross flag enables a check; it is not an indication that a cross occurred.",
            "Convergence status is an uninterpreted SDK code; application messages may concern other equipment.",
            "Only main-flowsheet HeatExch operations are supported; pumps, compressors and other exchanger models are excluded.",
        ],
    }
