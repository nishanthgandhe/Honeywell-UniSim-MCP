"""Parsing and validation for feature #11's Excel table input.

Headers carry the units: actual inlet flow in m3/h, speed in rpm, head in m.
No Excel process or language model is needed to parse copied TSV/CSV cells.
"""

from __future__ import annotations

import csv
import io
import math
from typing import Any


def parse_table(table: str) -> tuple[str, list[dict[str, float]]]:
    """Accept two named columns, in either order, with at least two points."""
    if len(table) > 200_000:
        raise ValueError("Table is too large; at most 1000 points are supported.")
    rows = [row for row in csv.reader(io.StringIO(table.strip()), delimiter="\t" if "\t" in table else ",")
            if any(cell.strip() for cell in row)]
    if not rows:
        raise ValueError("Provide an Excel TSV or CSV table with a header row.")
    header = [cell.strip().lower().lstrip("\ufeff") for cell in rows[0]]
    if len(header) != 2 or set(header) not in (
        {"speed_rpm", "flow_m3_h"}, {"head_m", "flow_m3_h"},
    ):
        raise ValueError("Headers must be speed_rpm,flow_m3_h or head_m,flow_m3_h (tabs also accepted).")
    if not 2 <= len(rows) - 1 <= 1000:
        raise ValueError("Provide between 2 and 1000 data rows.")
    points: list[dict[str, float]] = []
    for row_number, row in enumerate(rows[1:], 2):
        if len(row) != 2:
            raise ValueError(f"Row {row_number} must contain exactly two values.")
        try:
            point = dict(zip(header, (float(cell.strip()) for cell in row)))
        except ValueError as err:
            raise ValueError(f"Row {row_number} must contain numbers; omit thousands separators.") from err
        if any(not math.isfinite(value) or value <= 0 for value in point.values()):
            raise ValueError(f"Row {row_number} must contain finite, positive values.")
        points.append(point)
    axis = "speed_rpm" if "speed_rpm" in header else "head_m"
    for key in (axis, "flow_m3_h"):
        differences = [b[key] - a[key] for a, b in zip(points, points[1:])]
        if not (all(d > 0 for d in differences) or all(d < 0 for d in differences)):
            raise ValueError(f"{key} must be strictly monotonic, with no duplicates.")
    return ("speed" if axis == "speed_rpm" else "head"), points


def equivalent(left: Any, right: Any) -> bool:
    """Compare a curve snapshot/readback without treating empty cells as zero."""
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(equivalent(left[k], right[k]) for k in left)
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(equivalent(a, b) for a, b in zip(left, right))
    if isinstance(left, (float, int)) and isinstance(right, (float, int)):
        return math.isclose(left, right, rel_tol=1e-9, abs_tol=1e-6)
    return left == right
