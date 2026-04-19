from __future__ import annotations

from pathlib import Path
from textwrap import dedent

from mcp.server.fastmcp import FastMCP

from .addon_client import AddonClientError, AddonEndpoint, request as addon_request
from .blender_runner import BlenderRunnerError, extract_json_marker, run_blender_python
from .config import load_settings
from .polyhaven import (
    PolyHavenError,
    download_asset_files,
    get_categories as polyhaven_get_categories_impl,
    get_files as polyhaven_get_files,
    search_assets as polyhaven_search_assets_impl,
    select_download_files,
)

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


def _py_literal(value) -> str:
    return repr(value)


def _run_subprocess_script(script: str, *, blend_file: str | None = None, timeout_seconds: int | None = None) -> dict:
    try:
        result = run_blender_python(
            blender_path=settings.blender_path,
            timeout_seconds=timeout_seconds or settings.timeout_seconds,
            blend_file=blend_file,
            python_source=script,
        )
    except BlenderRunnerError as exc:
        return _tool_error(str(exc))
    return result.to_dict()


def _import_model_into_blender(
    *,
    asset_id: str,
    main_file_path: str,
    blend_file: str | None = None,
) -> dict:
    main_path = Path(main_file_path).expanduser().resolve()
    suffix = main_path.suffix.lower()
    collection_name = f"PolyHaven_{asset_id}"
    script = dedent(
        f"""
        import json
        from pathlib import Path
        import bpy

        asset_path = Path(r"{str(main_path)}")
        collection_name = {_py_literal(collection_name)}
        imported_collection = bpy.data.collections.get(collection_name)
        if imported_collection is None:
            imported_collection = bpy.data.collections.new(collection_name)
            bpy.context.scene.collection.children.link(imported_collection)

        before_objects = set(obj.name for obj in bpy.data.objects)

        suffix = asset_path.suffix.lower()
        if suffix == ".blend":
            with bpy.data.libraries.load(str(asset_path), link=False) as (data_from, data_to):
                data_to.collections = list(data_from.collections)
                data_to.objects = list(data_from.objects)
            for collection in data_to.collections:
                if collection and collection.name not in bpy.context.scene.collection.children:
                    try:
                        bpy.context.scene.collection.children.link(collection)
                    except RuntimeError:
                        pass
            for obj in data_to.objects:
                if obj and obj.name not in imported_collection.objects:
                    if obj.name not in bpy.context.scene.collection.objects:
                        try:
                            bpy.context.scene.collection.objects.link(obj)
                        except RuntimeError:
                            pass
        elif suffix in {{".glb", ".gltf"}}:
            bpy.ops.import_scene.gltf(filepath=str(asset_path))
        elif suffix == ".fbx":
            bpy.ops.import_scene.fbx(filepath=str(asset_path))
        elif suffix == ".obj":
            importer = getattr(bpy.ops.wm, "obj_import", None)
            if importer is not None:
                importer(filepath=str(asset_path))
            else:
                bpy.ops.import_scene.obj(filepath=str(asset_path))
        else:
            raise RuntimeError(f"Unsupported import format: {{suffix}}")

        imported_names = sorted(set(obj.name for obj in bpy.data.objects) - before_objects)
        for name in imported_names:
            obj = bpy.data.objects.get(name)
            if obj is None:
                continue
            if obj.name not in imported_collection.objects:
                try:
                    imported_collection.objects.link(obj)
                except RuntimeError:
                    pass

        bpy.context.view_layer.update()
        result = {{
            "asset_id": {_py_literal(asset_id)},
            "collection_name": imported_collection.name,
            "imported_objects": imported_names,
            "primary_file": str(asset_path),
        }}
        print("__MCP_JSON_START__")
        print(json.dumps(result))
        print("__MCP_JSON_END__")
        """
    )

    if _use_addon_mode():
        response = blender_exec_python(python_code=script, blend_file=blend_file)
        if not response.get("ok"):
            return response
        if isinstance(response.get("result"), dict):
            return {"ok": True, "import": response["result"], "raw": response}
        stdout = response.get("stdout", "")
        try:
            data = extract_json_marker(stdout, start="__MCP_JSON_START__", end="__MCP_JSON_END__")
        except BlenderRunnerError:
            return {"ok": True, "raw": response}
        return {"ok": True, "import": data, "raw": response}

    payload = _run_subprocess_script(script, blend_file=blend_file)
    if not payload.get("ok"):
        return payload
    try:
        data = extract_json_marker(payload.get("stdout", ""), start="__MCP_JSON_START__", end="__MCP_JSON_END__")
    except BlenderRunnerError as exc:
        return _tool_error(str(exc), details=payload)
    return {"ok": True, "import": data, "raw": payload}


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
        from mathutils import Vector

        def object_bounds(obj):
            if not hasattr(obj, "bound_box") or obj.type in {"LIGHT", "CAMERA"}:
                return None
            try:
                corners = [obj.matrix_world @ Vector(corner) for corner in obj.bound_box]
            except Exception:
                return None
            mins = [min(c[i] for c in corners) for i in range(3)]
            maxs = [max(c[i] for c in corners) for i in range(3)]
            return {"min": mins, "max": maxs}

        payload = {
            "scene_name": bpy.context.scene.name,
            "frame_current": bpy.context.scene.frame_current,
            "object_count": len(bpy.data.objects),
            "active_object": bpy.context.active_object.name if bpy.context.active_object else None,
            "objects": [
                {
                    "name": obj.name,
                    "type": obj.type,
                    "location": list(obj.location),
                    "rotation_euler": list(obj.rotation_euler),
                    "scale": list(obj.scale),
                    "dimensions": list(obj.dimensions),
                    "visible_viewport": not obj.hide_get() and not obj.hide_viewport,
                    "visible_render": not obj.hide_render,
                    "collections": [col.name for col in obj.users_collection],
                    "bounds_world": object_bounds(obj),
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
def blender_set_visibility(
    object_names: list[str],
    isolate: bool = True,
    hidden: bool = False,
    keep_cameras_lights: bool = True,
    blend_file: str | None = None,
) -> dict:
    if _use_addon_mode():
        if blend_file:
            open_response = _addon_call("open_file", blend_file=blend_file)
            if not open_response.get("ok"):
                return open_response
        return _addon_call(
            "set_visibility",
            object_names=object_names,
            isolate=isolate,
            hidden=hidden,
            keep_cameras_lights=keep_cameras_lights,
        )

    script = dedent(
        f"""
        import json
        import bpy

        object_names = {_py_literal(object_names)}
        requested = set(str(name) for name in object_names)
        changed = []
        missing = sorted(name for name in requested if bpy.data.objects.get(name) is None)

        for obj in bpy.data.objects:
            if {_py_literal(keep_cameras_lights)} and obj.type in {{"CAMERA", "LIGHT"}}:
                continue
            if {_py_literal(isolate)}:
                new_hidden = obj.name not in requested
            elif obj.name in requested:
                new_hidden = {_py_literal(hidden)}
            else:
                continue
            obj.hide_set(new_hidden)
            obj.hide_viewport = new_hidden
            obj.hide_render = new_hidden
            changed.append(obj.name)

        bpy.context.view_layer.update()
        print("__MCP_JSON_START__")
        print(json.dumps({{"changed_objects": changed, "missing_objects": missing}}))
        print("__MCP_JSON_END__")
        """
    )
    payload = _run_subprocess_script(script, blend_file=blend_file)
    if not payload.get("ok"):
        return payload
    try:
        data = extract_json_marker(payload.get("stdout", ""), start="__MCP_JSON_START__", end="__MCP_JSON_END__")
    except BlenderRunnerError as exc:
        return _tool_error(str(exc), details=payload)
    return {"ok": True, **data, "raw": payload}


@mcp.tool()
def blender_configure_camera(
    camera_name: str = "CodexMCP_Camera",
    location_x: float = 0.0,
    location_y: float = -6.0,
    location_z: float = 3.0,
    target_x: float = 0.0,
    target_y: float = 0.0,
    target_z: float = 0.0,
    lens: float = 50.0,
    camera_type: str = "PERSP",
    ortho_scale: float | None = None,
    target_object_name: str | None = None,
    set_active: bool = True,
    blend_file: str | None = None,
) -> dict:
    kwargs = {
        "camera_name": camera_name,
        "location_x": float(location_x),
        "location_y": float(location_y),
        "location_z": float(location_z),
        "target_x": float(target_x),
        "target_y": float(target_y),
        "target_z": float(target_z),
        "lens": float(lens),
        "camera_type": camera_type,
        "set_active": bool(set_active),
    }
    if ortho_scale is not None:
        kwargs["ortho_scale"] = float(ortho_scale)
    if target_object_name:
        kwargs["target_object_name"] = target_object_name

    if _use_addon_mode():
        if blend_file:
            open_response = _addon_call("open_file", blend_file=blend_file)
            if not open_response.get("ok"):
                return open_response
        return _addon_call("configure_camera", **kwargs)

    script = dedent(
        f"""
        import json
        import bpy
        from mathutils import Vector

        def ensure_camera(name):
            camera = bpy.data.objects.get(name)
            if camera is not None and camera.type == "CAMERA":
                return camera
            camera_data = bpy.data.cameras.new(name)
            camera = bpy.data.objects.new(name, camera_data)
            bpy.context.scene.collection.objects.link(camera)
            return camera

        def look_at(obj, target):
            direction = target - obj.location
            if direction.length == 0:
                return
            obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()

        camera = ensure_camera({_py_literal(camera_name)})
        camera.location = ({float(location_x)}, {float(location_y)}, {float(location_z)})
        camera.data.lens = {float(lens)}
        camera_type = {_py_literal(camera_type)}.strip().upper() or camera.data.type
        if camera_type in {{"PERSP", "ORTHO", "PANO"}}:
            camera.data.type = camera_type
        if camera.data.type == "ORTHO" and {_py_literal(ortho_scale is not None)}:
            camera.data.ortho_scale = {float(ortho_scale or 6.0)}
        target_name = {_py_literal(target_object_name)}
        if target_name:
            target_obj = bpy.data.objects.get(target_name)
            if target_obj is not None:
                look_at(camera, target_obj.matrix_world.translation.copy())
        else:
            look_at(camera, Vector(({float(target_x)}, {float(target_y)}, {float(target_z)})))
        if {_py_literal(set_active)}:
            bpy.context.scene.camera = camera
        bpy.context.view_layer.update()
        payload = {{
            "name": camera.name,
            "type": camera.type,
            "location": list(camera.location),
            "rotation_euler": list(camera.rotation_euler),
            "lens": camera.data.lens,
            "camera_type": camera.data.type,
        }}
        print("__MCP_JSON_START__")
        print(json.dumps(payload))
        print("__MCP_JSON_END__")
        """
    )
    payload = _run_subprocess_script(script, blend_file=blend_file)
    if not payload.get("ok"):
        return payload
    try:
        data = extract_json_marker(payload.get("stdout", ""), start="__MCP_JSON_START__", end="__MCP_JSON_END__")
    except BlenderRunnerError as exc:
        return _tool_error(str(exc), details=payload)
    return {"ok": True, "camera": data, "raw": payload}


@mcp.tool()
def blender_render_snapshot(
    save_path: str,
    render_mode: str = "viewport",
    camera_name: str = "CodexMCP_Camera",
    location_x: float | None = None,
    location_y: float | None = None,
    location_z: float | None = None,
    target_x: float | None = None,
    target_y: float | None = None,
    target_z: float | None = None,
    target_object_name: str | None = None,
    lens: float | None = None,
    resolution_x: int = 1600,
    resolution_y: int = 1000,
    include_objects: list[str] | None = None,
    transparent_background: bool = False,
    shading_type: str = "SOLID",
    color_type: str = "MATERIAL",
    xray_alpha: float | None = None,
    blend_file: str | None = None,
) -> dict:
    kwargs = {
        "save_path": save_path,
        "render_mode": render_mode,
        "camera_name": camera_name,
        "resolution_x": int(resolution_x),
        "resolution_y": int(resolution_y),
        "transparent_background": bool(transparent_background),
        "shading_type": shading_type,
        "color_type": color_type,
    }
    if location_x is not None:
        kwargs["location_x"] = float(location_x)
    if location_y is not None:
        kwargs["location_y"] = float(location_y)
    if location_z is not None:
        kwargs["location_z"] = float(location_z)
    if target_x is not None:
        kwargs["target_x"] = float(target_x)
    if target_y is not None:
        kwargs["target_y"] = float(target_y)
    if target_z is not None:
        kwargs["target_z"] = float(target_z)
    if target_object_name:
        kwargs["target_object_name"] = target_object_name
    if lens is not None:
        kwargs["lens"] = float(lens)
    if include_objects:
        kwargs["include_objects"] = include_objects
    if xray_alpha is not None:
        kwargs["xray_alpha"] = float(xray_alpha)

    if _use_addon_mode():
        if blend_file:
            open_response = _addon_call("open_file", blend_file=blend_file)
            if not open_response.get("ok"):
                return open_response
        return _addon_call("render_snapshot", **kwargs)

    if render_mode.strip().lower() == "viewport":
        return _tool_error("Viewport/OpenGL snapshots require addon mode with a live Blender UI.")

    script = dedent(
        f"""
        import bpy
        from pathlib import Path
        from mathutils import Vector

        def ensure_camera(name):
            camera = bpy.data.objects.get(name)
            if camera is not None and camera.type == "CAMERA":
                return camera
            camera_data = bpy.data.cameras.new(name)
            camera = bpy.data.objects.new(name, camera_data)
            bpy.context.scene.collection.objects.link(camera)
            return camera

        def look_at(obj, target):
            direction = target - obj.location
            if direction.length == 0:
                return
            obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()

        include_objects = {_py_literal(include_objects or [])}
        if include_objects:
            requested = set(str(name) for name in include_objects)
            for obj in bpy.data.objects:
                if obj.type in {{"CAMERA", "LIGHT"}}:
                    continue
                new_hidden = obj.name not in requested
                obj.hide_set(new_hidden)
                obj.hide_viewport = new_hidden
                obj.hide_render = new_hidden

        camera = ensure_camera({_py_literal(camera_name)})
        if {_py_literal(location_x is not None and location_y is not None and location_z is not None)}:
            camera.location = ({float(location_x or 0.0)}, {float(location_y or 0.0)}, {float(location_z or 0.0)})
        if {_py_literal(lens is not None)}:
            camera.data.lens = {float(lens or 50.0)}
        target_name = {_py_literal(target_object_name)}
        if target_name:
            target_obj = bpy.data.objects.get(target_name)
            if target_obj is not None:
                look_at(camera, target_obj.matrix_world.translation.copy())
        elif {_py_literal(target_x is not None and target_y is not None and target_z is not None)}:
            look_at(camera, Vector(({float(target_x or 0.0)}, {float(target_y or 0.0)}, {float(target_z or 0.0)})))

        output_path = Path(r"{str(Path(save_path).expanduser().resolve())}")
        output_path.parent.mkdir(parents=True, exist_ok=True)

        scene = bpy.context.scene
        scene.camera = camera
        scene.render.filepath = str(output_path)
        scene.render.resolution_x = {int(resolution_x)}
        scene.render.resolution_y = {int(resolution_y)}
        scene.render.film_transparent = {_py_literal(transparent_background)}
        scene.render.image_settings.file_format = "PNG"
        render_mode = {_py_literal(render_mode)}.strip().lower()
        scene.render.engine = {{"workbench": "BLENDER_WORKBENCH", "eevee": "BLENDER_EEVEE", "cycles": "CYCLES"}}.get(render_mode, scene.render.engine)
        bpy.ops.render.render(write_still=True)
        print("snapshot_saved")
        """
    )
    payload = _run_subprocess_script(script, blend_file=blend_file)
    if not payload.get("ok"):
        return payload
    return {"ok": True, "save_path": str(Path(save_path).expanduser().resolve()), "capture_method": "render", "raw": payload}


@mcp.tool()
def blender_capture_viewport(save_path: str | None = None) -> dict:
    if _use_addon_mode():
        return _addon_call("viewport_snapshot", save_path=save_path)
    return _tool_error("Viewport capture is only available in addon mode.")


@mcp.tool()
def polyhaven_get_categories(asset_type: str = "models") -> dict:
    try:
        payload = polyhaven_get_categories_impl(
            asset_type=asset_type,
            user_agent=settings.polyhaven_user_agent,
        )
    except PolyHavenError as exc:
        return _tool_error(str(exc))
    return {"ok": True, **payload}


@mcp.tool()
def polyhaven_search_assets(
    query: str = "",
    asset_type: str = "models",
    categories: list[str] | None = None,
    limit: int = 10,
) -> dict:
    try:
        payload = polyhaven_search_assets_impl(
            query=query,
            asset_type=asset_type,
            categories=categories,
            limit=limit,
            user_agent=settings.polyhaven_user_agent,
        )
    except PolyHavenError as exc:
        return _tool_error(str(exc))
    return {"ok": True, **payload}


@mcp.tool()
def polyhaven_download_asset(
    asset_id: str,
    dest_dir: str,
    prefer_format: str | None = None,
    resolution: str | None = None,
    import_into_blender: bool = False,
    blend_file: str | None = None,
) -> dict:
    try:
        files_payload = polyhaven_get_files(asset_id=asset_id, user_agent=settings.polyhaven_user_agent)
        selection = select_download_files(
            files_payload,
            prefer_format=prefer_format,
            resolution=resolution,
        )
        download = download_asset_files(
            selection,
            dest_dir=dest_dir,
            user_agent=settings.polyhaven_user_agent,
        )
    except PolyHavenError as exc:
        return _tool_error(str(exc))

    response = {
        "ok": True,
        "asset_id": asset_id,
        "download": download,
    }
    if import_into_blender:
        import_result = _import_model_into_blender(
            asset_id=asset_id,
            main_file_path=download["primary_path"],
            blend_file=blend_file,
        )
        if not import_result.get("ok"):
            return {
                "ok": False,
                "asset_id": asset_id,
                "download": download,
                "import": import_result,
                "error": "Downloaded asset but Blender import failed.",
            }
        response["import"] = import_result.get("import", import_result)
    return response


def main() -> None:
    try:
        mcp.run(transport="stdio")
    except TypeError:
        mcp.run()


if __name__ == "__main__":
    main()
