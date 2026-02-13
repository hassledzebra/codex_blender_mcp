from __future__ import annotations

import json
import socket
from dataclasses import dataclass


class AddonClientError(RuntimeError):
    pass


@dataclass(frozen=True)
class AddonEndpoint:
    host: str
    port: int
    timeout_seconds: int


def request(endpoint: AddonEndpoint, payload: dict) -> dict:
    encoded = (json.dumps(payload) + "\n").encode("utf-8")
    try:
        with socket.create_connection((endpoint.host, endpoint.port), timeout=endpoint.timeout_seconds) as sock:
            sock.settimeout(endpoint.timeout_seconds)
            sock.sendall(encoded)
            chunks: list[bytes] = []
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                chunks.append(chunk)
                if b"\n" in chunk:
                    break
    except OSError as exc:
        raise AddonClientError(
            f"Could not connect to Blender addon at {endpoint.host}:{endpoint.port}. "
            "Enable and start the Codex Blender MCP addon in Blender."
        ) from exc

    raw = b"".join(chunks).decode("utf-8", errors="replace").strip()
    if not raw:
        raise AddonClientError("Addon returned an empty response.")

    first_line = raw.splitlines()[0]
    try:
        response = json.loads(first_line)
    except json.JSONDecodeError as exc:
        raise AddonClientError("Addon returned malformed JSON.") from exc

    if not isinstance(response, dict):
        raise AddonClientError("Addon response is not a JSON object.")
    return response
