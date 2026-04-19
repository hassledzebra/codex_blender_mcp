from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from blender_codex_mcp import polyhaven


ASSETS_PAYLOAD = {
    "linear_actuator": {
        "name": "Linear Actuator",
        "type": 2,
        "categories": ["industrial", "mechanical"],
        "tags": ["motor", "actuator"],
        "authors": {"demo": "Demo Artist"},
        "thumbnail_url": "https://example.invalid/thumb.jpg",
    },
    "oak_floor": {
        "name": "Oak Floor",
        "type": 1,
        "categories": ["wood"],
        "tags": ["floor"],
    },
}

FILES_PAYLOAD = {
    "blend": {
        "4k": {
            "blend": {
                "url": "https://example.invalid/linear_actuator.blend",
                "size": 1234,
                "md5": "aaa",
            },
            "include": {
                "preview.png": {
                    "url": "https://example.invalid/preview.png",
                    "size": 25,
                }
            },
        }
    },
    "glb": {
        "2k": {
            "glb": {
                "url": "https://example.invalid/linear_actuator.glb",
                "size": 987,
                "md5": "bbb",
            }
        }
    },
}


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


def fake_urlopen(request, timeout=30):
    url = request.full_url
    if url == "https://api.polyhaven.com/assets":
        return FakeResponse(json.dumps(ASSETS_PAYLOAD).encode("utf-8"))
    if url == "https://api.polyhaven.com/files/linear_actuator":
        return FakeResponse(json.dumps(FILES_PAYLOAD).encode("utf-8"))
    if url == "https://example.invalid/linear_actuator.blend":
        return FakeResponse(b"BLENDERDATA")
    if url == "https://example.invalid/preview.png":
        return FakeResponse(b"PNGDATA")
    if url == "https://example.invalid/linear_actuator.glb":
        return FakeResponse(b"GLBDATA")
    raise AssertionError(f"Unexpected URL: {url}")


class PolyHavenTests(unittest.TestCase):
    @patch("blender_codex_mcp.polyhaven.urlopen", side_effect=fake_urlopen)
    def test_search_assets_filters_models(self, _mock_urlopen):
        result = polyhaven.search_assets(
            query="actuator",
            asset_type="models",
            categories=["industrial"],
            user_agent="test-agent",
        )
        self.assertEqual(result["result_count"], 1)
        self.assertEqual(result["results"][0]["asset_id"], "linear_actuator")

    @patch("blender_codex_mcp.polyhaven.urlopen", side_effect=fake_urlopen)
    def test_select_and_download_preferred_blend(self, _mock_urlopen):
        files_payload = polyhaven.get_files(asset_id="linear_actuator", user_agent="test-agent")
        selection = polyhaven.select_download_files(files_payload, prefer_format="blend", resolution="4k")
        self.assertEqual(selection["selected_format"], "blend")
        self.assertEqual(selection["primary"]["filename"], "linear_actuator.blend")
        self.assertEqual(len(selection["dependencies"]), 1)

        with tempfile.TemporaryDirectory() as temp_dir:
            download = polyhaven.download_asset_files(selection, dest_dir=temp_dir, user_agent="test-agent")
            self.assertTrue(Path(download["primary_path"]).exists())
            self.assertEqual(len(download["files"]), 2)
            self.assertEqual(Path(download["primary_path"]).read_bytes(), b"BLENDERDATA")


if __name__ == "__main__":
    unittest.main()
