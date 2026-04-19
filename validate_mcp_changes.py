from __future__ import annotations

import os
from pathlib import Path


ROOT = Path(__file__).resolve().parent
BLEND_PATH = ROOT.parent / "cooley" / "cooley-MRI-v6-gradient-holders.blend"
OUT_DIR = ROOT.parent / "cooley" / "gradient_wiring_assets"


def main() -> int:
    os.environ.setdefault("BLENDER_MCP_MODE", "addon")
    os.environ.setdefault("BLENDER_ADDON_HOST", "127.0.0.1")
    os.environ.setdefault("BLENDER_ADDON_PORT", "9877")
    os.environ.setdefault("BLENDER_TIMEOUT_SECONDS", "60")

    from blender_codex_mcp import server

    print("== addon ping ==")
    ping = server.blender_ping()
    print(ping)
    assert ping.get("ok"), ping

    print("== exec namespace ==")
    exec_result = server.blender_exec_python(
        "def helper():\n"
        "    return {'value': 7}\n"
        "result = helper()\n",
    )
    print(exec_result)
    assert exec_result.get("ok"), exec_result
    assert isinstance(exec_result.get("result"), dict), exec_result
    assert exec_result["result"]["value"] == 7, exec_result

    print("== scene info richness ==")
    scene = server.blender_scene_info()
    print({"ok": scene.get("ok"), "object_count": scene.get("scene", {}).get("object_count")})
    assert scene.get("ok"), scene
    objects = scene["scene"]["objects"]
    assert objects and "bounds_world" in objects[0], objects[0]
    assert "collections" in objects[0], objects[0]

    print("== camera configure + viewport snapshot ==")
    snapshot_path = OUT_DIR / "mcp_validation_snapshot.png"
    camera = server.blender_configure_camera(
        camera_name="CodexValidationCamera",
        location_x=0.22,
        location_y=-0.24,
        location_z=0.15,
        target_x=0.0,
        target_y=0.0,
        target_z=0.0,
        lens=60,
    )
    print(camera)
    assert camera.get("ok"), camera

    render = server.blender_render_snapshot(
        save_path=str(snapshot_path),
        render_mode="viewport",
        camera_name="CodexValidationCamera",
        resolution_x=1200,
        resolution_y=800,
        shading_type="SOLID",
        color_type="MATERIAL",
    )
    print(render)
    assert render.get("ok"), render
    assert snapshot_path.exists(), snapshot_path

    print("== visibility isolate ==")
    visibility = server.blender_set_visibility(["Gx_holder", "Gx_coil", "Gx_connectors"], isolate=True)
    print(visibility)
    assert visibility.get("ok"), visibility

    print("validation complete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
