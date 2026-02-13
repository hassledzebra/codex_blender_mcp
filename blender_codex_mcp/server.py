from __future__ import annotations

from pathlib import Path
from textwrap import dedent

from mcp.server.fastmcp import FastMCP

from .addon_client import AddonClientError, AddonEndpoint, request as addon_request
from .blender_runner import BlenderRunnerError, extract_json_marker, run_blender_python
from .config import load_settings

mcp = FastMCP("blender-codex-mcp")
settings = load_settings()


def _tool_error(message: str, *, details: dict | None = None) -> dict:
    return {
        "ok": False,
        "error": message,
        "details": details or {},
    }


def _use_addon_mode() -> bool:
    return settings.mode == "addon"


def _addon_call(command: str, **kwargs) -> dict:
    endpoint = AddonEndpoint(
        host=settings.addon_host,
        port=settings.addon_port,
        timeout_seconds=settings.timeout_seconds,
    )
    payload = {"command": command, "args": kwargs}
    try:
        response = addon_request(endpoint, payload)
    except AddonClientError as exc:
        return _tool_error(str(exc))
    return response


@mcp.tool()
def blender_ping() -> dict:
    if _use_addon_mode():
        response = _addon_call("ping")
        if response.get("ok"):
            response["name"] = "blender-codex-mcp"
            response["transport"] = "addon"
        return response
    return {
        "ok": True,
        "name": "blender-codex-mcp",
        "transport": "subprocess",
    }


@mcp.tool()
def blender_version() -> dict:
    if _use_addon_mode():
        return _addon_call("version")
    try:
        result = run_blender_python(
            blender_path=settings.blender_path,
            timeout_seconds=settings.timeout_seconds,
            python_source=dedent(
                """
                import bpy
                print(bpy.app.version_string)
                """
            ),
        )
    except BlenderRunnerError as exc:
        return _tool_error(str(exc))
    payload = result.to_dict()
    if not payload["ok"]:
        return _tool_error("Failed to read Blender version.", details=payload)
    output_lines = [line.strip() for line in (result.stdout or "").splitlines() if line.strip()]
    version = ""
    for line in output_lines:
        if line.lower().startswith("blender ") or line[0].isdigit():
            version = line
            break
    return {
        "ok": True,
        "version": version,
        "raw": payload,
    }


@mcp.tool()
def blender_exec_python(
    python_code: str,
    blend_file: str | None = None,
    timeout_seconds: int | None = None,
) -> dict:
    if _use_addon_mode():
        if blend_file:
            open_response = _addon_call("open_file", blend_file=blend_file)
            if not open_response.get("ok"):
                return open_response
        return _addon_call("exec_python", python_code=python_code, timeout_seconds=timeout_seconds)
    try:
        result = run_blender_python(
            blender_path=settings.blender_path,
            timeout_seconds=timeout_seconds or settings.timeout_seconds,
            blend_file=blend_file,
            python_source=python_code,
        )
    except BlenderRunnerError as exc:
        return _tool_error(str(exc))
    return result.to_dict()


@mcp.tool()
def blender_scene_info(blend_file: str | None = None) -> dict:
    if _use_addon_mode():
        if blend_file:
            open_response = _addon_call("open_file", blend_file=blend_file)
            if not open_response.get("ok"):
                return open_response
        return _addon_call("scene_info")

    script = dedent(
        """
        import json
        import bpy

        payload = {
            "scene_name": bpy.context.scene.name,
            "frame_current": bpy.context.scene.frame_current,
            "object_count": len(bpy.data.objects),
            "objects": [
                {
                    "name": obj.name,
                    "type": obj.type,
                    "location": list(obj.location),
                    "rotation_euler": list(obj.rotation_euler),
                    "scale": list(obj.scale),
                }
                for obj in bpy.data.objects
            ],
        }
        print("__MCP_JSON_START__")
        print(json.dumps(payload))
        print("__MCP_JSON_END__")
        """
    )
    try:
        result = run_blender_python(
            blender_path=settings.blender_path,
            timeout_seconds=settings.timeout_seconds,
            blend_file=blend_file,
            python_source=script,
        )
    except BlenderRunnerError as exc:
        return _tool_error(str(exc))

    if result.return_code != 0 or result.timed_out:
        return _tool_error("Blender scene info command failed.", details=result.to_dict())
    try:
        payload = extract_json_marker(
            result.stdout,
            start="__MCP_JSON_START__",
            end="__MCP_JSON_END__",
        )
    except BlenderRunnerError as exc:
        return _tool_error(str(exc), details=result.to_dict())
    return {"ok": True, "scene": payload, "raw": result.to_dict()}


