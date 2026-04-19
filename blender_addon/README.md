# Codex Blender Addon

Install this addon zip in Blender to enable realtime MCP control from `blender_codex_mcp`.

Addon file to install:
- `codex_blender_mcp_addon.zip` from the repo root

Panel location:
- `3D View > Sidebar > Codex MCP`

If you change the addon source under `blender_addon/`, rebuild the bundled zip from the repo root:

```powershell
if (Test-Path blender_addon\__pycache__) { Remove-Item blender_addon\__pycache__ -Recurse -Force }
if (Test-Path codex_blender_mcp_addon.zip) { Remove-Item codex_blender_mcp_addon.zip -Force }
Compress-Archive -Path blender_addon\* -DestinationPath codex_blender_mcp_addon.zip -Force
```
