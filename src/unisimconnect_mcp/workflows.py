"""Independent stream editing, sensitivity and snapshot comparison workflows."""

from __future__ import annotations

import copy
import math
import time
from datetime import datetime, timezone
from typing import Any

from . import _private_api
from .session import UniSimError, UniSimSession


def finite(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise UniSimError(f"{label} must be a finite number.")
    if value == -32767:
        raise UniSimError(f"{label} contains UniSim's unavailable-value marker.")
    return float(value)


def validate_condition(field: str, value: float) -> float:
    if field not in _private_api.StreamCondition.FIELDS:
        raise UniSimError(f"Unsupported condition {field!r}; use {list(_private_api.StreamCondition.FIELDS)}.")
    value = finite(value, field)
    if (field == "temperature_C" and value <= -273.15
            or field == "pressure_kPa" and value <= 0
            or field == "molar_flow_kgmole_h" and value < 0):
        raise UniSimError(f"{field} is outside its physical bounds.")
    return value


class StreamWorkflows:
    def __init__(self, session: UniSimSession) -> None:
        self.session = session
        self.snapshots: dict[str, dict[str, Any]] = {}

    def _idle(self, write: bool = False) -> None:
        if write and self.session.settings.read_only:
            raise UniSimError("Stream writes are disabled by UNISIM_MCP_READ_ONLY.")
        usd = self.session.usd
        if usd.simcase.integrator.is_integrating() or usd.is_solving():
            raise UniSimError("Stop the dynamic integrator and steady-state solver before this workflow.")

    def _name(self, name: str) -> str:
        matches = [obj["name"] for obj in self.session.list_objects("material_streams")
                   if obj["name"].casefold() == name.casefold()]
        if len(matches) != 1:
            raise UniSimError(f"Expected one main-flowsheet material stream named {name!r}; found {len(matches)}.")
        return matches[0]

    def _condition(self, name: str, field: str) -> Any:
        condition = _private_api.StreamCondition(self.session.usd, name, field)
        if not condition.editable():
            raise UniSimError(f"{name}.{field} must be an editable, already specified variable.")
        finite(condition.read(), f"Original {name}.{field}")
        return condition

    @staticmethod
    def _write_checked(condition: Any, value: float) -> float:
        condition.write(value)
        actual = finite(condition.read(), "Stream readback")
        if not math.isclose(actual, value, rel_tol=1e-8, abs_tol=1e-7):
            raise UniSimError(f"Stream readback {actual} does not match requested value {value}.")
        if not condition.editable():
            raise UniSimError("Variable specification state changed during the write.")
        return actual

    def set_conditions(self, name: str, conditions: dict[str, float]) -> dict[str, Any]:
        if not conditions:
            raise UniSimError("Supply at least one stream condition.")
        requested = {field: validate_condition(field, value) for field, value in conditions.items()}
        self._idle(write=True)
        name = self._name(name)
        variables = {field: self._condition(name, field) for field in requested}
        before = {field: variable.read() for field, variable in variables.items()}
        self.session.usd.solve_hold()
        try:
            actual = {field: self._write_checked(variables[field], value) for field, value in requested.items()}
        except Exception as err:
            try:
                for field, value in before.items():
                    self._write_checked(variables[field], value)
            except Exception as restore:
                raise UniSimError(f"Update failed: {err}. Restoration failed: {restore}. "
                                  "Close and reopen the unsaved case; partial edits may remain.") from err
            raise UniSimError(f"Update failed: {err}. Original specifications restored and verified.") from err
        return {"name": name, "before": before, "after": actual, "verified": True,
                "saved": False, "solved": False, "solver_on_hold": True}

    def _solve(self, timeout_s: int) -> dict[str, Any]:
        """Poll a seconds-based deadline instead of the SDK's minute-based loop."""
        usd = self.session.usd
        started = time.monotonic()
        timed_out = False
        try:
            usd.can_solve = True
            # Like the SDK, allow the solver to start before polling.
            time.sleep(min(0.2, timeout_s))
            while usd.is_solving():
                if time.monotonic() - started >= timeout_s:
                    timed_out = True
                    break
                time.sleep(0.1)
        finally:
            usd.solve_hold()
        stopped = not usd.is_solving()
        if not stopped:
            raise UniSimError("Solver did not stop after hold; cannot safely restore inputs. "
                              "Stop it and reopen the unsaved case.")
        return {"timed_out": timed_out, "is_solving": False, "converged": None,
                "elapsed_s": time.monotonic() - started, "messages": self.session.status_messages()}

    def sensitivity(self, name: str, field: str, values: list[float], output_streams: list[str],
                    timeout_s: int = 60) -> dict[str, Any]:
        if not 1 <= len(values) <= 20 or not 1 <= len(output_streams) <= 20:
            raise UniSimError("Supply 1-20 input values and 1-20 output streams.")
        if isinstance(timeout_s, bool) or not isinstance(timeout_s, int) or not 1 <= timeout_s <= 300:
            raise UniSimError("timeout_s must be an integer between 1 and 300 seconds.")
        values = [validate_condition(field, value) for value in values]
        self._idle(write=True)
        name = self._name(name)
        outputs = list(dict.fromkeys(self._name(output) for output in output_streams))
        variable = self._condition(name, field)
        original = variable.read()
        rows = []
        failure = None
        try:
            for value in values:
                self.session.usd.solve_hold()
                actual = self._write_checked(variable, value)
                solver = self._solve(timeout_s)
                if solver["timed_out"]:
                    rows.append({"input": actual, "solver": solver, "outputs": None})
                    break
                rows.append({"input": actual, "solver": solver,
                             "outputs": [self._read_stream(output) for output in outputs]})
        except Exception as err:
            failure = err
        # Restore input specifications even after failure; never write while solving.
        try:
            self._idle(write=True)
            self.session.usd.solve_hold()
            self._write_checked(variable, original)
        except Exception as restore:
            raise UniSimError(f"Sensitivity restoration failed: {restore}. "
                              "Close and reopen the unsaved case; partial edits may remain.") from failure
        if failure:
            raise UniSimError(f"Sensitivity failed: {failure}. Original input restored and verified; "
                              "outputs require a fresh solve.") from failure
        return {"name": name, "field": field, "rows": rows,
                "requested_points": len(values), "completed_points": sum(not row["solver"]["timed_out"] for row in rows),
                "original_input": original, "input_restored": True, "saved": False,
                "outputs_require_resolve": True, "convergence_verified": False,
                "note": "Stopped solver results are unverified. Original input restored, but calculated "
                        "outputs may still reflect the last scenario; solve again before using current results."}

    def _read_stream(self, name: str) -> dict[str, Any]:
        data = self.session.get_stream(name)
        # Refuse unavailable values rather than treating them as comparison data.
        for key, value in data.items():
            if isinstance(value, dict):
                for component, fraction in value.items():
                    finite(fraction, f"{name}.{key}.{component}")
            elif key != "name":
                finite(value, f"{name}.{key}")
        return data

    def capture(self, label: str, stream_names: list[str], replace: bool = False) -> dict[str, Any]:
        if not label.strip() or len(label) > 100:
            raise UniSimError("label must contain 1-100 characters and cannot be whitespace-only.")
        if label in self.snapshots and not replace:
            raise UniSimError("Snapshot label exists; use replace=true to overwrite it.")
        if label not in self.snapshots and len(self.snapshots) >= 10:
            raise UniSimError("At most 10 snapshots are retained; replace an existing label.")
        if not 1 <= len(stream_names) <= 50:
            raise UniSimError("Supply 1-50 material stream names.")
        self._idle()
        names = list(dict.fromkeys(self._name(name) for name in stream_names))
        data = {"label": label, "case_path": self.session.status()["case_path"],
                "captured_at": datetime.now(timezone.utc).isoformat(), "scope": "main_flowsheet",
                "streams": [self._read_stream(name) for name in sorted(names)],
                "objects": self.session.list_objects("all"), "converged": None,
                "messages": self.session.status_messages()}
        self._idle()
        self.snapshots[label] = copy.deepcopy(data)
        return data

    def compare(self, baseline: str, candidate: str, abs_tolerance: float = 1e-6,
                rel_tolerance: float = 1e-6) -> dict[str, Any]:
        abs_tolerance = finite(abs_tolerance, "abs_tolerance")
        rel_tolerance = finite(rel_tolerance, "rel_tolerance")
        if abs_tolerance < 0 or rel_tolerance < 0:
            raise UniSimError("Comparison tolerances must be non-negative.")
        if baseline not in self.snapshots or candidate not in self.snapshots:
            raise UniSimError("Capture both named snapshots before comparing them.")
        left, right = self.snapshots[baseline], self.snapshots[candidate]
        left_streams = {stream["name"]: stream for stream in left["streams"]}
        right_streams = {stream["name"]: stream for stream in right["streams"]}
        changes = []

        def compare_values(name: str, prefix: str, first: dict, second: dict) -> None:
            for key in sorted(first.keys() | second.keys()):
                field = f"{prefix}{key}"
                a, b = first.get(key), second.get(key)
                if isinstance(a, dict) and isinstance(b, dict):
                    compare_values(name, field + ".", a, b)
                elif a is None or b is None:
                    changes.append({"name": name, "field": field, "baseline": a, "candidate": b, "delta": None})
                elif not math.isclose(a, b, abs_tol=abs_tolerance, rel_tol=rel_tolerance):
                    changes.append({"name": name, "field": field, "baseline": a, "candidate": b, "delta": b - a})

        for name in sorted(left_streams.keys() & right_streams.keys()):
            a = {key: val for key, val in left_streams[name].items() if key != "name"}
            b = {key: val for key, val in right_streams[name].items() if key != "name"}
            compare_values(name, "", a, b)
        # Count inventory records, so duplicate names/types cannot silently collapse.
        from collections import Counter
        first = Counter((obj["name"], obj["type"]) for obj in left["objects"])
        second = Counter((obj["name"], obj["type"]) for obj in right["objects"])
        added = [{"name": name, "type": kind, "count": count} for (name, kind), count in sorted((second - first).items())]
        removed = [{"name": name, "type": kind, "count": count} for (name, kind), count in sorted((first - second).items())]
        only_left = sorted(left_streams.keys() - right_streams.keys())
        only_right = sorted(right_streams.keys() - left_streams.keys())
        return {"baseline": {key: left[key] for key in ("label", "case_path", "captured_at")},
                "candidate": {key: right[key] for key in ("label", "case_path", "captured_at")},
                "abs_tolerance": abs_tolerance, "rel_tolerance": rel_tolerance,
                "changes": changes, "added_objects": added, "removed_objects": removed,
                "streams_only_in_baseline_snapshot": only_left, "streams_only_in_candidate_snapshot": only_right,
                "matches": not (changes or added or removed or only_left or only_right),
                "convergence_verified": False,
                "scope": "Main-flowsheet inventory and explicitly captured material streams; "
                         "snapshot selection differences do not imply stream creation/deletion."}
