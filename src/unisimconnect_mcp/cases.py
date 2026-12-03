"""Finding UniSim Design case files (.usc) in the configured case folders.

Pure file-system code: it never touches UniSim, so it doesn't run on the UniSim worker thread.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

from .session import UniSimError

CASE_SUFFIX = ".usc"


def find_cases(case_dirs: Sequence[Path], name_contains: str = "", limit: int = 200) -> dict[str, Any]:
    """List .usc files under ``case_dirs`` (recursively), newest first."""
    if not case_dirs:
        raise UniSimError(
            "No case folders are configured. Set UNISIM_MCP_CASE_DIRS in the MCP server config, "
            "or pass an absolute path to open_case."
        )
    needle = name_contains.lower()
    found: list[tuple[float, dict[str, Any]]] = []
    missing = []
    for root in case_dirs:
        if not root.is_dir():
            missing.append(str(root))
            continue
        for path in root.rglob(f"*{CASE_SUFFIX}"):
            if needle and needle not in path.name.lower():
                continue
            stat = path.stat()
            found.append((stat.st_mtime, {
                "name": path.name,
                "path": str(path),
                "folder": str(root),
                "size_kb": round(stat.st_size / 1024),
                "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
            }))
    found.sort(key=lambda item: item[0], reverse=True)
    return {
        "cases": [info for _, info in found[:limit]],
        "total_found": len(found),
        "truncated": len(found) > limit,
        "searched_folders": [str(d) for d in case_dirs],
        "missing_folders": missing,
    }


def resolve_case_path(case_path: str, case_dirs: Sequence[Path]) -> Path:
    """Absolute paths pass through; relative ones are looked up in the case folders."""
    path = Path(case_path)
    if path.is_absolute():
        return path
    for root in case_dirs:
        candidate = (root / path).resolve()
        if candidate.is_file():
            return candidate
    raise UniSimError(
        f"{case_path!r} is not an absolute path and was not found in the case folders "
        f"{[str(d) for d in case_dirs]}. Use list_cases to see available cases."
    )
