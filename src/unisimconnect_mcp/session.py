"""Owns the single UniSim Design instance the server drives.

``unisimconnect`` calls are blocking and stateful, so every call runs on one
dedicated worker thread: the MCP event loop stays responsive and calls into
UniSim never overlap.
"""

from __future__ import annotations

import asyncio
from fnmatch import fnmatchcase
import logging
import math
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, TypeVar

from mcp.server.mcpserver.exceptions import ToolError

from . import _private_api
from .config import Settings

T = TypeVar("T")

log = logging.getLogger(__name__)


class UniSimError(ToolError):
    """A UniSim operation failed; the message is shown to the MCP client."""


def _ensure_dotnet_env() -> None:
    """Restore ``ProgramFiles`` if the MCP client stripped it from our environment.

    The .NET host finds the runtime under %ProgramFiles%\\dotnet. MCP clients may
    start servers with a minimal environment (the Python MCP SDK's default omits
    ProgramFiles), and pythonnet then fails with "Failed to create a .NET runtime".
    """
    if sys.platform == "win32" and "ProgramFiles" not in os.environ:
        os.environ["ProgramFiles"] = os.environ.get("ProgramW6432", r"C:\Program Files")
        log.info("ProgramFiles was not set; using %s", os.environ["ProgramFiles"])


