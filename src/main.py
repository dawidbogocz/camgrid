"""
Camera Grid — Multi-camera RTSP/HTTP viewer with VLC-native rendering.

Usage:
    python -m src.main

All cameras use VLC for hardware-accelerated video playback directly
into Qt widgets. No frame decoding in Python — smooth as OBS.
Cameras are freely draggable, resizable, and snap like Windows windows.

Camera sources:
  - config.json ``cameras`` list (original mode)
  - config.json ``database`` section → MySQL query (URLs hidden from users)
"""

import logging
import sys
from pathlib import Path
from typing import Optional, Tuple

from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

try:
    from .camera_view import CameraDialog, CameraView
    from .config import ConfigError, find_config, load
    from .database import fetch_cameras
except ImportError:
    from camera_view import CameraDialog, CameraView
    from config import ConfigError, find_config, load
    from database import fetch_cameras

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

    def _make_btn(self, text: str, bg: str, hover: str) -> QPushButton:
        btn = QPushButton(text)
        btn.setStyleSheet(
            f"QPushButton {{ background: {bg}; color: #fff; border: none; "
            f"border-radius: 4px; padding: 6px 16px; font-weight: bold; }}"
            f"QPushButton:hover {{ background: {hover}; }}"
        )
        return btn

    def show_warning(self, title: str, message: str) -> None:
        QMessageBox.warning(self, title, message)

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

    db_mode = bool(config.get("database"))

    # Load cameras from DB if configured
    if db_mode:
        logger.info("Database source configured — fetching cameras from MySQL...")
        try:
            cameras = fetch_cameras(config["database"])
            if not cameras:
                print("WARNING: No cameras returned from database for this hostname.")
                print("Check that the hostname maps to cameras in your DB.")
                sys.exit(1)

            # Merge saved positions from config by camera name
            # This preserves the user's layout across reloads
            saved_cameras = {
                c["name"]: c for c in config.get("cameras", [])
                if isinstance(c, dict) and "name" in c and "frac" in c
            }
            for cam in cameras:
                saved = saved_cameras.get(cam["name"])
                if saved:
                    cam["frac"] = saved["frac"]

            config["cameras"] = cameras
            logger.info("Loaded %d cameras from DB", len(cameras))
        except (ConnectionError, RuntimeError) as e:
            print(f"DATABASE ERROR: {e}")
            sys.exit(1)
    else:
        logger.info(
            "Starting Camera Grid: %d cameras",
            len(config["cameras"]),
        )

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
