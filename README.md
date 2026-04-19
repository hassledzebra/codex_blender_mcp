# Blender Codex MCP

Codex MCP server with two execution modes:

- `addon` mode (default): realtime control of the currently open Blender UI scene through a Blender addon.
- `subprocess` mode: headless per-call Blender runs (legacy behavior).

## Folder Layout

- `blender_codex_mcp/`: Python MCP server package
- `blender_addon/__init__.py`: installable Blender addon entry file
- `codex_blender_mcp_addon.zip`: ready-to-install Blender addon archive checked into this repo
- `skills/codex-mcp-usage/SKILL.md`: repo copy of the Codex skill for this MCP workflow

## Release Notes

- Added richer `blender_scene_info()` payloads with dimensions, collection membership, visibility flags, and world-space bounds.
- Added object-level MCP tools for `blender_set_visibility(...)`, `blender_configure_camera(...)`, and `blender_render_snapshot(...)`.
- Fixed addon `blender_exec_python(...)` execution scope so helper functions and shared names work reliably in one namespace.
- Unified addon viewport capture through the new snapshot path and ensured snapshot output folders are created automatically.
- Bundled the Blender addon as `codex_blender_mcp_addon.zip` in the repo so users no longer need to create the zip themselves.
- Added a repo copy of the Codex skill so teams can load the MCP usage guidance directly from this repository.
- Added Poly Haven asset discovery and download tools so Codex can pull existing public models into the MCP workflow when that is a better starting point than modeling from scratch.

## Codex Skill

If you want to load the workflow guidance into Codex from this repo, use:

- `skills/codex-mcp-usage/SKILL.md`

That skill includes the MCP workflow plus geometry-review rules about:

- checking that intended components are connected
- avoiding unintended gaps between mating parts
- grouping related components when they should move or render together

## 1) Install MCP Package

```powershell
cd codex_mcp
pip install -e .
```

## 2) Install Blender Addon (Realtime Mode)

1. In Blender: `Edit > Preferences > Add-ons > Install...`
2. Select the bundled archive: `codex_blender_mcp_addon.zip`
3. Enable addon: `Codex Blender MCP Bridge`
4. Open `3D View > Sidebar > Codex MCP` tab
5. Set host/port (`127.0.0.1:9877`) and press `Start`

If you modify files under `blender_addon/`, rebuild the bundled archive from the repo root:

```powershell
if (Test-Path blender_addon\__pycache__) { Remove-Item blender_addon\__pycache__ -Recurse -Force }
if (Test-Path codex_blender_mcp_addon.zip) { Remove-Item codex_blender_mcp_addon.zip -Force }
Compress-Archive -Path blender_addon -DestinationPath codex_blender_mcp_addon.zip -Force
```

## 3) Configure MCP Server for Addon Mode

Environment variables:

- `BLENDER_MCP_MODE=addon`
- `BLENDER_ADDON_HOST=127.0.0.1`
- `BLENDER_ADDON_PORT=9877`
- `BLENDER_TIMEOUT_SECONDS=60`
- `BLENDER_POLYHAVEN_USER_AGENT=blender-codex-mcp/0.1.0 (contact: you@example.com)`

Example Codex MCP config:

```json
{
  "mcpServers": {
    "blender": {
      "command": "python",
      "args": ["-m", "blender_codex_mcp.server"],
      "env": {
        "BLENDER_MCP_MODE": "addon",
        "BLENDER_ADDON_HOST": "127.0.0.1",
        "BLENDER_ADDON_PORT": "9877",
        "BLENDER_TIMEOUT_SECONDS": "60",
        "BLENDER_POLYHAVEN_USER_AGENT": "blender-codex-mcp/0.1.0 (contact: you@example.com)"
      }
    }
  }
}
```

## 4) Realtime Workflow

1. Open Blender UI normally and load your `.blend`.
2. Start addon server from Blender panel (`Start` button).
3. Start Codex MCP server.
4. Call tools (`blender_add_primitive`, `blender_exec_python`, `blender_scene_info`).
5. Changes appear immediately in the current Blender viewport.

## Viewport Images for Verification

Use MCP tool:

- `blender_capture_viewport(save_path)`
- `blender_configure_camera(...)`
- `blender_set_visibility(object_names, isolate=True)`
- `blender_render_snapshot(save_path, render_mode="viewport" | "workbench" | "eevee" | "cycles", ...)`

These tools support deterministic technical snapshots:

- configure a named camera and point it at coordinates or an object
- isolate selected objects before capture
- capture the active `VIEW_3D` viewport in addon mode
- render a still image through Workbench/Eevee/Cycles when needed

`blender_scene_info()` now also includes per-object dimensions, collection membership, visibility flags, and world-space bounds.

## Poly Haven Assets

Use MCP tools:

- `polyhaven_get_categories(asset_type="models")`
- `polyhaven_search_assets(query="actuator", asset_type="models", categories=["industrial"])`
- `polyhaven_download_asset(asset_id="office_chair", dest_dir="C:\\path\\to\\assets", prefer_format="blend", import_into_blender=True)`

Behavior:

- searches Poly Haven's public asset index for existing components before you model them manually
- downloads the best matching model format, preferring `.blend`, then `.glb`/`.gltf`, `.fbx`, and `.obj`
- downloads detected dependency files when the API exposes them
- optionally imports the downloaded model into the active Blender scene and groups imported objects into `PolyHaven_<asset_id>`

Set a real contact string in `BLENDER_POLYHAVEN_USER_AGENT`; Poly Haven asks API clients to identify themselves.

## Subprocess Mode (Optional)

Set:

- `BLENDER_MCP_MODE=subprocess`
- `BLENDER_PATH=C:\Program Files\Blender Foundation\Blender 5.0\blender.exe`

This mode does not provide live viewport/OpenGL updates, but it does support camera configuration and non-viewport still renders through `blender_render_snapshot(..., render_mode="workbench" | "eevee" | "cycles")`.
