#!/usr/bin/env python3
"""Quick smoke test: import all modules and validate they load."""

import sys
import tempfile
import json
from pathlib import Path

# Add src to path
sys.path.insert(0, ".")


def test_config_validator():
    from src.config import load, ConfigError, find_config

    # Valid minimal config
    valid = {
        "title": "Test",
        "layout": "2x2",
        "fullscreen": False,
        "fps": 15,
        "cameras": [{"name": "Cam1", "url": "rtsp://test/stream", "protocol": "rtsp"}],
    }
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(valid, f)
        config_path = f.name
    result = load(Path(config_path))
    assert result["title"] == "Test"
    assert result["layout"] == "2x2"
    assert result["fps"] == 15
    print("[PASS] Config: valid config loads correctly")

    # Invalid: no cameras
    invalid1 = {"title": "Test", "layout": "2x2", "cameras": []}
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(invalid1, f)
        path2 = f.name
    try:
        load(Path(path2))
        print("[FAIL] Config: should reject empty cameras")
        sys.exit(1)
    except ConfigError:
        print("[PASS] Config: rejects empty cameras")

    # Invalid: grid too small
    invalid2 = {"title": "Test", "layout": "1x1", "cameras": [
        {"name": "A", "url": "rtsp://a", "protocol": "rtsp"},
        {"name": "B", "url": "rtsp://b", "protocol": "rtsp"},
    ]}
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(invalid2, f)
        path3 = f.name
    try:
        load(Path(path3))
        print("[FAIL] Config: should reject grid smaller than camera count")
        sys.exit(1)
    except ConfigError:
        print("[PASS] Config: rejects grid smaller than camera count")

    print("[PASS] All config tests passed!")


def test_import_modules():
    """Verify all modules import without errors."""
    from src.config import ConfigError, load, find_config, validate, CONFIG_PATH
    from src.stream_reader import StreamReader
    from src.camera_widget import CameraWidget
    from src.grid_widget import GridWidget
    from src.edit_window import EditWindow, CameraEditWidget, CameraDialog
    from src.main import CameraGridWindow, main
    print("[PASS] All modules import successfully")


def test_reader_instantiation():
    from src.stream_reader import StreamReader

    reader = StreamReader(name="TestCam", url="rtsp://test/stream", protocol="rtsp")
    assert reader.name == "TestCam"
    assert reader.url == "rtsp://test/stream"
    assert reader.connected is False
    # Don't start it - no real stream available
    print("[PASS] StreamReader: instantiation works")

    # Test stop without start (shouldn't crash)
    reader.stop()
    print("[PASS] StreamReader: stop without start doesn't crash")


if __name__ == "__main__":
    print("=== Camera Grid Smoke Tests ===\n")
    test_import_modules()
    test_reader_instantiation()
    test_config_validator()
    print("\n=== All tests passed! ===")
