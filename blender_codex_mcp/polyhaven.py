from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen


API_BASE_URL = "https://api.polyhaven.com"
SUPPORTED_ASSET_TYPES = ("hdris", "models", "textures")
ASSET_TYPE_CODES = {
    "hdris": {0, "0", "hdris", "hdri"},
    "textures": {1, "1", "textures", "texture", "materials", "material"},
    "models": {2, "2", "models", "model"},
}
PREFERRED_MODEL_FORMATS = ("blend", "glb", "gltf", "fbx", "obj")
PREFERRED_RESOLUTIONS = ("1k", "2k", "4k", "8k", "16k")


class PolyHavenError(RuntimeError):
    pass


def _normalize_asset_type(asset_type: str) -> str:
    value = (asset_type or "").strip().lower()
    if value not in SUPPORTED_ASSET_TYPES:
        raise PolyHavenError(
            f"Unsupported Poly Haven asset type '{asset_type}'. Supported values: {', '.join(SUPPORTED_ASSET_TYPES)}."
        )
    return value


def _asset_matches_type(raw_type: Any, normalized_type: str) -> bool:
    return raw_type in ASSET_TYPE_CODES[normalized_type]


def _request_json(path: str, *, user_agent: str, params: dict[str, Any] | None = None) -> Any:
    query = f"?{urlencode(params, doseq=True)}" if params else ""
    request = Request(
        f"{API_BASE_URL}{path}{query}",
        headers={
            "Accept": "application/json",
            "User-Agent": user_agent,
        },
    )
    try:
        with urlopen(request, timeout=30) as response:
            return json.load(response)
    except Exception as exc:  # pragma: no cover - exercised by tool-level behavior
        raise PolyHavenError(f"Poly Haven request failed for {path}: {exc}") from exc


def get_categories(*, asset_type: str, user_agent: str) -> dict[str, Any]:
    normalized_type = _normalize_asset_type(asset_type)
    payload = _request_json(f"/categories/{normalized_type}", user_agent=user_agent)
    return {
        "asset_type": normalized_type,
        "categories": payload,
    }


def search_assets(
    *,
    query: str = "",
    asset_type: str = "models",
    categories: list[str] | None = None,
    limit: int = 10,
    user_agent: str,
) -> dict[str, Any]:
    normalized_type = _normalize_asset_type(asset_type)
    category_filter = [value.strip().lower() for value in (categories or []) if value and value.strip()]
    query_norm = (query or "").strip().lower()
    raw_assets = _request_json("/assets", user_agent=user_agent)

    matches: list[dict[str, Any]] = []
    for asset_id, metadata in sorted(raw_assets.items()):
        if not isinstance(metadata, dict):
            continue
        if not _asset_matches_type(metadata.get("type"), normalized_type):
            continue

        asset_categories = [
            str(value).strip().lower()
            for value in metadata.get("categories", [])
            if str(value).strip()
        ]
        if category_filter and not set(category_filter).issubset(set(asset_categories)):
            continue

        searchable_fields = [
            asset_id,
            metadata.get("name", ""),
            str(metadata.get("type", "")),
            " ".join(asset_categories),
            " ".join(str(value) for value in metadata.get("tags", []) if value),
        ]
        searchable_text = " ".join(searchable_fields).lower()
        if query_norm and query_norm not in searchable_text:
            continue

        matches.append(
            {
                "asset_id": asset_id,
                "name": metadata.get("name") or asset_id.replace("_", " ").title(),
                "type": metadata.get("type"),
                "categories": metadata.get("categories", []),
                "tags": metadata.get("tags", []),
                "authors": metadata.get("authors", {}),
                "thumbnail_url": metadata.get("thumbnail_url"),
            }
        )

    limited = matches[: max(1, min(int(limit), 50))]
    return {
        "asset_type": normalized_type,
        "query": query,
        "categories": category_filter,
        "results": limited,
        "result_count": len(limited),
        "total_matches": len(matches),
    }


def get_files(*, asset_id: str, user_agent: str) -> dict[str, Any]:
    normalized_id = asset_id.strip()
    if not normalized_id:
        raise PolyHavenError("Asset id is required.")
    payload = _request_json(f"/files/{normalized_id}", user_agent=user_agent)
    if not isinstance(payload, dict):
        raise PolyHavenError(f"Unexpected files payload for asset '{normalized_id}'.")
    return payload


def _url_filename(url: str) -> str:
    return Path(url.split("?", 1)[0]).name


