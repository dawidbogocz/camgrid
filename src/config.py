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
        # Running from PyInstaller bundle — look next to the .exe
        exe_dir = Path(sys.executable).resolve().parent
        config_path = exe_dir / "config.json"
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

    # Layout is optional for freeform mode
    layout = data.get("layout")
    if layout is not None:
        if not isinstance(layout, str) or "x" not in layout:
            raise ConfigError("'layout' must be in the format 'rows x cols', e.g. '2x2'")
        parts = layout.split("x")
        if len(parts) != 2 or not parts[0].strip().isdigit() or not parts[1].strip().isdigit():
            raise ConfigError("'layout' must be in the format 'rows x cols', e.g. '3x3'")

    cameras = data.get("cameras", [])
    db_section = data.get("database")
    has_cameras = isinstance(cameras, list) and len(cameras) > 0
    has_db = isinstance(db_section, dict)

    if not has_cameras and not has_db:
        raise ConfigError(
            "Config must contain either a 'cameras' list or a 'database' section"
        )

    # Validate database config if present
    if has_db:
        for key in ("host", "user", "password", "database"):
            if key not in db_section or not isinstance(db_section[key], str) or not db_section[key].strip():
                raise ConfigError(f"'database.{key}' must be a non-empty string")
        port = db_section.get("port", 3306)
        if not isinstance(port, int) or port < 1 or port > 65535:
            raise ConfigError("'database.port' must be an integer between 1 and 65535")
        query = db_section.get("query")
        if query is not None and (not isinstance(query, str) or not query.strip()):
            raise ConfigError("'database.query' must be a non-empty string if provided")

    # Validate camera list if present
    if has_cameras:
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

    fps = data.get("fps", 30)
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
    data.setdefault("fullscreen", False)
    data.setdefault("fps", 30)
    data.setdefault("cameras", [])

    validate(data)
    return data