@mcp.tool()
def blender_add_primitive(
    primitive: str = "cube",
    size: float = 2.0,
    location_x: float = 0.0,
    location_y: float = 0.0,
    location_z: float = 0.0,
    object_name: str | None = None,
    blend_file: str | None = None,
    save_path: str | None = None,
) -> dict:
    if _use_addon_mode():
        if blend_file:
            open_response = _addon_call("open_file", blend_file=blend_file)
            if not open_response.get("ok"):
                return open_response
        response = _addon_call(
            "add_primitive",
            primitive=primitive,
            size=float(size),
            location_x=float(location_x),
            location_y=float(location_y),
            location_z=float(location_z),
            object_name=object_name,
        )
        if save_path and response.get("ok"):
            save_response = _addon_call("save_file", save_path=save_path)
            if not save_response.get("ok"):
                return save_response
            response["save"] = save_response
        return response

    primitive_normalized = primitive.strip().lower()
    primitive_calls = {
        "cube": "bpy.ops.mesh.primitive_cube_add(size={s}, location={loc})",
        "plane": "bpy.ops.mesh.primitive_plane_add(size={s}, location={loc})",
        "uv_sphere": "bpy.ops.mesh.primitive_uv_sphere_add(radius={r}, location={loc})",
        "ico_sphere": "bpy.ops.mesh.primitive_ico_sphere_add(radius={r}, location={loc})",
        "cylinder": "bpy.ops.mesh.primitive_cylinder_add(radius={r}, depth={s}, location={loc})",
        "cone": "bpy.ops.mesh.primitive_cone_add(radius1={r}, depth={s}, location={loc})",
        "torus": "bpy.ops.mesh.primitive_torus_add(major_radius={r}, minor_radius={mr}, location={loc})",
    }
    if primitive_normalized not in primitive_calls:
        return _tool_error(
            "Unsupported primitive type.",
            details={"supported": sorted(primitive_calls.keys())},
        )

    safe_name = (object_name or "").replace("\\", "\\\\").replace("'", "\\'")
    save_stmt = ""
    if save_path:
        resolved_save = Path(save_path).expanduser().resolve()
        save_stmt = f"bpy.ops.wm.save_as_mainfile(filepath=r'{resolved_save}')"

    size_value = float(size)
    radius_value = size_value / 2.0
    minor_radius_value = max(size_value / 8.0, 0.001)
    location = (float(location_x), float(location_y), float(location_z))
    op_call = primitive_calls[primitive_normalized].format(
        s=size_value,
        r=radius_value,
        mr=minor_radius_value,
        loc=location,
    )

    script = dedent(
        f"""
        import bpy
        {op_call}
        if bpy.context.active_object and '{safe_name}':
            bpy.context.active_object.name = '{safe_name}'
        {save_stmt}
        print("primitive_added")
        """
    )
    try:
        result = run_blender_python(
            blender_path=settings.blender_path,
            timeout_seconds=settings.timeout_seconds,
            blend_file=blend_file,
            python_source=script,
        )
    except BlenderRunnerError as exc:
        return _tool_error(str(exc))
    return result.to_dict()


@mcp.tool()
def blender_open_file(blend_file: str) -> dict:
    if _use_addon_mode():
        return _addon_call("open_file", blend_file=blend_file)
    path = Path(blend_file).expanduser().resolve()
    if not path.exists():
        return _tool_error("Blend file does not exist.", details={"path": str(path)})
    return blender_scene_info(blend_file=str(path))


@mcp.tool()
def blender_save_file(save_path: str, blend_file: str | None = None) -> dict:
    if _use_addon_mode():
        if blend_file:
            open_response = _addon_call("open_file", blend_file=blend_file)
            if not open_response.get("ok"):
                return open_response
        return _addon_call("save_file", save_path=save_path)

    resolved_save = Path(save_path).expanduser().resolve()
    script = f"import bpy; bpy.ops.wm.save_as_mainfile(filepath=r'{resolved_save}'); print('saved')"
    try:
        result = run_blender_python(
            blender_path=settings.blender_path,
            timeout_seconds=settings.timeout_seconds,
            blend_file=blend_file,
            python_source=script,
        )
    except BlenderRunnerError as exc:
        return _tool_error(str(exc))
    return result.to_dict()


@mcp.tool()
def blender_capture_viewport(save_path: str | None = None) -> dict:
    if _use_addon_mode():
        response = _addon_call("viewport_snapshot", save_path=save_path)
        if response.get("ok"):
            return response
        error = str(response.get("error", ""))
        if "Unknown command" not in error:
            return response

        fallback_path = str(Path(save_path).expanduser().resolve()) if save_path else ""
        fallback_script = dedent(
            f"""
            import bpy
            import tempfile

            p = r"{fallback_path}"
            if not p:
                p = bpy.path.abspath("//") if bpy.data.filepath else tempfile.gettempdir()
                if not (p.endswith("/") or p.endswith("\\\\")):
                    p = p + "/"
                p = p + "codex_viewport_snapshot.png"

            old_path = bpy.context.scene.render.filepath
            old_format = bpy.context.scene.render.image_settings.file_format
            bpy.context.scene.render.filepath = p
            bpy.context.scene.render.image_settings.file_format = "PNG"

            ctx = None
            for window in bpy.context.window_manager.windows:
                screen = window.screen
                for area in screen.areas:
                    if area.type != "VIEW_3D":
                        continue
                    region = next((r for r in area.regions if r.type == "WINDOW"), None)
                    if region is None:
                        continue
                    ctx = {{"window": window, "screen": screen, "area": area, "region": region}}
                    break
                if ctx is not None:
                    break

            if ctx is None:
                bpy.context.scene.render.filepath = old_path
                bpy.context.scene.render.image_settings.file_format = old_format
                result = {{"ok": False, "error": "No VIEW_3D area found to capture viewport."}}
            else:
                with bpy.context.temp_override(**ctx):
                    bpy.ops.render.opengl(write_still=True, view_context=True)
                bpy.context.scene.render.filepath = old_path
                bpy.context.scene.render.image_settings.file_format = old_format
                result = {{"ok": True, "save_path": p}}
            """
        )
        exec_response = blender_exec_python(fallback_script)
        if exec_response.get("ok") and isinstance(exec_response.get("result"), dict):
            return exec_response["result"]
        return exec_response
    return _tool_error("Viewport capture is only available in addon mode.")


def main() -> None:
    try:
        mcp.run(transport="stdio")
    except TypeError:
        mcp.run()


if __name__ == "__main__":
    main()
