from __future__ import annotations

import json
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path


class BlenderRunnerError(RuntimeError):
    pass


@dataclass
class BlenderResult:
    command: list[str]
    return_code: int
    stdout: str
    stderr: str
    timed_out: bool

    def to_dict(self) -> dict:
        return {
            "command": self.command,
            "return_code": self.return_code,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "timed_out": self.timed_out,
            "ok": self.return_code == 0 and not self.timed_out,
        }


def _build_command(blender_path: str, script_path: Path, blend_file: str | None) -> list[str]:
    command = [blender_path, "--background", "--python-exit-code", "1"]
    if blend_file:
        command.append(str(Path(blend_file).expanduser().resolve()))
    else:
        command.append("--factory-startup")
    command.extend(["--python", str(script_path)])
    return command


def run_blender_python(
    *,
    blender_path: str,
    python_source: str,
    timeout_seconds: int,
    blend_file: str | None = None,
) -> BlenderResult:
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as script_file:
        script_file.write(python_source)
        script_path = Path(script_file.name)

    command = _build_command(blender_path, script_path, blend_file)
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
        return BlenderResult(
            command=command,
            return_code=completed.returncode,
            stdout=completed.stdout,
            stderr=completed.stderr,
            timed_out=False,
        )
    except FileNotFoundError as exc:
        raise BlenderRunnerError(
            f"Blender executable was not found at '{blender_path}'. "
            "Set BLENDER_PATH to your Blender binary."
        ) from exc
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout if isinstance(exc.stdout, str) else ""
        stderr = exc.stderr if isinstance(exc.stderr, str) else ""
        return BlenderResult(
            command=command,
            return_code=-1,
            stdout=stdout,
            stderr=stderr,
            timed_out=True,
        )
    finally:
        try:
            script_path.unlink(missing_ok=True)
        except OSError:
            pass


def extract_json_marker(stdout: str, *, start: str, end: str) -> dict:
    start_idx = stdout.find(start)
    end_idx = stdout.find(end)
    if start_idx == -1 or end_idx == -1 or end_idx <= start_idx:
        raise BlenderRunnerError("Could not find JSON marker block in Blender output.")
    payload = stdout[start_idx + len(start) : end_idx].strip()
    try:
        return json.loads(payload)
    except json.JSONDecodeError as exc:
        raise BlenderRunnerError("Blender returned malformed JSON payload.") from exc
