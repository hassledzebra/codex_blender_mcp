bl_info = {
    "name": "Codex Blender MCP Bridge",
    "author": "Codex",
    "version": (0, 1, 0),
    "blender": (4, 0, 0),
    "location": "View3D > Sidebar > Codex MCP",
    "description": "Realtime MCP bridge for Codex to control live Blender scenes over TCP.",
    "category": "System",
}

import json
import math
import socket
import tempfile
import traceback
from dataclasses import dataclass
from pathlib import Path

import bpy
from bpy.props import IntProperty, PointerProperty, StringProperty
from bpy.types import Operator, Panel, PropertyGroup
from mathutils import Vector


@dataclass
class _State:
    server_socket: socket.socket | None = None
    running: bool = False


_STATE = _State()


def _json_safe(value):
    try:
        json.dumps(value)
        return value
    except Exception:
        return str(value)


def _vector3(value) -> list[float]:
    return [float(v) for v in value]


def _object_bounds(obj) -> dict | None:
    if not hasattr(obj, "bound_box") or obj.type in {"LIGHT", "CAMERA"}:
        return None
    try:
        corners = [obj.matrix_world @ Vector(corner) for corner in obj.bound_box]
    except Exception:
        return None
    mins = [min(c[i] for c in corners) for i in range(3)]
    maxs = [max(c[i] for c in corners) for i in range(3)]
    return {"min": [float(v) for v in mins], "max": [float(v) for v in maxs]}


def _object_payload(obj) -> dict:
    return {
        "name": obj.name,
        "type": obj.type,
        "location": _vector3(obj.location),
        "rotation_euler": _vector3(obj.rotation_euler),
        "scale": _vector3(obj.scale),
        "dimensions": _vector3(obj.dimensions),
        "visible_viewport": not obj.hide_get() and not obj.hide_viewport,
        "visible_render": not obj.hide_render,
        "collections": [col.name for col in obj.users_collection],
        "bounds_world": _object_bounds(obj),
    }


def _scene_payload() -> dict:
    return {
        "scene_name": bpy.context.scene.name,
        "frame_current": bpy.context.scene.frame_current,
        "object_count": len(bpy.data.objects),
        "active_object": bpy.context.active_object.name if bpy.context.active_object else None,
        "objects": [_object_payload(obj) for obj in bpy.data.objects],
    }


def _add_primitive(args: dict) -> dict:
    primitive = str(args.get("primitive", "cube")).strip().lower()
    size = float(args.get("size", 2.0))
    lx = float(args.get("location_x", 0.0))
    ly = float(args.get("location_y", 0.0))
    lz = float(args.get("location_z", 0.0))
    name = args.get("object_name")
    location = (lx, ly, lz)
    radius = max(size / 2.0, 0.001)
    minor_radius = max(size / 8.0, 0.001)

    if primitive == "cube":
        bpy.ops.mesh.primitive_cube_add(size=size, location=location)
    elif primitive == "plane":
        bpy.ops.mesh.primitive_plane_add(size=size, location=location)
    elif primitive == "uv_sphere":
        bpy.ops.mesh.primitive_uv_sphere_add(radius=radius, location=location)
    elif primitive == "ico_sphere":
        bpy.ops.mesh.primitive_ico_sphere_add(radius=radius, location=location)
    elif primitive == "cylinder":
        bpy.ops.mesh.primitive_cylinder_add(radius=radius, depth=size, location=location)
    elif primitive == "cone":
        bpy.ops.mesh.primitive_cone_add(radius1=radius, depth=size, location=location)
    elif primitive == "torus":
        bpy.ops.mesh.primitive_torus_add(major_radius=radius, minor_radius=minor_radius, location=location)
    else:
        return {"ok": False, "error": "Unsupported primitive.", "details": {"primitive": primitive}}

    if name and bpy.context.active_object:
        bpy.context.active_object.name = str(name)
    return {"ok": True, "object_name": bpy.context.active_object.name if bpy.context.active_object else None}


def _resolve_view3d_context(index: int = 0) -> dict | None:
    matches: list[dict] = []
    for window in bpy.context.window_manager.windows:
        screen = window.screen
        for area in screen.areas:
            if area.type != "VIEW_3D":
                continue
            region = next((r for r in area.regions if r.type == "WINDOW"), None)
            space = next((s for s in area.spaces if s.type == "VIEW_3D"), None)
            if region is None or space is None:
                continue
            matches.append(
                {
                    "window": window,
                    "screen": screen,
                    "area": area,
                    "region": region,
                    "space_data": space,
                }
            )
    if not matches:
        return None
    safe_index = max(0, min(index, len(matches) - 1))
    return matches[safe_index]


