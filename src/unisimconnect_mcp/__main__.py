"""Entry point: ``unisimconnect-mcp`` or ``python -m unisimconnect_mcp`` (stdio transport)."""

from __future__ import annotations

import logging
import sys

from .config import Settings
from .server import build_server
from .session import UniSimSession


def main() -> None:
    settings = Settings.from_env()
    # stdout carries the MCP protocol; all logging must go to stderr.
    logging.basicConfig(
        stream=sys.stderr,
        level=settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    build_server(UniSimSession(settings)).run("stdio")


if __name__ == "__main__":
    main()
