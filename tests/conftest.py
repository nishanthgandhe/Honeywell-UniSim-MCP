from __future__ import annotations

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SAMPLES_DIR = REPO_ROOT / "unisim_sdk" / "samples"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def pytest_collection_modifyitems(config, items):
    # The UniSim Connect SDK is proprietary and not on PyPI, so hosted CI runs
    # without it. Skip tests that genuinely need it instead of failing them.
    import importlib.util

    if importlib.util.find_spec("unisimconnect") is not None:
        return
    skip = pytest.mark.skip(reason="unisimconnect SDK not installed")
    for item in items:
        if "sdk" in item.keywords:
            item.add_marker(skip)
