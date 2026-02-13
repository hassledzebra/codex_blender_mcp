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
import socket
import tempfile
import traceback
from dataclasses import dataclass

import bpy
from bpy.props import IntProperty, PointerProperty, StringProperty
from bpy.types import Operator, Panel, PropertyGroup


@dataclass
class _State:
    server_socket: socket.socket | None = None
    running: bool = False


_STATE = _State()


def _scene_payload() -> dict:
    return {
        "scene_name": bpy.context.scene.name,
        "frame_current": bpy.context.scene.frame_current,
        "object_count": len(bpy.data.objects),
        "objects": [
            {
                "name": obj.name,
                "type": obj.type,
                "location": [float(v) for v in obj.location],
                "rotation_euler": [float(v) for v in obj.rotation_euler],
                "scale": [float(v) for v in obj.scale],
            }
            for obj in bpy.data.objects
        ],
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
    if command == "exec_python":
        source = str(args.get("python_code", ""))
        if not source:
            return {"ok": False, "error": "Missing python_code."}
        local_env: dict = {}
        exec(source, {"bpy": bpy, "__builtins__": __builtins__}, local_env)
        result_obj = local_env.get("result")
        try:
            json.dumps(result_obj)
            result_data = result_obj
        except Exception:
            result_data = str(result_obj)
        return {"ok": True, "result": result_data}
    if command == "viewport_snapshot":
        save_path = str(args.get("save_path", "")).strip()
        if not save_path:
            save_path = str(
                bpy.path.abspath(
                    "//"
                    if bpy.data.filepath
                    else tempfile.gettempdir() + "/"
                )
            )
            if not save_path.endswith(("/", "\\")):
                save_path += "/"
            save_path += "codex_viewport_snapshot.png"

        old_path = bpy.context.scene.render.filepath
        old_format = bpy.context.scene.render.image_settings.file_format
        bpy.context.scene.render.filepath = save_path
        bpy.context.scene.render.image_settings.file_format = "PNG"

        view_context = None
        for window in bpy.context.window_manager.windows:
            screen = window.screen
            for area in screen.areas:
                if area.type != "VIEW_3D":
                    continue
                region = None
                for r in area.regions:
                    if r.type == "WINDOW":
                        region = r
                        break
                if region is None:
                    continue
                view_context = {
                    "window": window,
                    "screen": screen,
                    "area": area,
                    "region": region,
                }
                break
            if view_context is not None:
                break

        if view_context is None:
            bpy.context.scene.render.filepath = old_path
            bpy.context.scene.render.image_settings.file_format = old_format
            return {"ok": False, "error": "No VIEW_3D area found to capture viewport."}

        try:
            with bpy.context.temp_override(**view_context):
                bpy.ops.render.opengl(write_still=True, view_context=True)
        finally:
            bpy.context.scene.render.filepath = old_path
            bpy.context.scene.render.image_settings.file_format = old_format

        return {"ok": True, "save_path": save_path}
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