def _coerce_triplet(args: dict, prefix: str, default: tuple[float, float, float]) -> tuple[float, float, float]:
    if prefix in args and isinstance(args[prefix], (list, tuple)) and len(args[prefix]) == 3:
        return tuple(float(v) for v in args[prefix])
    return (
        float(args.get(f"{prefix}_x", default[0])),
        float(args.get(f"{prefix}_y", default[1])),
        float(args.get(f"{prefix}_z", default[2])),
    )


def _ensure_camera(name: str):
    camera = bpy.data.objects.get(name)
    if camera is not None and camera.type == "CAMERA":
        return camera
    camera_data = bpy.data.cameras.new(name)
    camera = bpy.data.objects.new(name, camera_data)
    bpy.context.scene.collection.objects.link(camera)
    return camera


def _look_at(obj, target: Vector) -> None:
    direction = target - obj.location
    if direction.length == 0:
        return
    obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()


def _configure_camera(args: dict) -> dict:
    camera_name = str(args.get("camera_name", "CodexMCP_Camera")).strip() or "CodexMCP_Camera"
    camera = _ensure_camera(camera_name)
    camera.location = _coerce_triplet(args, "location", tuple(camera.location))
    camera.data.lens = float(args.get("lens", camera.data.lens))
    camera_type = str(args.get("camera_type", camera.data.type)).strip().upper() or camera.data.type
    if camera_type in {"PERSP", "ORTHO", "PANO"}:
        camera.data.type = camera_type
    if camera.data.type == "ORTHO" and "ortho_scale" in args:
        camera.data.ortho_scale = float(args.get("ortho_scale", camera.data.ortho_scale))
    target_name = str(args.get("target_object_name", "")).strip()
    if target_name:
        target_obj = bpy.data.objects.get(target_name)
        if target_obj is not None:
            _look_at(camera, target_obj.matrix_world.translation.copy())
    elif any(key in args for key in ("target", "target_x", "target_y", "target_z")):
        _look_at(camera, Vector(_coerce_triplet(args, "target", (0.0, 0.0, 0.0))))
    if bool(args.get("set_active", True)):
        bpy.context.scene.camera = camera
    bpy.context.view_layer.update()
    return {"ok": True, "camera": _object_payload(camera)}


def _set_visibility(args: dict) -> dict:
    raw_names = args.get("object_names", [])
    if isinstance(raw_names, str):
        object_names = [raw_names]
    elif isinstance(raw_names, list):
        object_names = [str(name) for name in raw_names]
    else:
        object_names = []
    requested = set(object_names)
    isolate = bool(args.get("isolate", True))
    hidden = bool(args.get("hidden", False))
    keep_cameras_lights = bool(args.get("keep_cameras_lights", True))
    changed: list[str] = []
    missing = sorted(name for name in requested if bpy.data.objects.get(name) is None)

    for obj in bpy.data.objects:
        if keep_cameras_lights and obj.type in {"CAMERA", "LIGHT"}:
            continue
        if isolate:
            new_hidden = obj.name not in requested
        elif obj.name in requested:
            new_hidden = hidden
        else:
            continue
        obj.hide_set(new_hidden)
        obj.hide_viewport = new_hidden
        obj.hide_render = new_hidden
        changed.append(obj.name)
    bpy.context.view_layer.update()
    return {"ok": True, "changed_objects": changed, "missing_objects": missing}