class UniSimSession:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="unisim")
        self._usd: Any = None
        self._case_path: str | None = None

    async def run(self, fn: Callable[..., T], *args: Any) -> T:
        """Run ``fn(*args)`` on the UniSim worker thread."""
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(self._executor, fn, *args)
        except UniSimError:
            raise
        except Exception as err:
            # SDK/.NET errors (bad names, solver faults) are useful to the model, so pass them on.
            log.exception("UniSim call %s failed", getattr(fn, "__name__", fn))
            raise UniSimError(f"{type(err).__name__}: {err}") from err

    # --- everything below runs on the worker thread ---------------------------

    @property
    def usd(self) -> Any:
        if self._usd is None or self._case_path is None:
            raise UniSimError("No case is open. Call open_case first.")
        return self._usd

    def status(self) -> dict[str, Any]:
        return {
            "mode": "remote" if self.settings.use_remote else "local",
            "remote_url": self.settings.remote_url,
            "read_only": self.settings.read_only,
            "case_dirs": [str(d) for d in self.settings.case_dirs],
            "application_running": self._usd is not None,
            "case_path": self._case_path,
        }

    def open_case(self, case_path: str) -> str:
        from .cases import resolve_case_path

        path = resolve_case_path(case_path, self.settings.case_dirs)
        if not self.settings.use_remote and not path.is_file():
            raise UniSimError(f"Case file not found: {case_path}")

        if self._usd is None:
            self._usd = self._launch(str(path))
        else:
            self.close_case()
            self._usd.open_case(str(path))
        # Hold the solver so edits don't trigger a solve until asked.
        self._usd.solve_hold()
        self._case_path = str(path)
        return self._case_path

    def close_case(self) -> None:
        if self._usd is not None and self._case_path is not None:
            self._usd.simcase.close()
        self._case_path = None

    def shutdown(self) -> None:
        if self._usd is not None:
            try:
                self._usd.quit()
            except Exception:
                log.exception("Error while quitting UniSim Design")
        self._usd = None
        self._case_path = None

    def status_messages(self) -> list[str]:
        return _private_api.status_messages(self.usd)

    def solve(self, timeout_s: int | None = None) -> dict[str, Any]:
        self.usd.solve(timeout=timeout_s)
        still_solving = self.usd.is_solving()
        self.usd.solve_hold()
        return {"converged_or_stopped": not still_solving, "messages": self.status_messages()}

    def list_objects(self, kind: str) -> list[dict[str, str]]:
        from unisimconnect.usdapi.unisimdesignapi import ObjectTypeFilterEnum

        filters = {
            "all": ObjectTypeFilterEnum.All,
            "unit_ops": ObjectTypeFilterEnum.UnitOps,
            "material_streams": ObjectTypeFilterEnum.MaterialStreams,
            "energy_streams": ObjectTypeFilterEnum.EnergyStreams,
        }
        if kind not in filters:
            raise UniSimError(f"kind must be one of {sorted(filters)}")
        # Note: UniSimDesign.flowsheet is broken in SDK 2.3.54 (name-mangling bug); go via simcase.
        ops = self.usd.simcase.flowsheet.find_objects(filters[kind])
        return [{"name": str(op.name), "type": str(op.optype)} for op in ops]

    def check_object_names(
        self, pattern: str | None = None, kind: str = "streams", case_sensitive: bool = False,
    ) -> dict[str, Any]:
        """Audit names on the main flowsheet without changing any objects."""
        if pattern is not None and (not pattern.strip() or len(pattern) > 256):
            raise UniSimError("pattern must contain 1-256 characters and cannot be whitespace-only.")
        if kind == "streams":
            objects = self.list_objects("material_streams") + self.list_objects("energy_streams")
        else:
            objects = self.list_objects(kind)
        objects.sort(key=lambda obj: (obj["name"].casefold(), obj["name"], obj["type"]))
        groups: dict[str, list[dict[str, str]]] = {}
        violations = []
        match_pattern = pattern if case_sensitive or pattern is None else pattern.casefold()
        for obj in objects:
            name = obj["name"]
            key = name if case_sensitive else name.casefold()
            groups.setdefault(key, []).append(obj)
            reasons = []
            if not name.strip():
                reasons.append("blank_name")
            if name != name.strip():
                reasons.append("surrounding_whitespace")
            if match_pattern is not None and not fnmatchcase(key, match_pattern):
                reasons.append("pattern_mismatch")
            if reasons:
                violations.append({**obj, "reasons": reasons})
        duplicates = [{"comparison_name": key, "count": len(group), "objects": group}
                      for key, group in sorted(groups.items()) if len(group) > 1]
        return {
            "scope": "main_flowsheet", "kind": kind, "pattern": pattern,
            "case_sensitive": case_sensitive, "checked_count": len(objects),
            "pattern_checked": pattern is not None,
            "duplicate_group_count": len(duplicates), "duplicate_groups": duplicates,
            "violation_count": len(violations), "violations": violations,
            "passes": not duplicates and not violations,
        }

    def find_objects(self, query: str, kind: str = "all", exact: bool = False) -> dict[str, Any]:
        query = query.strip()
        if not query:
            raise UniSimError("query must contain a non-whitespace object name or name fragment.")
        needle = query.casefold()
        objects = self.list_objects(kind)
        matches = [obj for obj in objects if
                   (obj["name"].casefold() == needle if exact else needle in obj["name"].casefold())]
        matches.sort(key=lambda obj: (obj["name"].casefold() != needle,
                                     obj["name"].casefold(), obj["type"], obj["name"]))
        return {"query": query, "kind": kind, "exact": exact, "scope": "main_flowsheet",
                "match_count": len(matches), "matches": matches}

    def get_stream(self, name: str) -> dict[str, Any]:
        stream = self.usd.get_stream(name)
        if stream is None:
            raise UniSimError(f"No material stream named {name!r}")
        names = [str(n) for n in stream.component_names]
        fractions = [float(x) for x in stream.components_molar_fraction]
        # The SDK getters return these units (verified against GetValue(unit) on SDK 2.3.54).
        return {
            "name": name,
            "temperature_C": float(stream.temperature),
            "pressure_kPa": float(stream.pressure),
            "vapour_fraction": float(stream.vapour_fraction),
            "molar_flow_kgmole_h": float(stream.molar_flow),
            "mass_flow_kg_h": float(stream.mass_flow),
            "composition_mole_fraction": dict(zip(names, fractions)),
        }

    def get_process_summary(self, max_streams: int = 20) -> dict[str, Any]:
        """Read a bounded main-flowsheet snapshot without running the solver."""
        if isinstance(max_streams, bool) or not isinstance(max_streams, int) or not 1 <= max_streams <= 100:
            raise UniSimError("max_streams must be an integer between 1 and 100.")
        usd = self.usd
        solving_before = bool(usd.is_solving())
        inventory = {
            kind: sorted(self.list_objects(kind), key=lambda obj: (obj["name"].casefold(), obj["type"]))
            for kind in ("material_streams", "energy_streams", "unit_ops")
        }
        streams = []
        issues = []

        def clean(value: Any, path: str) -> Any:
            if isinstance(value, dict):
                return {key: clean(item, f"{path}.{key}") for key, item in value.items()}
            if isinstance(value, float) and (not math.isfinite(value) or value == -32767.0):
                issues.append({"field": path, "error": "UniSim value is unavailable or non-finite."})
                return None
            return value

        for obj in inventory["material_streams"][:max_streams]:
            try:
                streams.append(clean(self.get_stream(obj["name"]), obj["name"]))
            except Exception as err:
                issues.append({"stream": obj["name"], "error": f"{type(err).__name__}: {err}"})
        try:
            messages = self.status_messages()
        except Exception as err:
            messages = None
            issues.append({"field": "solver.messages", "error": f"{type(err).__name__}: {err}"})
        solving_after = bool(usd.is_solving())
        total = len(inventory["material_streams"])
        return {
            "case_path": self._case_path,
            "scope": "main_flowsheet",
            "solver": {"is_solving_before": solving_before, "is_solving_after": solving_after,
                       "converged": None, "messages": messages},
            "counts": {kind: len(objects) for kind, objects in inventory.items()},
            "unit_operations": inventory["unit_ops"],
            "energy_streams": inventory["energy_streams"],
            "streams": streams,
            "stream_limit": max_streams,
            "streams_omitted_by_limit": max(0, total - max_streams),
            "complete": not issues and total <= max_streams and not (solving_before or solving_after),
            "issues": issues,
            "limitations": [
                "Read-only snapshot; no solver run or convergence verification was performed.",
                "Values may change during a running simulation; this is not an atomic snapshot.",
                "Subflowsheets and equipment performance properties are not included.",
                "Feed/product roles, reaction details and industrial objectives are not inferred.",
            ],
        }

    def diagnose_heat_exchanger(self, name: str, minimum_approach_K: float | None = None) -> dict[str, Any]:
        from .diagnostics import diagnose_heat_exchanger

        return diagnose_heat_exchanger(self, name, minimum_approach_K)

    def _get_unit_op(self, name: str) -> Any:
        from unisimconnect.usdapi.unisimdesignapi import ObjectTypeFilterEnum

        ops = self.usd.simcase.flowsheet.find_objects(ObjectTypeFilterEnum.UnitOps)
        for op in ops:
            if str(op.name).casefold() == name.casefold():
                return op
        raise UniSimError(f"No unit operation named {name!r}")

    @staticmethod
    def _normalize_setting_tokens(value: str) -> set[str]:
        value = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", value)
        return {token for token in re.split(r"[^a-z0-9]+", value.lower()) if token}

    def _typed_unit_op(self, unit_op: Any) -> tuple[Any, bool]:
        """Use the public Python wrapper before attempting generic conversion.

        In SDK 2.3.54, find_objects wraps an IUsdOperation interface. That
        interface lacks GetTypedOperation, so make_typed_op cannot be used on
        those results. The generated wrappers resolve the operation by name
        and expose ordinary Python properties (including unwrapping .NET Tasks).
        """
        from unisimconnect import usdops

        wrapper = getattr(usdops, f"Usd{unit_op.optype}", None)
        if isinstance(wrapper, type) and getattr(wrapper, "usd_type", None):
            return wrapper(self.usd.simcase, str(unit_op.name)), False

        if hasattr(unit_op, "make_typed_op"):
            try:
                result = unit_op.make_typed_op()
                if result is not None:
                    return result, True
                return getattr(unit_op, "op", unit_op), True
            except Exception as exc:
                log.warning(
                    "Failed to create typed operation for %s (%s): %s",
                    getattr(unit_op, "name", unit_op),
                    type(unit_op).__name__,
                    exc,
                    exc_info=True,
                )
        return unit_op, False

    def _resolve_unit_op_setting(self, unit_op: Any, setting_name: str) -> Any:
        typed_op, _ = self._typed_unit_op(unit_op)

        requested_tokens = self._normalize_setting_tokens(setting_name)
        if not requested_tokens:
            raise AttributeError(f"setting {setting_name!r} not found on {type(typed_op).__name__}")

        def _candidate_names() -> list[str]:
            names: list[str] = []
            for obj in (typed_op, getattr(typed_op, "__dict__", None)):
                if obj is None:
                    continue
                if isinstance(obj, dict):
                    names.extend(obj.keys())
                else:
                    names.extend(dir(obj))
            return names

        # Prefer exact property names over longer names that contain the same
        # words (e.g. CondenserType before an azeotropic condenser setting).
        candidates = sorted(set(_candidate_names()), key=lambda c: (
            self._normalize_setting_tokens(c) != requested_tokens, c,
        ))
        for candidate in candidates:
            if candidate.startswith("_"):
                continue
            candidate_tokens = self._normalize_setting_tokens(candidate)
            if requested_tokens.issubset(candidate_tokens):
                try:
                    value = getattr(typed_op, candidate)
                    # Generic conversion can expose .NET Task properties;
                    # generated Python wrappers already return their results.
                    value = _private_api.setting_value(value)
                    if callable(value):
                        continue
                    return value
                except Exception as exc:
                    log.debug(
                        "attribute lookup failed for candidate %s on %s: %s",
                        candidate,
                        type(typed_op).__name__,
                        exc,
                        exc_info=True,
                    )
                    try:
                        value = typed_op.__dict__[candidate]
                        if value is not None:
                            return value
                    except Exception:
                        pass
                    try:
                        return typed_op._settings[candidate]
                    except Exception:
                        continue

        if hasattr(typed_op, "_settings") and isinstance(typed_op._settings, dict):
            for candidate, value in typed_op._settings.items():
                if requested_tokens.issubset(self._normalize_setting_tokens(candidate)):
                    return value

        # Resolve display labels through properties first: SDK GetValue can
        # return its empty sentinel (-32767) for an unknown label instead of
        # raising, which otherwise looks like a successful comparison.
        try:
            if hasattr(typed_op, "get_value"):
                value = _private_api.setting_value(typed_op.get_value(setting_name))
                if value != -32767.0:
                    return value
        except Exception as exc:
            log.debug("get_value failed for %s on %s: %s", setting_name, type(typed_op).__name__, exc)

        raise AttributeError(
            f"setting {setting_name!r} not found on {type(typed_op).__name__}; "
            "call inspect_unit_op to see candidate_names"
        )

    def inspect_unit_op(self, name: str) -> dict[str, Any]:
        unit_op = self._get_unit_op(name)
        typed_op, make_typed_op_called = self._typed_unit_op(unit_op)

        candidates: list[str] = []
        for obj in (typed_op, unit_op, getattr(typed_op, "__dict__", None), getattr(unit_op, "__dict__", None)):
            if obj is None:
                continue
            if isinstance(obj, dict):
                candidates.extend(str(key) for key in obj.keys())
            else:
                candidates.extend(str(attr) for attr in dir(obj))
        for obj in (getattr(typed_op, "_settings", None), getattr(unit_op, "_settings", None)):
            if isinstance(obj, dict):
                candidates.extend(str(key) for key in obj.keys())
        candidates = sorted({c for c in candidates if not c.startswith("_")})

        return {
            "name": str(getattr(unit_op, "name", name)),
            "type": str(getattr(unit_op, "optype", type(unit_op).__name__)),
            "raw_object_type": type(unit_op).__name__,
            "typed_object_type": type(typed_op).__name__,
            "make_typed_op_called": make_typed_op_called,
            "candidate_names": candidates,
        }

    def check_unit_op_setting(
        self,
        name: str,
        setting_name: str,
        expected_value: int | float | str | bool | None,
        tolerance: int | float | None = None,
    ) -> dict[str, Any]:
        if self._usd is None or self._case_path is None:
            raise UniSimError("No case is open. Call open_case first.")

        unit_op = self._get_unit_op(name)

        try:
            actual = self._resolve_unit_op_setting(unit_op, setting_name)
        except Exception as err:
            raise UniSimError(f"Could not read setting {setting_name!r} on {name!r}: {err}") from err

        if tolerance is not None and isinstance(actual, (int, float)) and isinstance(expected_value, (int, float)):
            matches = abs(float(actual) - float(expected_value)) <= float(tolerance)
        else:
            matches = actual == expected_value

        return {
            "name": name,
            "setting_name": setting_name,
            "actual": actual,
            "expected": expected_value,
            "matches": matches,
            "tolerance": tolerance,
        }

    def _surge_curve(self, name: str) -> tuple[str, _private_api.SurgeCurve]:
        unit_op = self._get_unit_op(name)
        if str(unit_op.optype) != "CompressOp":
            raise UniSimError(f"{name!r} is a {unit_op.optype}, not a compressor (CompressOp).")
        from unisimconnect.usdops import UsdCompressOp

        canonical_name = str(unit_op.name)
        compressor = UsdCompressOp(self.usd.simcase, canonical_name)
        return canonical_name, _private_api.SurgeCurve(self.usd, compressor)

    def get_surge_curve(self, name: str) -> dict[str, Any]:
        canonical_name, curve = self._surge_curve(name)
        return curve.describe(canonical_name, curve.read())

    def set_surge_curve(self, name: str, table: str, enabled: bool | None = None) -> dict[str, Any]:
        from .surge_curve import equivalent, parse_table

        if self.settings.read_only:
            raise UniSimError("set_surge_curve is disabled by UNISIM_MCP_READ_ONLY.")
        try:
            basis, points = parse_table(table)
        except ValueError as err:
            raise UniSimError(str(err)) from err
        canonical_name, curve = self._surge_curve(name)
        if self.usd.simcase.integrator.is_integrating():
            raise UniSimError("Stop the dynamic integrator in UniSim before changing a surge curve.")
        before = curve.read()
        columns = {key: [point.get(key) for point in points] for key in curve.COLUMNS}
        requested = {
            "basis": basis, "enabled": before["enabled"] if enabled is None else enabled,
            "steady_state_enforce": before["steady_state_enforce"], "columns": columns,
        }
        self.usd.solve_hold()
        try:
            curve.replace(requested)
            actual = curve.read()
            if not equivalent(requested, actual):
                raise RuntimeError("Surge-curve readback did not match the requested points or settings.")
        except Exception as err:
            try:
                curve.replace(before)
                if not equivalent(before, curve.read()):
                    raise RuntimeError("Original curve readback differs from the snapshot.")
            except Exception as rollback_error:
                raise UniSimError(
                    f"Surge-curve update failed: {err}. Restoring the original curve also failed: "
                    f"{rollback_error}. The in-memory case may contain partial changes; "
                    "close and reopen it without saving."
                ) from err
            raise UniSimError(f"Surge-curve update failed: {err}. Original curve restored and verified.") from err
        return {**curve.describe(canonical_name, actual), "verified": True, "saved": False}

    def _launch(self, case_path: str) -> Any:
        _ensure_dotnet_env()
        # Imported lazily: this loads the .NET runtime, which must happen after
        # the MCP stdio transport has diverted stdout away from the protocol pipe.
        from unisimconnect.usdapi import UniSimDesign

        kwargs: dict[str, Any] = {"visible": self.settings.visible, "logger": logging.getLogger("unisimconnect")}
        if self.settings.use_remote:
            kwargs.update(use_remote=True, url=self.settings.remote_url, auth=self.settings.credentials)
        try:
            return UniSimDesign(case_path, **kwargs)
        except SystemExit as err:
            # The SDK calls sys.exit(1) on startup failures; don't let it kill the server.
            raise UniSimError("UniSim Design failed to start; see the server log (stderr)") from err

    def close(self) -> None:
        """Quit UniSim and stop the worker thread. Called once on server exit."""
        self._executor.submit(self.shutdown).result()
        self._executor.shutdown(wait=True)
