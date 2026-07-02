#!/usr/bin/env python3
"""Quick smoke test: import all modules and validate they load."""

import sys
import tempfile
import json
from pathlib import Path

# Add src to path
sys.path.insert(0, ".")


def test_config_validator():
    from src.config import load, ConfigError

    # Valid minimal config
    valid = {
        "title": "Test",
        "fullscreen": False,
        "fps": 15,
        "cameras": [{"name": "Cam1", "url": "rtsp://test/stream", "protocol": "rtsp"}],
    }
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(valid, f)
        config_path = f.name
    result = load(Path(config_path))
    assert result["title"] == "Test"
    assert result["fps"] == 15
    print("[PASS] Config: valid config loads correctly")

    # Invalid: no cameras
    invalid1 = {"title": "Test", "cameras": []}
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(invalid1, f)
        path2 = f.name
    try:
        load(Path(path2))
        print("[FAIL] Config: should reject empty cameras")
        sys.exit(1)
    except ConfigError:
        print("[PASS] Config: rejects empty cameras")

    # Invalid: camera missing name
    invalid2 = {"title": "Test", "cameras": [
        {"name": "", "url": "rtsp://a", "protocol": "rtsp"},
    ]}
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(invalid2, f)
        path3 = f.name
    try:
        load(Path(path3))
        print("[FAIL] Config: should reject empty name")
        sys.exit(1)
    except ConfigError:
        print("[PASS] Config: rejects empty camera name")

    print("[PASS] All config tests passed!")


def test_import_modules():
    """Verify all modules import without errors."""
    from src.config import ConfigError, load, find_config, validate, CONFIG_PATH
    from src.stream_reader import StreamReader
    from src.camera_widget import CameraWidget, SNAP_THRESHOLD, ZONE_NONE, RESIZE_MARGIN
    from src.camera_view import CameraView, CameraDialog
    from src.main import CameraGridWindow, _load_fractions
    print("[PASS] All modules import successfully")


def test_reader_instantiation():
    from src.stream_reader import StreamReader

    reader = StreamReader(name="TestCam", url="rtsp://test/stream", protocol="rtsp")
    assert reader.name == "TestCam"
    assert reader.url == "rtsp://test/stream"
    assert reader.connected is False
    print("[PASS] StreamReader: instantiation works")

    # Test stop without start (shouldn't crash)
    reader.stop()
    print("[PASS] StreamReader: stop without start doesn't crash")


def test_fraction_loading():
    from src.main import _load_fractions

    # New format with frac
    config1 = {
        "cameras": [
            {"name": "A", "url": "rtsp://a", "frac": {"x": 0.1, "y": 0.2, "width": 0.4, "height": 0.3}},
        ]
    }
    fracs = _load_fractions(config1)
    assert fracs[0] == (0.1, 0.2, 0.4, 0.3)
    print("[PASS] Fraction loading: new format")

    # Old format with pixel geometry + parent_size
    config2 = {
        "cameras": [
            {
                "name": "A", "url": "rtsp://a",
                "geometry": {"x": 100, "y": 200, "width": 400, "height": 300},
                "parent_size": {"width": 1000, "height": 800},
            },
        ]
    }
    fracs = _load_fractions(config2)
    assert fracs[0] == (0.1, 0.25, 0.4, 0.375)
    print("[PASS] Fraction loading: old format with parent_size")

    # No geometry at all
    config3 = {"cameras": [{"name": "A", "url": "rtsp://a"}]}
    fracs = _load_fractions(config3)
    assert fracs[0] is None
    print("[PASS] Fraction loading: no geometry")


if __name__ == "__main__":
    print("=== Camera Grid Smoke Tests ===\n")
    test_import_modules()
    test_reader_instantiation()
    test_config_validator()
    test_fraction_loading()
    print("\n=== All tests passed! ===")