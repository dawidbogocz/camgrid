"""
Camera Grid — Multi-camera RTSP/HTTP viewer with VLC-native rendering.

Camera sources (checked in order):
  1. ``src/database.py`` — MySQL with hardcoded credentials (compiled into .exe)
  2. ``config.json`` ``cameras`` list — for development / fallback

If ``src/database.py`` exists and connects successfully, its cameras are
used and URLs stay out of config files. Otherwise the app falls back
to the cameras list in ``config.json``.
"""

import json
import logging
import sys
from pathlib import Path
from typing import Optional, Tuple

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

try:
    from .camera_view import CameraDialog, CameraView
    from .config import ConfigError, find_config, load
except ImportError:
    from camera_view import CameraDialog, CameraView
    from config import ConfigError, find_config, load

logger = logging.getLogger("camgrid")


def _load_fractions(
    config: dict,
) -> list[Optional[tuple[float, float, float, float]]]:
    """Extract fractional geometry from config entries."""
    fractions: list[Optional[tuple[float, float, float, float]]] = []
    for cam in config["cameras"]:
        f = cam.get("frac")
        if f:
            fractions.append((f["x"], f["y"], f["width"], f["height"]))
            continue
        # Old format: pixel geometry + parent_size
        g = cam.get("geometry")
        ps = cam.get("parent_size", {"width": 1200, "height": 900})
        if g:
            pw, ph = ps["width"], ps["height"]
            frac = (
                g["x"] / max(pw, 1),
                g["y"] / max(ph, 1),
                g["width"] / max(pw, 1),
                g["height"] / max(ph, 1),
            )
            fractions.append(frac)
            continue
        fractions.append(None)
    return fractions


def _load_cameras_from_db() -> Optional[tuple[list[dict], bool]]:
    """Try to load cameras from database.py.

    Returns:
        ``(cameras_list, True)`` on success — True = DB mode.
        ``None`` if ``database.py`` doesn't exist (no DB configured).

    Raises:
        ConnectionError if DB is reachable but query fails.
        RuntimeError if the query returns unexpected data.
    """
    try:
        from .database import fetch_cameras as _fetch
    except ImportError:
        try:
            from database import fetch_cameras as _fetch  # type: ignore
        except ImportError:
            logger.info("No database.py found — using config cameras")
            return None

    cameras = _fetch()
    if not cameras:
        raise RuntimeError("Database returned no cameras for this hostname")
    return (cameras, True)


def _merge_saved_positions(
    cameras: list[dict],
    saved_config: list[dict],
) -> None:
    """Merge fractional positions from saved config into DB cameras by name."""
    saved_map = {
        c["name"]: c for c in saved_config
        if isinstance(c, dict) and "name" in c and "frac" in c
    }
    for cam in cameras:
        saved = saved_map.get(cam["name"])
        if saved:
            cam["frac"] = saved["frac"]


