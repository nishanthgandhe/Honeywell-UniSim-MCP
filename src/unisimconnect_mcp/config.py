"""Server settings, read from environment variables.

``UNISIM_MCP_CASE_DIRS`` lists the folders searched for .usc case files.

Local mode (default) launches UniSim Design on this machine. Setting
``UNISIM_MCP_REMOTE_URL`` switches to a remote SimServer, which also needs the
username/password/order-key credentials.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping


def _flag(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    visible: bool = False
    read_only: bool = False
    log_level: str = "INFO"
    remote_url: str | None = None
    username: str | None = None
    password: str | None = None
    order_key: str | None = None
    case_dirs: tuple[Path, ...] = ()

    @property
    def use_remote(self) -> bool:
        return self.remote_url is not None

    @property
    def credentials(self) -> tuple[str, str, str]:
        return (self.username or "", self.password or "", self.order_key or "")

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if env is None else env
        settings = cls(
            visible=_flag(env.get("UNISIM_MCP_VISIBLE")),
            read_only=_flag(env.get("UNISIM_MCP_READ_ONLY")),
            log_level=env.get("UNISIM_MCP_LOG_LEVEL", "INFO").upper(),
            remote_url=env.get("UNISIM_MCP_REMOTE_URL") or None,
            username=env.get("UNISIM_MCP_USERNAME") or None,
            password=env.get("UNISIM_MCP_PASSWORD") or None,
            order_key=env.get("UNISIM_MCP_ORDER_KEY") or None,
            # os.pathsep-separated (";" on Windows); relative entries resolve against the working dir.
            case_dirs=tuple(
                Path(p).resolve() for p in env.get("UNISIM_MCP_CASE_DIRS", "").split(os.pathsep) if p.strip()
            ),
        )
        if settings.use_remote and not (settings.username and settings.password):
            raise ValueError(
                "UNISIM_MCP_REMOTE_URL is set, so UNISIM_MCP_USERNAME and "
                "UNISIM_MCP_PASSWORD are required"
            )
        return settings
