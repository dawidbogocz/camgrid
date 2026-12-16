"""
Camera Grid — Multi-camera RTSP/HTTP viewer with VLC-native rendering.

Camera sources (checked in order):
  1. ``src/database.py`` — MySQL with hardcoded credentials (compiled into .exe)
  2. ``config.json`` ``cameras`` list — for development / fallback

If ``src/database.py`` exists and connects successfully, its cameras are
used and URLs stay out of config files. Otherwise the app falls back
to the cameras list in ``config.json``.
"""

import logging
import os
import sys
from pathlib import Path
from typing import Optional, Tuple

from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

try:
    from .camera_view import CameraView
    from .config import ConfigError, find_config, load
    from .database import fetch_cameras as _fetch_db
    from .native_raise import install_native_raise_filter
except ImportError:
    from camera_view import CameraView
    from config import ConfigError, find_config, load
    _fetch_db = None  # database.py not available — fall back to config
    from native_raise import install_native_raise_filter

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
        ``None`` if ``database.py`` module doesn't exist (import-level fallback).

    Raises:
        ConnectionError if DB is reachable but query fails.
        RuntimeError if the query returns unexpected data.
    """
    if _fetch_db is None:
        logger.info("No database.py module found — using config cameras")
        return None

    cameras = _fetch_db()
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

        title_label = QLabel(f"{self._config.get('title', 'Siatka Kamer')}")
        title_label.setStyleSheet("color: #ddd; font-size: 15px; font-weight: 700;")
        bar_layout.addWidget(title_label)
        bar_layout.addSpacing(12)

        # Camera toggle buttons — one per camera, click to show/hide
        self._cam_toggles: list[QPushButton] = []
        bar_layout.addWidget(QLabel("Kamery:"))
        for i, cam in enumerate(self._config.get("cameras", [])):
            name = cam.get("name", f"Kamera {i}")
            btn = QPushButton(name[:12])  # truncate long names
            btn.setFixedHeight(26)
            btn.setStyleSheet(
                "QPushButton { background: #2ecc71; color: #fff; border: none; "
                "border-radius: 4px; padding: 2px 10px; font-size: 11px; font-weight: bold; }"
                "QPushButton:hover { background: #27ae60; }"
            )
            btn.clicked.connect(lambda checked, idx=i: self._toggle_camera(idx))
            bar_layout.addWidget(btn)
            self._cam_toggles.append(btn)

        bar_layout.addStretch()

        self._status_label = QLabel(
            "Przeciągnij kamerę za pasek tytułu. "
            "Zmieniaj rozmiar za krawędzie. "
            "Krawędzie automatycznie przyciągają się do siebie."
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
        self._view.set_window_title(self._config.get("title", "Siatka Kamer"))
        layout.addWidget(self._view, stretch=1)

        self.setCentralWidget(central)
        self._update_cam_toggles()

    def _toggle_camera(self, index: int) -> None:
        """Toggle a camera's visibility and update its button style."""
        if not hasattr(self, "_view"):
            return
        widgets = self._view._cam_widgets
        if index < len(widgets):
            widgets[index]._toggle_visible()

    def _update_cam_toggles(self) -> None:
        """Update toggle button styles to match current visibility."""
        if not hasattr(self, "_view"):
            return
        power_states = self._view.get_power_states()
        for i, btn in enumerate(self._cam_toggles):
            if i < len(power_states) and power_states[i]:
                btn.setStyleSheet(
                    "QPushButton { background: #2ecc71; color: #fff; border: none; "
                    "border-radius: 4px; padding: 2px 10px; font-size: 11px; font-weight: bold; }"
                    "QPushButton:hover { background: #27ae60; }"
                )
            elif i < len(power_states):
                btn.setStyleSheet(
                    "QPushButton { background: #555; color: #888; border: none; "
                    "border-radius: 4px; padding: 2px 10px; font-size: 11px; font-weight: bold; }"
                    "QPushButton:hover { background: #666; }"
                )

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
    level = getattr(logging, os.environ.get("CAMGRID_LOGLEVEL", "INFO").upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    logging.getLogger("camgrid").setLevel(level)


def main() -> None:
    setup_logging()

    config_path = find_config()

    try:
        config = load()
    except ConfigError as e:
        print(f"CONFIG ERROR: {e}")
        sys.exit(1)

    # --- Try loading cameras from database.py (hardcoded credentials) ---
    db_mode = False
    try:
        db_cameras = _load_cameras_from_db()
        if db_cameras is not None:
            cameras, db_mode = db_cameras
            _merge_saved_positions(cameras, config.get("cameras", []))
            config["cameras"] = cameras
            logger.info("Loaded %d cameras from database", len(cameras))
    except Exception as e:
        logger.warning("Database load failed: %s — falling back to config cameras", e)
        db_mode = False

    if not db_mode:
        logger.info("Using cameras from config.json (%d)", len(config.get("cameras", [])))

    # --- Validate we have cameras from somewhere ---
    if not config.get("cameras"):
        print(
            "BŁĄD: Nie znaleziono kamer.\n"
            "Dodaj listę 'cameras' do config.json lub utwórz\n"
            "src/database.py ze swoimi danymi logowania.\n"
            "Zobacz src/database.example.py jako szablon."
        )
        sys.exit(1)

    app = QApplication(sys.argv)
    app.setApplicationName("Siatka Kamer")
    app.setOrganizationName("CamGrid")
    install_native_raise_filter()

    window = CameraGridWindow(config, config_path, db_mode=db_mode)
    if config.get("fullscreen", False):
        window.showFullScreen()
    else:
        window.showMaximized()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
