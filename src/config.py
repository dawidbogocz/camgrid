"""
Config loader for Camera Grid.

Loads and validates a JSON configuration file that defines:
- Window title
- Grid layout (rows x cols)
- Fullscreen preference
- Target FPS
- List of cameras with name, URL, and protocol type
"""

import json
import os
import sys
from pathlib import Path
from typing import Any

# Default config path — looks for config.json in the app directory
CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.json"


class ConfigError(Exception):
    """Raised when the configuration is invalid or cannot be loaded."""


def find_config() -> Path:
    """Locate the config file. Checks, in order:
    1. Path from CAMGRID_CONFIG env var
    2. config.json next to the executable (for PyInstaller builds)
    3. config.json in the project root

    Returns the first config file found, or falls back to CONFIG_PATH.
    """
    env_path = os.environ.get("CAMGRID_CONFIG")
    if env_path:
        return Path(env_path)

    if getattr(sys, "frozen", False):
        # Running from PyInstaller bundle
        bundle_dir = Path(sys._MEIPASS).resolve()
        config_path = bundle_dir / "config.json"
        if config_path.exists():
            return config_path

    return CONFIG_PATH


def validate(data: dict[str, Any]) -> None:
    """Validate parsed config data. Raises ConfigError on failure."""
    if not isinstance(data, dict):
        raise ConfigError("Config must be a JSON object")

    title = data.get("title", "Camera Grid")
    if not isinstance(title, str) or not title.strip():
        raise ConfigError("'title' must be a non-empty string")

    layout = data.get("layout", "2x2")
    if not isinstance(layout, str) or "x" not in layout:
        raise ConfigError("'layout' must be in the format 'rows x cols', e.g. '2x2'")
    parts = layout.split("x")
    if len(parts) != 2 or not parts[0].strip().isdigit() or not parts[1].strip().isdigit():
        raise ConfigError("'layout' must be in the format 'rows x cols', e.g. '3x3'")
    rows, cols = int(parts[0].strip()), int(parts[1].strip())
    if rows < 1 or cols < 1:
        raise ConfigError("Grid dimensions must be at least 1")

    cameras = data.get("cameras", [])
    if not isinstance(cameras, list):
        raise ConfigError("'cameras' must be a list")
    if len(cameras) == 0:
        raise ConfigError("At least one camera is required")
    if rows * cols < len(cameras):
        raise ConfigError(
            f"Grid {rows}x{cols} has {rows * cols} slots, but {len(cameras)} cameras defined. "
            f"Increase grid size or reduce cameras."
        )

    for i, cam in enumerate(cameras):
        if not isinstance(cam, dict):
            raise ConfigError(f"Camera at index {i} must be an object")
        if "name" not in cam or not isinstance(cam["name"], str) or not cam["name"].strip():
            raise ConfigError(f"Camera at index {i} must have a non-empty 'name'")
        if "url" not in cam or not isinstance(cam["url"], str) or not cam["url"].strip():
            raise ConfigError(f"Camera at index {i} must have a non-empty 'url'")
        protocol = cam.get("protocol", "rtsp")
        if protocol not in ("rtsp", "http", "https"):
            raise ConfigError(f"Camera at index {i}: 'protocol' must be 'rtsp', 'http', or 'https'")

    fps = data.get("fps", 15)
    if not isinstance(fps, int) or fps < 1 or fps > 60:
        raise ConfigError("'fps' must be an integer between 1 and 60")

    fullscreen = data.get("fullscreen", False)
    if not isinstance(fullscreen, bool):
        raise ConfigError("'fullscreen' must be a boolean")


def load(path: Path | None = None) -> dict[str, Any]:
    """Load and validate camera grid configuration.

    Args:
        path: Path to the config JSON file. If None, auto-detects.

    Returns:
        Parsed and validated config dictionary.

    Raises:
        ConfigError if the file cannot be read or is invalid.
        FileNotFoundError if no config file is found.
    """
    config_path = path or find_config()

    if not config_path.exists():
        raise FileNotFoundError(
            f"Config file not found at {config_path}. "
            f"Copy config.example.json to config.json and edit it."
        )

    try:
        with open(config_path, "r") as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        raise ConfigError(f"Invalid JSON in config: {e}")

    # Apply defaults
    data.setdefault("title", "Camera Grid")
    data.setdefault("layout", "2x2")
    data.setdefault("fullscreen", False)
    data.setdefault("fps", 15)
    data.setdefault("cameras", [])

    validate(data)
    return data
