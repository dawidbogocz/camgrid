"""
Config loader for Camera Grid.

Loads and validates a JSON configuration file that defines:
- Window title
- Grid layout (rows x cols)
- Fullscreen preference
- Target FPS
- List of cameras with name, URL, and protocol type

If no config file exists, returns defaults. The config is auto-created
in the user's Documents folder on first layout save.
"""

import json
import logging
import os
import sys
from pathlib import Path
from typing import Any

logger = logging.getLogger("camgrid.config")

# Default config path — looks for config.json in the app directory
CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.json"


class ConfigError(Exception):
    """Raised when the configuration is invalid or cannot be loaded."""


def _get_documents_path() -> Path:
    """Get a writable config path in the user's Documents folder."""
    # For PyInstaller bundles, save config to Documents/CameraGrid/
    if getattr(sys, "frozen", False):
        docs = Path.home() / "Documents" / "CameraGrid"
    else:
        # Dev mode: use project root
        docs = CONFIG_PATH.parent
    docs.mkdir(parents=True, exist_ok=True)
    return docs / "config.json"


def find_config() -> Path:
    """Locate the config file. Checks, in order:
    1. Path from CAMGRID_CONFIG env var
    2. config.json in Documents/CameraGrid/ (for PyInstaller builds)
    3. config.json next to the executable (for PyInstaller builds)
    4. config.json in the project root

    If none exist, returns a writable path in Documents/CameraGrid/
    where the config will be auto-created.
    """
    env_path = os.environ.get("CAMGRID_CONFIG")
    if env_path:
        return Path(env_path)

    if getattr(sys, "frozen", False):
        # Running from PyInstaller bundle
        exe_dir = Path(sys.executable).resolve().parent
        config_path = exe_dir / "config.json"
        if config_path.exists():
            return config_path

        # Fall back to Documents/CameraGrid/
        docs_path = _get_documents_path()
        if docs_path.exists():
            return docs_path

        # Neither exists — return writable Documents path for auto-create
        return docs_path

    if CONFIG_PATH.exists():
        return CONFIG_PATH

    # Dev mode: no config — return project root path for auto-create
    docs = CONFIG_PATH.parent
    docs.mkdir(parents=True, exist_ok=True)
    return docs / "config.json"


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
    if not isinstance(cameras, list):
        raise ConfigError("'cameras' must be a list")

    # Camera list is optional — cameras can also come from database.py
    # If present, validate each entry.
    # Camera entries with only name + frac are position-only records
    # from DB mode — they don't need a URL.
    for i, cam in enumerate(cameras):
        if not isinstance(cam, dict):
            raise ConfigError(f"Camera at index {i} must be an object")
        if "name" not in cam or not isinstance(cam["name"], str) or not cam["name"].strip():
            raise ConfigError(f"Camera at index {i} must have a non-empty 'name'")
        # Skip URL check for position-only entries (saved from DB mode)
        if "frac" in cam:
            continue
        if "url" not in cam or not isinstance(cam["url"], str) or not cam["url"].strip():
            raise ConfigError(f"Camera at index {i} must have a non-empty 'url'")
        protocol = cam.get("protocol", "rtsp")
        if protocol not in ("rtsp", "http", "https"):
            raise ConfigError(f"Camera at index {i}: 'protocol' must be 'rtsp', 'http', or 'https'")

    # FPS and fullscreen are only validated if present in config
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
        If no config file exists, returns a dictionary with defaults.
        The config will be auto-created on first layout save.
    """
    config_path = path or find_config()

    data: dict[str, Any] = {}

    if not config_path.exists():
        logger.info("No config file found at %s — using defaults", config_path)
        # Config will be created on first auto-save
        config_path.parent.mkdir(parents=True, exist_ok=True)
    else:
        try:
            with open(config_path, "r") as f:
                data = json.load(f)
        except json.JSONDecodeError as e:
            logger.warning("Invalid JSON in config: %s — using defaults", e)

    # Apply defaults
    data.setdefault("title", "Camera Grid")
    data.setdefault("fullscreen", False)
    data.setdefault("fps", 30)
    data.setdefault("cameras", [])

    validate(data)
    return data
