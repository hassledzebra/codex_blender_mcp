# Codex Skills

This repository includes a Codex skill for working with the local Blender MCP package.

Available skill:

- `skills/codex-mcp-usage/SKILL.md`

## What It Covers

- choosing addon mode vs subprocess mode
- using the MCP tools for scene inspection, visibility, camera setup, and snapshots
- geometry review rules for:
  - checking that intended components are connected
  - avoiding unintended gaps between mating parts
  - grouping related components when they should move or render together

## Load Into Codex

If you want this skill available in your Codex skills directory, copy the folder:

```powershell
Copy-Item -Recurse -Force `
  "C:\Users\zhan1\OneDrive - University of Central Oklahoma\3d\codex_mcp\skills\codex-mcp-usage" `
  "$env:USERPROFILE\.codex\skills\codex-mcp-usage"
```

Then restart Codex or reload skills if your environment supports it.

## Repo Usage

If your Codex setup supports loading skills directly from a repository path, point it at:

- `skills/codex-mcp-usage/SKILL.md`
