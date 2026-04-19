---
name: codex-mcp-usage
description: Use when Codex needs to operate Blender through the local Codex MCP package (`codex_mcp` / `blender_codex_mcp`) in addon or subprocess mode. Trigger for requests like "use codex blender mcp", "run Blender Python through MCP", "capture viewport", "inspect scene", or "save updated .blend files via MCP".
---

# Codex MCP Usage

## Workflow

1. Verify MCP package availability by importing `blender_codex_mcp.server`.
2. Choose mode.
3. In addon mode, verify Blender addon bridge is running at `127.0.0.1:9877`.
4. Use MCP tools for scene inspection and control: `blender_ping`, `blender_scene_info`, `blender_exec_python`, `blender_set_visibility`, `blender_configure_camera`, `blender_render_snapshot`, `blender_capture_viewport`, `blender_save_file`.
5. Capture at least one verification artifact for geometry work (`.png` snapshot and/or saved `.blend`).
6. Reuse a stable `.blend` path for iterative runs and overwrite it.

## Mode Selection

- Use addon mode for live visualization, deterministic viewport capture, and iterative design review.
- Use subprocess mode for headless scripted runs or when the Blender UI bridge is unavailable.
- Prefer `blender_render_snapshot` over ad hoc viewport capture logic when you need repeatable camera-driven images.

## Standard Commands

- Reuse `scripts/addon_roundtrip.py` for repeatable ping/exec/capture/save flows.
- Use examples in `references/modes.md` for environment setup and execution patterns.
- Prefer object-level MCP tools before falling back to raw Python when the task is mainly visibility, camera, or snapshot control.

## Geometry Review Rules

- Before finalizing a modeling step, check that intended components are actually touching or joined where they should be; do not leave unintended gaps between mating parts.
- When the task implies a continuous assembly, explicitly verify connectivity and mention any remaining gap risk in the response.
- Group necessary components together when appropriate so related parts can be isolated, moved, inspected, and rendered as a unit.
- When presenting snapshots for review, isolate the smallest useful component set rather than the whole scene.
- If a part looks visually close but may still be separated, use scene inspection or Python checks to confirm the actual distance rather than assuming contact from the viewport alone.

## Execution Rules

- Set environment variables before importing `blender_codex_mcp.server`.
- Keep Python scene edits in standalone script files when they exceed a few lines.
- Save outputs to explicit paths and report those paths in the final response.
- Overwrite the same working `.blend` file on repeated runs; do not create version-suffixed filenames unless the user explicitly asks.
- If addon ping fails, report bridge status and switch to subprocess mode only if requested.
- When you need reproducible documentation images, configure a camera explicitly and save the snapshot path you used.
