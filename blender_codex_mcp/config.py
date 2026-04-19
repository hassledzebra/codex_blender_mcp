from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    blender_path: str
    timeout_seconds: int
    mode: str
    addon_host: str
    addon_port: int
    polyhaven_user_agent: str


def load_settings() -> Settings:
    timeout_raw = os.getenv("BLENDER_TIMEOUT_SECONDS", "60").strip()
    try:
        timeout_seconds = max(1, int(timeout_raw))
    except ValueError:
        timeout_seconds = 60

    addon_port_raw = os.getenv("BLENDER_ADDON_PORT", "9877").strip()
    try:
        addon_port = int(addon_port_raw)
    except ValueError:
        addon_port = 9877
    addon_port = min(65535, max(1, addon_port))

    return Settings(
        blender_path=os.getenv("BLENDER_PATH", "blender").strip() or "blender",
        timeout_seconds=timeout_seconds,
        mode=os.getenv("BLENDER_MCP_MODE", "addon").strip().lower() or "addon",
        addon_host=os.getenv("BLENDER_ADDON_HOST", "127.0.0.1").strip() or "127.0.0.1",
        addon_port=addon_port,
        polyhaven_user_agent=(
            os.getenv(
                "BLENDER_POLYHAVEN_USER_AGENT",
                "blender-codex-mcp/0.1.0 (contact: local-codex-user)",
            ).strip()
            or "blender-codex-mcp/0.1.0 (contact: local-codex-user)"
        ),
    )