def _render_snapshot(args: dict) -> dict:
    save_path = str(args.get("save_path", "")).strip()
    if not save_path:
        root = bpy.path.abspath("//") if bpy.data.filepath else tempfile.gettempdir()
        save_path = str(Path(root) / "codex_render_snapshot.png")

    include_objects = args.get("include_objects", [])
    if isinstance(include_objects, str):
        include_objects = [include_objects]
    if include_objects:
        visibility_response = _set_visibility(
            {
                "object_names": [str(name) for name in include_objects],
                "isolate": True,
                "keep_cameras_lights": True,
            }
        )
        if not visibility_response.get("ok"):
            return visibility_response

    if any(
        key in args
        for key in (
            "camera_name",
            "location",
            "location_x",
            "location_y",
            "location_z",
            "target",
            "target_x",
            "target_y",
            "target_z",
            "target_object_name",
            "lens",
            "camera_type",
            "ortho_scale",
        )
    ):
        camera_response = _configure_camera(args)
        if not camera_response.get("ok"):
            return camera_response

    render_mode = str(args.get("render_mode", "viewport")).strip().lower() or "viewport"
    output_path = Path(save_path).expanduser().resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    save_path = str(output_path)

    scene = bpy.context.scene
    old_path = scene.render.filepath
    old_format = scene.render.image_settings.file_format
    old_res_x = scene.render.resolution_x
    old_res_y = scene.render.resolution_y
    old_engine = scene.render.engine
    old_transparent = scene.render.film_transparent

    scene.render.filepath = save_path
    scene.render.image_settings.file_format = "PNG"
    scene.render.resolution_x = int(args.get("resolution_x", old_res_x))
    scene.render.resolution_y = int(args.get("resolution_y", old_res_y))
    scene.render.film_transparent = bool(args.get("transparent_background", old_transparent))
    bpy.context.view_layer.update()

    try:
        if render_mode == "viewport":
            view_context = _resolve_view3d_context(int(args.get("view_index", 0)))
            if view_context is None:
                return {"ok": False, "error": "No VIEW_3D area found to capture viewport."}
            space = view_context["space_data"]
            region_3d = space.region_3d
            old_view_perspective = region_3d.view_perspective
            old_shading_type = space.shading.type
            old_color_type = getattr(space.shading, "color_type", None)
            old_xray = getattr(space.shading, "show_xray", None)
            old_xray_alpha = getattr(space.shading, "xray_alpha", None)
            try:
                region_3d.view_perspective = "CAMERA"
                space.shading.type = str(args.get("shading_type", "SOLID")).strip().upper()
                if hasattr(space.shading, "color_type"):
                    space.shading.color_type = str(args.get("color_type", "MATERIAL")).strip().upper()
                if hasattr(space.shading, "show_xray") and "xray_alpha" in args:
                    space.shading.show_xray = True
                if hasattr(space.shading, "xray_alpha") and "xray_alpha" in args:
                    space.shading.xray_alpha = float(args.get("xray_alpha", old_xray_alpha if old_xray_alpha is not None else 0.5))
                with bpy.context.temp_override(**view_context):
                    bpy.ops.render.opengl(write_still=True, view_context=True)
            finally:
                region_3d.view_perspective = old_view_perspective
                space.shading.type = old_shading_type
                if hasattr(space.shading, "color_type") and old_color_type is not None:
                    space.shading.color_type = old_color_type
                if hasattr(space.shading, "show_xray") and old_xray is not None:
                    space.shading.show_xray = old_xray
                if hasattr(space.shading, "xray_alpha") and old_xray_alpha is not None:
                    space.shading.xray_alpha = old_xray_alpha
            return {"ok": True, "save_path": save_path, "capture_method": "viewport", "camera": scene.camera.name if scene.camera else None}

        engine = {"workbench": "BLENDER_WORKBENCH", "eevee": "BLENDER_EEVEE", "cycles": "CYCLES"}.get(render_mode, old_engine)
        scene.render.engine = engine
        bpy.ops.render.render(write_still=True)
        return {"ok": True, "save_path": save_path, "capture_method": "render", "render_engine": scene.render.engine, "camera": scene.camera.name if scene.camera else None}
    finally:
        scene.render.filepath = old_path
        scene.render.image_settings.file_format = old_format
        scene.render.resolution_x = old_res_x
        scene.render.resolution_y = old_res_y
        scene.render.engine = old_engine
        scene.render.film_transparent = old_transparent


def _execute_command(command: str, args: dict) -> dict:
    if command == "ping":
        return {"ok": True, "message": "addon_alive"}
    if command == "version":
        return {
            "ok": True,
            "version": bpy.app.version_string,
            "build": bpy.app.build_hash.decode("utf-8", errors="ignore"),
        }
    if command == "scene_info":
        return {"ok": True, "scene": _scene_payload()}
    if command == "open_file":
        blend_file = str(args.get("blend_file", "")).strip()
        if not blend_file:
            return {"ok": False, "error": "Missing blend_file."}
        result = bpy.ops.wm.open_mainfile(filepath=blend_file)
        return {"ok": True, "result": list(result)}
    if command == "save_file":
        save_path = str(args.get("save_path", "")).strip()
        if not save_path:
            return {"ok": False, "error": "Missing save_path."}
        result = bpy.ops.wm.save_as_mainfile(filepath=save_path)
        return {"ok": True, "result": list(result), "save_path": save_path}
    if command == "add_primitive":
        return _add_primitive(args)
    if command == "set_visibility":
        return _set_visibility(args)
    if command == "configure_camera":
        return _configure_camera(args)
    if command == "render_snapshot":
        return _render_snapshot(args)
    if command == "exec_python":
        source = str(args.get("python_code", ""))
        if not source:
            return {"ok": False, "error": "Missing python_code."}
        exec_env: dict = {
            "bpy": bpy,
            "json": json,
            "math": math,
            "Path": Path,
            "Vector": Vector,
            "__builtins__": __builtins__,
        }
        exec(source, exec_env, exec_env)
        result_data = _json_safe(exec_env.get("result"))
        return {"ok": True, "result": result_data}
    if command == "viewport_snapshot":
        forwarded_args = dict(args)
        forwarded_args["render_mode"] = "viewport"
        return _render_snapshot(forwarded_args)
    return {"ok": False, "error": "Unknown command.", "details": {"command": command}}