class CameraGridWindow(QMainWindow):
    """Main application window."""

    def __init__(self, config: dict, config_path: Path, db_mode: bool = False) -> None:
        super().__init__()
        self._config = config
        self._config_path = config_path
        self._db_mode = db_mode
        self._setup_window()
        self._setup_view()

    def _setup_window(self) -> None:
        self.setWindowTitle(self._config["title"])
        self.setStyleSheet("background-color: #0d0d1a;")
        self.setMinimumSize(1024, 720)

    def _setup_view(self) -> None:
        fractions = _load_fractions(self._config)

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # --- Toolbar ---
        toolbar = QWidget()
        toolbar.setFixedHeight(48)
        toolbar.setStyleSheet("background-color: #14142a; border-bottom: 1px solid #2a2a4a;")
        bar_layout = QHBoxLayout(toolbar)
        bar_layout.setContentsMargins(12, 6, 12, 6)
        bar_layout.setSpacing(8)

        title_label = QLabel(f"{self._config.get('title', 'Camera Grid')}")
        title_label.setStyleSheet("color: #ddd; font-size: 15px; font-weight: 700;")
        bar_layout.addWidget(title_label)
        bar_layout.addStretch()

        db_indicator = QLabel()
        if self._db_mode:
            db_indicator.setText(" DB")
            db_indicator.setStyleSheet(
                "color: #2ecc71; font-size: 11px; font-weight: 600; "
                "background: #1a3a1a; border: 1px solid #2ecc71; "
                "border-radius: 3px; padding: 2px 6px;"
            )
        else:
            db_indicator.setText(" Local")
            db_indicator.setStyleSheet(
                "color: #888; font-size: 11px; font-weight: 600; "
                "background: #1a1a2a; border: 1px solid #444; "
                "border-radius: 3px; padding: 2px 6px;"
            )
        bar_layout.addWidget(db_indicator)

        # Camera selector dropdown
        self._cam_selector = QComboBox()
        self._cam_selector.setMinimumWidth(180)
        self._cam_selector.setStyleSheet(
            "QComboBox { background: #2a2a4a; color: #ddd; border: none; "
            "border-radius: 4px; padding: 4px 8px; font-size: 12px; }"
            "QComboBox::drop-down { border: none; }"
            "QComboBox QAbstractItemView { background: #1a1a2e; color: #ddd; "
            "selection-background-color: #2ecc71; }"
        )
        self._cam_selector.currentIndexChanged.connect(self._on_camera_selected)
        bar_layout.addWidget(self._cam_selector)

        bar_layout.addStretch()

        self._status_label = QLabel(
            "Drag cameras by the title bar. Resize from edges. "
            "Edges snap together automatically."
        )
        self._status_label.setStyleSheet("color: #888; font-size: 12px;")
        bar_layout.addWidget(self._status_label)

        layout.addWidget(toolbar)

        # --- Camera view (VLC-based) ---
        self._view = CameraView(
            cameras=self._config["cameras"],
            fractions=fractions,
            config_path=self._config_path,
            db_mode=self._db_mode,
        )
        self._view.set_window_title(self._config.get("title", "Camera Grid"))
        layout.addWidget(self._view, stretch=1)

        self.setCentralWidget(central)
        self._populate_cam_selector()

    def _populate_cam_selector(self) -> None:
        """Fill the camera dropdown with camera names and power state."""
        self._cam_selector.blockSignals(True)
        self._cam_selector.clear()
        power_states = self._view.get_power_states() if hasattr(self, "_view") else []
        for i, cam in enumerate(self._config.get("cameras", [])):
            name = cam.get("name", f"Camera {i}")
            power = power_states[i] if i < len(power_states) else True
            label = f"  {name}  " if power else f"  {name} (hidden)  "
            self._cam_selector.addItem(label, i)
        self._cam_selector.blockSignals(False)

    def _on_camera_selected(self, index: int) -> None:
        """Raise the selected camera to front. Turn it on if off."""
        if index < 0:
            return
        cam_index = self._cam_selector.currentData()
        if cam_index is not None and hasattr(self, "_view"):
            self._view.raise_camera_by_index(cam_index)
            # Turn on if powered off
            power_states = self._view.get_power_states()
            if cam_index < len(power_states) and not power_states[cam_index]:
                widgets = self._view._cam_widgets
                if cam_index < len(widgets):
                    widgets[cam_index]._toggle_visible()

    def _make_btn(self, text: str, bg: str, hover: str) -> QPushButton:
        btn = QPushButton(text)
        btn.setStyleSheet(
            f"QPushButton {{ background: {bg}; color: #fff; border: none; "
            f"border-radius: 4px; padding: 6px 16px; font-weight: bold; }}"
            f"QPushButton:hover {{ background: {hover}; }}"
        )
        return btn

    def closeEvent(self, event) -> None:
        logger.info("Shutting down — saving layout...")
        if hasattr(self, "_view"):
            self._view.save_now()
            self._view.stop_all()
        super().closeEvent(event)


def setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    logging.getLogger("camgrid").setLevel(logging.INFO)


def main() -> None:
    setup_logging()

    config_path = find_config()

    try:
        config = load()
    except FileNotFoundError as e:
        print(f"ERROR: {e}")
        print("Copy config.example.json to config.json and edit it with your camera details.")
        sys.exit(1)
    except ConfigError as e:
        print(f"CONFIG ERROR: {e}")
        sys.exit(1)

    # --- Try loading cameras from database.py (hardcoded credentials) ---
    db_cameras = _load_cameras_from_db()
    if db_cameras is not None:
        cameras, db_mode = db_cameras
        _merge_saved_positions(cameras, config.get("cameras", []))
        config["cameras"] = cameras
        logger.info("Loaded %d cameras from database", len(cameras))
    else:
        db_mode = False
        logger.info("Using cameras from config.json (%d)", len(config.get("cameras", [])))

    # --- Validate we have cameras from somewhere ---
    if not config.get("cameras"):
        print(
            "ERROR: No cameras found.\n"
            "Either add a 'cameras' list to config.json, or create\n"
            "src/database.py with hardcoded credentials.\n"
            "See src/database.example.py for a template."
        )
        sys.exit(1)

    app = QApplication(sys.argv)
    app.setApplicationName("Camera Grid")
    app.setOrganizationName("CamGrid")

    window = CameraGridWindow(config, config_path, db_mode=db_mode)
    if config.get("fullscreen", False):
        window.showFullScreen()
    else:
        window.showMaximized()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