def _collect_file_entries(node: Any, path: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    if isinstance(node, dict):
        if isinstance(node.get("url"), str) and node["url"].strip():
            entries.append(
                {
                    "path": path,
                    "url": node["url"],
                    "filename": _url_filename(node["url"]),
                    "size": node.get("size"),
                    "md5": node.get("md5"),
                }
            )
        for key, value in node.items():
            if key in {"url", "size", "md5"}:
                continue
            entries.extend(_collect_file_entries(value, path + (str(key),)))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            entries.extend(_collect_file_entries(value, path + (str(index),)))
    return entries


def _find_node(node: Any, path: tuple[str, ...]) -> Any:
    current = node
    for part in path:
        if isinstance(current, dict):
            current = current.get(part)
        elif isinstance(current, list):
            try:
                current = current[int(part)]
            except (ValueError, IndexError):
                return None
        else:
            return None
        if current is None:
            return None
    return current


def _infer_format(entry: dict[str, Any]) -> str:
    filename = str(entry.get("filename", "")).lower()
    suffix = Path(filename).suffix.lower().lstrip(".")
    if suffix:
        return suffix
    for part in reversed(entry.get("path", ())):
        lowered = str(part).lower()
        if lowered in PREFERRED_MODEL_FORMATS:
            return lowered
    return suffix or "unknown"


def _format_score(entry: dict[str, Any], prefer_format: str | None) -> int:
    fmt = _infer_format(entry)
    preferred = (prefer_format or "").strip().lower()
    if preferred and fmt == preferred:
        return 100
    if fmt in PREFERRED_MODEL_FORMATS:
        return 50 - PREFERRED_MODEL_FORMATS.index(fmt)
    return 0


def _resolution_score(entry: dict[str, Any], resolution: str | None) -> int:
    tokens = [str(value).lower() for value in entry.get("path", ())]
    preferred = (resolution or "").strip().lower()
    if preferred and preferred in tokens:
        return 100
    for index, candidate in enumerate(PREFERRED_RESOLUTIONS):
        if candidate in tokens:
            return 50 - index
    return 0


def select_download_files(
    files_payload: dict[str, Any],
    *,
    prefer_format: str | None = None,
    resolution: str | None = None,
) -> dict[str, Any]:
    entries = _collect_file_entries(files_payload)
    if not entries:
        raise PolyHavenError("No downloadable files were found in the Poly Haven response.")

    ranked = sorted(
        entries,
        key=lambda entry: (
            _format_score(entry, prefer_format),
            _resolution_score(entry, resolution),
            len(entry.get("path", ())),
        ),
        reverse=True,
    )
    primary = ranked[0]

    dependencies: list[dict[str, Any]] = []
    for depth in range(len(primary["path"]) - 1, -1, -1):
        branch = _find_node(files_payload, primary["path"][:depth])
        if not isinstance(branch, dict):
            continue
        for key in ("include", "includes", "dependencies", "related_files"):
            if key in branch:
                for entry in _collect_file_entries(branch[key], primary["path"][:depth] + (key,)):
                    if entry["url"] != primary["url"]:
                        dependencies.append(entry)
                if dependencies:
                    break
        if dependencies:
            break

    deduped: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for entry in [primary, *dependencies]:
        if entry["url"] in seen_urls:
            continue
        seen_urls.add(entry["url"])
        deduped.append(entry)

    return {
        "primary": primary,
        "dependencies": deduped[1:],
        "selected_format": _infer_format(primary),
    }


def _safe_filename(entry: dict[str, Any], fallback_prefix: str) -> str:
    filename = Path(str(entry.get("filename") or "")).name.strip()
    if filename:
        return filename
    return f"{fallback_prefix}.bin"


def download_asset_files(
    selection: dict[str, Any],
    *,
    dest_dir: str | Path,
    user_agent: str,
) -> dict[str, Any]:
    target_dir = Path(dest_dir).expanduser().resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    downloaded: list[dict[str, Any]] = []
    for index, entry in enumerate([selection["primary"], *selection.get("dependencies", [])], start=1):
        filename = _safe_filename(entry, fallback_prefix=f"polyhaven_file_{index}")
        output_path = target_dir / filename
        request = Request(
            entry["url"],
            headers={"User-Agent": user_agent},
        )
        try:
            with urlopen(request, timeout=120) as response:
                output_path.write_bytes(response.read())
        except Exception as exc:  # pragma: no cover - exercised by tool-level behavior
            raise PolyHavenError(f"Failed to download '{entry['url']}': {exc}") from exc
        downloaded.append(
            {
                "url": entry["url"],
                "path": str(output_path),
                "filename": output_path.name,
                "size": output_path.stat().st_size,
                "kind": "primary" if entry["url"] == selection["primary"]["url"] else "dependency",
            }
        )

    return {
        "directory": str(target_dir),
        "primary_path": downloaded[0]["path"],
        "selected_format": selection.get("selected_format"),
        "files": downloaded,
    }