def _handle_line(line: bytes) -> bytes:
    try:
        payload = json.loads(line.decode("utf-8"))
        command = str(payload.get("command", "")).strip()
        args = payload.get("args", {})
        if not isinstance(args, dict):
            args = {}
        response = _execute_command(command, args)
    except Exception as exc:
        response = {
            "ok": False,
            "error": str(exc),
            "traceback": traceback.format_exc(limit=10),
        }
    return (json.dumps(response) + "\n").encode("utf-8")


def _pump_server() -> float:
    if not _STATE.running or _STATE.server_socket is None:
        return 0.5

    try:
        while True:
            try:
                client, _addr = _STATE.server_socket.accept()
            except BlockingIOError:
                break

            with client:
                client.settimeout(0.2)
                data = b""
                try:
                    while not data.endswith(b"\n"):
                        chunk = client.recv(4096)
                        if not chunk:
                            break
                        data += chunk
                except (socket.timeout, OSError):
                    pass

                if data:
                    response = _handle_line(data.splitlines()[0])
                    try:
                        client.sendall(response)
                    except OSError:
                        pass
    except Exception:
        pass
    return 0.05


def _server_start(host: str, port: int) -> tuple[bool, str]:
    if _STATE.running:
        return True, "Server already running."

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind((host, int(port)))
        sock.listen(8)
        sock.setblocking(False)
    except OSError as exc:
        sock.close()
        return False, f"Failed to bind {host}:{port}: {exc}"

    _STATE.server_socket = sock
    _STATE.running = True
    bpy.app.timers.register(_pump_server, persistent=True)
    return True, f"Codex MCP server started on {host}:{port}"


def _server_stop() -> tuple[bool, str]:
    if _STATE.server_socket is not None:
        try:
            _STATE.server_socket.close()
        except OSError:
            pass
    _STATE.server_socket = None
    _STATE.running = False
    return True, "Codex MCP server stopped."


class CODEXMCP_Properties(PropertyGroup):
    host: StringProperty(name="Host", default="127.0.0.1")
    port: IntProperty(name="Port", default=9877, min=1, max=65535)


class CODEXMCP_OT_start(Operator):
    bl_idname = "codex_mcp.start_server"
    bl_label = "Start Codex MCP Server"

    def execute(self, context):
        props = context.window_manager.codex_mcp_props
        ok, message = _server_start(props.host, props.port)
        self.report({"INFO" if ok else "ERROR"}, message)
        return {"FINISHED" if ok else "CANCELLED"}


class CODEXMCP_OT_stop(Operator):
    bl_idname = "codex_mcp.stop_server"
    bl_label = "Stop Codex MCP Server"

    def execute(self, _context):
        ok, message = _server_stop()
        self.report({"INFO" if ok else "ERROR"}, message)
        return {"FINISHED" if ok else "CANCELLED"}


class CODEXMCP_PT_panel(Panel):
    bl_label = "Codex MCP"
    bl_idname = "CODEXMCP_PT_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Codex MCP"

    def draw(self, context):
        layout = self.layout
        props = context.window_manager.codex_mcp_props
        layout.prop(props, "host")
        layout.prop(props, "port")
        row = layout.row(align=True)
        row.operator("codex_mcp.start_server", text="Start")
        row.operator("codex_mcp.stop_server", text="Stop")
        status = "Running" if _STATE.running else "Stopped"
        layout.label(text=f"Status: {status}")


CLASSES = (
    CODEXMCP_Properties,
    CODEXMCP_OT_start,
    CODEXMCP_OT_stop,
    CODEXMCP_PT_panel,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.WindowManager.codex_mcp_props = PointerProperty(type=CODEXMCP_Properties)


def unregister():
    _server_stop()
    if hasattr(bpy.types.WindowManager, "codex_mcp_props"):
        del bpy.types.WindowManager.codex_mcp_props
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
