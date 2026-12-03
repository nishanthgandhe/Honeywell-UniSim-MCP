"""Calls into undocumented parts of ``unisimconnect``.

Everything here reaches past the SDK's public Python API (into ``.app`` or
``._actual``, the underlying .NET objects). Keeping these in one place makes it
easy to hand Honeywell a list of what should become official API.
"""

from __future__ import annotations

from typing import Any


def status_messages(usd: Any) -> list[str]:
    """Solver/status messages of the running application (used by Honeywell's samples)."""
    return [str(m) for m in usd.app.GetStatusMessages().Result]


def setting_value(value: Any) -> Any:
    """Unwrap a generic typed operation's .NET Task property, if present."""
    return value.Result if hasattr(value, "Result") else value


class HeatExchanger:
    """Read-only SDK 2.3.54/R521 exchanger adapter.

    Values are requested in explicit units through the public wrapper. The
    stream-summary wrapper has no name property, so connection names require
    its native UsdMaterialStream.Name. A native null means no connection;
    failures to retrieve it must propagate rather than look disconnected.
    """

    PORTS = {
        "tube_inlet": "TubeSideFeed", "tube_outlet": "TubeSideProduct",
        "shell_inlet": "ShellSideFeed", "shell_outlet": "ShellSideProduct",
    }

    def __init__(self, simcase: Any, name: str) -> None:
        from unisimconnect.usdops import UsdHeatExch

        self.operation = UsdHeatExch(simcase, name)

    def read(self, property_name: str, unit: str) -> Any:
        return self.operation.get_value(property_name, unit)

    def connection(self, port: str) -> str | None:
        summary = getattr(self.operation, "get_" + self.PORTS[port])()
        actual = summary.get_actual_stream() if summary is not None else None
        if actual is None:
            return None
        name = actual.Name
        if name is None or not str(name).strip():
            raise ValueError("Connected stream name is unavailable.")
        return str(name)


class SurgeCurve:
    """SDK 2.3.54/R521 tabular surge-curve adapter.

    The Python wrapper exposes the curve object's moniker but no point API.
    These native paths were verified against K-100 in comploop.usc. Vector
    SetValue reports success without resizing an empty table, so rows must be
    written through indexed variables. UI EditCurveData/Submit messages use a
    separate buffer and must not be mixed with these direct table writes.
    """

    COLUMNS = {
        "speed_rpm": ("Frequency", "per min"),
        "flow_m3_h": ("ActGasFlow", "ACT_m3/h"),
        "head_m": ("Head", "m"),
        "pressure_ratio": ("User", ""),
    }

    def __init__(self, usd: Any, compressor: Any) -> None:
        self.case = usd.simcase._actual
        self.root = compressor.get_moniker("SurgeCurve1").rstrip(":")
        # The generated FlowLimitCurveOption... path incorrectly uses '/' in
        # place of ':'. Use the verified parent variable directly instead.
        parent = compressor.get_moniker("UseSurgeCurve").rsplit(":", 1)[0]
        self.mode_path = parent + ":Selection.506"
        self.flag_paths = {
            "enabled": compressor.get_moniker("UseSurgeCurve"),
            "steady_state_enforce": compressor.get_moniker("SteadyStateEnforceSurgeFlowLimit"),
        }

    def _read(self, path: str, unit: str = "") -> Any:
        return self.case.GetVariable(path).GetValue(unit, False).Result

    def _write(self, path: str, value: float, unit: str = "") -> None:
        from System import Double

        if not self.case.GetVariable(path).SetValue(Double(value), unit, -1, -1).Result:
            raise RuntimeError(f"UniSim rejected a surge-curve write to {path}")

    def read(self) -> dict[str, Any]:
        mode = float(self._read(self.mode_path))
        if mode not in (0, 1):
            raise RuntimeError("The compressor's surge-curve mode is unavailable in this SDK/case.")
        flags = {}
        for key, path in self.flag_paths.items():
            value = float(self._read(path))
            if value not in (0, 1):
                raise RuntimeError(f"The compressor's {key} setting is unavailable.")
            flags[key] = bool(value)
        columns = {}
        for key, (variable_type, unit) in self.COLUMNS.items():
            path = f"{self.root}:{variable_type}.100.[]"
            variable = self.case.GetVariable(path)
            dimensions = variable.GetDimensions().Result
            if dimensions.Item1 != 1 or dimensions.Item2 < 0:
                raise RuntimeError("The surge table has unsupported dimensions.")
            if dimensions.Item2 == 0:
                columns[key] = []
                continue
            raw = self._read(path, unit)
            values = list(raw) if hasattr(raw, "__iter__") else [raw]
            if len(values) != dimensions.Item2:
                raise RuntimeError("The surge table's dimensions do not match its values.")
            columns[key] = [None if float(v) == -32767.0 else float(v) for v in values]
        return {"basis": "speed" if mode == 0 else "head", **flags, "columns": columns}

    def replace(self, state: dict[str, Any]) -> None:
        """Replace actual curve data; the caller holds the solver and verifies."""
        for path in self.flag_paths.values():
            self._write(path, 0)
        self._write(self.mode_path, 0 if state["basis"] == "speed" else 1)
        self.case.SendViewableMessage(self.root, "DeleteAllData").Result
        # Establish the complete row count before filling the remaining columns.
        columns = state["columns"]
        for key, (variable_type, unit) in self.COLUMNS.items():
            for index, value in enumerate(columns[key]):
                if value is not None:
                    self._write(f"{self.root}:{variable_type}.100.{index}", value, unit)
        for key, path in self.flag_paths.items():
            self._write(path, float(state[key]))

    @staticmethod
    def describe(name: str, state: dict[str, Any]) -> dict[str, Any]:
        columns = state["columns"]
        count = max((len(values) for values in columns.values()), default=0)
        points = [
            {key: values[i] if i < len(values) else None for key, values in columns.items()}
            for i in range(count)
        ]
        return {
            "name": name, "basis": state["basis"], "enabled": state["enabled"],
            "steady_state_enforce": state["steady_state_enforce"],
            "point_count": count, "points": points,
            "units": {"speed_rpm": "rpm", "flow_m3_h": "actual m3/h", "head_m": "m", "pressure_ratio": "dimensionless"},
        }


class StreamCondition:
    """Await native variable writes and inspect specification state (SDK 2.3.54)."""

    FIELDS = {
        "temperature_C": ("Temperature", "C"),
        "pressure_kPa": ("Pressure", "kPa"),
        "molar_flow_kgmole_h": ("MolarFlow", "kgmole/h"),
    }

    def __init__(self, usd: Any, name: str, field: str) -> None:
        from unisimconnect.usdops import UsdProcessStream

        self.operation = UsdProcessStream(usd.simcase, name)
        self.property, self.unit = self.FIELDS[field]
        self.variable = usd.simcase._actual.GetVariable(self.operation.get_moniker(self.property))

    def editable(self) -> bool:
        # Only existing specifications are supported, so restoring does not turn
        # a formerly calculated value into a new specification.
        return self.operation.can_set(self.property) and int(self.variable.State().Result) == 1

    def read(self) -> float:
        return float(self.variable.GetValue(self.unit, False).Result)

    def write(self, value: float) -> None:
        from System import Double

        if not self.variable.SetValue(Double(value), self.unit, -1, -1).Result:
            raise RuntimeError("UniSim rejected the stream-condition write.")
