"""
Camera Grid — Single-window multi-camera viewer for RTSP/HTTP streams.

Usage:
    python -m src.main

All cameras are always freely draggable and resizable directly in the view.
No separate edit/view mode. Positions auto-save to config.
Edge snapping works like Windows window management.
"""

import logging
import sys
from pathlib import Path
from typing import Optional, Tuple

from PySide6.QtCore import QRect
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

from .camera_view import CameraDialog, CameraView
from .config import ConfigError, find_config, load
from .stream_reader import StreamReader

logger = logging.getLogger("camgrid")


def _load_fractions(
    config: dict,
) -> list[Optional[tuple[float, float, float, float]]]:
    """Extract fractional geometry from config entries.

    Reads 'frac' if present, otherwise falls back to pixel 'geometry'
    + 'parent_size' or 1200x800 default.
    """
    fractions: list[Optional[tuple[float, float, float, float]]] = []
    for cam in config["cameras"]:
        # New format: explicit fraction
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

        # No geometry at all — will auto-arrange
        fractions.append(None)
    return fractions


class CameraGridWindow(QMainWindow):
    """Main application window — single unified view, no edit/view split."""

    def __init__(self, config: dict, config_path: Path) -> None:
        super().__init__()
        self._config = config
        self._config_path = config_path
        self._readers: list[StreamReader] = []

        self._setup_window()
        self._setup_cameras()
        self._setup_view()

    def _setup_window(self) -> None:
        self.setWindowTitle(self._config["title"])
        self.setStyleSheet("background-color: #0d0d1a;")
        self.setMinimumSize(1024, 720)

    def _setup_cameras(self) -> None:
        for cam in self._config["cameras"]:
            reader = StreamReader(
                name=cam["name"],
                url=cam["url"],
                protocol=cam.get("protocol", "rtsp"),
            )
            reader.start(fps_limit=self._config.get("fps", 15))
            self._readers.append(reader)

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

        add_btn = self._make_btn("+ Add Camera", "#2ecc71", "#27ae60")
        add_btn.clicked.connect(self._add_camera)
        bar_layout.addWidget(add_btn)

        auto_btn = self._make_btn("Auto Arrange", "#f39c12", "#e67e22")
        auto_btn.clicked.connect(self._auto_arrange)
        bar_layout.addWidget(auto_btn)

        bar_layout.addStretch()

        self._status_label = QLabel(
            "Drag cameras by the title bar. Resize from edges. "
            "Edges snap together automatically."
        )
        self._status_label.setStyleSheet("color: #888; font-size: 12px;")
        bar_layout.addWidget(self._status_label)

        layout.addWidget(toolbar)

        # --- Camera view ---
        self._view = CameraView(
            cameras=self._readers,
            fractions=fractions,
            config_path=self._config_path,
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

    def _add_camera(self) -> None:
        dialog = CameraDialog(parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            data = dialog.get_data()
            if not data["name"] or not data["url"]:
                QMessageBox.warning(self, "Invalid", "Name and URL are required.")
                return
            self._view.add_camera(data["name"], data["url"], data.get("protocol", "rtsp"))
            self._status_label.setText(
                f"{len(self._readers)} cameras — drag to move, edges to resize"
            )

    def _auto_arrange(self) -> None:
        self._view._auto_arrange()
        self._view._build()
        self._status_label.setText(f"Auto-arranged {len(self._readers)} cameras")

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

    logger.info(
        "Starting Camera Grid: %d cameras, %d FPS",
        len(config["cameras"]),
        config.get("fps", 15),
    )

    app = QApplication(sys.argv)
    app.setApplicationName("Camera Grid")
    app.setOrganizationName("CamGrid")

    window = CameraGridWindow(config, config_path)
    if config.get("fullscreen", False):
        window.showFullScreen()
    else:
        window.showMaximized()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()