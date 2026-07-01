"""
Camera Grid — Multi-camera grid viewer for RTSP/HTTP streams.

Usage:
    python -m src.main

Config:
    Edit config.json (see config.example.json) with your camera URLs.
    Set CAMGRID_CONFIG env var to use a different path.

Controls:
    1-4     Switch grid layout
    F       Toggle fullscreen
    Escape  Exit fullscreen
"""

import logging
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QHBoxLayout, QMainWindow, QMessageBox, QPushButton, QVBoxLayout, QWidget

from .config import ConfigError, find_config, load
from .edit_window import EditWindow
from .grid_widget import GridWidget
from .stream_reader import StreamReader

logger = logging.getLogger("camgrid")


class CameraGridWindow(QMainWindow):
    """Main application window containing the camera grid."""

    def __init__(self, config: dict, config_path: Path) -> None:
        super().__init__()
        self._config = config
        self._config_path = config_path
        self._readers: list[StreamReader] = []
        self._edit_open = False
        self._setup_window()
        self._setup_cameras()
        self._setup_grid()

    def _setup_window(self) -> None:
        """Configure the main window."""
        self.setWindowTitle(self._config["title"])
        self.setStyleSheet("background-color: #0d0d1a;")

        if self._config.get("fullscreen", False):
            self.showFullScreen()
        else:
            self.showMaximized()

    def _setup_cameras(self) -> None:
        """Create stream readers from the config."""
        for cam in self._config["cameras"]:
            reader = StreamReader(
                name=cam["name"],
                url=cam["url"],
                protocol=cam.get("protocol", "rtsp"),
            )
            reader.start(fps_limit=self._config.get("fps", 15))
            self._readers.append(reader)

    def _setup_grid(self) -> None:
        """Build the grid widget with positions from config."""
        positions = [
            cam.get("position")
            for cam in self._config["cameras"]
        ]

        self._grid = GridWidget(
            cameras=self._readers,
            layout=self._config["layout"],
            fps=self._config.get("fps", 15),
            positions=positions,
        )
        self._grid.fullscreen_changed.connect(self._on_fullscreen_changed)

        # Wrap grid in a central widget with an edit button bar
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Edit mode toolbar (hidden by default, shown on hover or always)
        edit_bar = QWidget()
        edit_bar.setFixedHeight(36)
        edit_bar.setStyleSheet("background-color: #14142a; border-bottom: 1px solid #2a2a4a;")
        bar_layout = QHBoxLayout(edit_bar)
        bar_layout.setContentsMargins(8, 2, 8, 2)

        edit_btn = QPushButton("Edit Layout")
        edit_btn.setStyleSheet(
            "QPushButton { background: #9b59b6; color: #fff; border: none; "
            "border-radius: 4px; padding: 4px 16px; font-weight: bold; font-size: 12px; }"
            "QPushButton:hover { background: #8e44ad; }"
        )
        edit_btn.clicked.connect(self._open_edit_window)
        bar_layout.addWidget(edit_btn)
        bar_layout.addStretch()

        layout.addWidget(edit_bar)
        layout.addWidget(self._grid, stretch=1)

        self.setCentralWidget(central)

    def _open_edit_window(self) -> None:
        """Open the visual layout editor."""
        if self._edit_open:
            return
        self._edit_open = True

        self._edit_window = EditWindow(self._config, self._config_path, self._readers)
        self._edit_window.show()
        self._edit_window.finished.connect(self._on_edit_closed)

    def _on_edit_closed(self) -> None:
        """Reload view when edit window closes."""
        self._edit_open = False

        # Reload config to pick up any saved changes
        try:
            self._config = load(self._config_path)
        except Exception as e:
            logger.warning("Could not reload config: %s", e)

        # Rebuild the grid with new positions
        positions = [
            cam.get("position")
            for cam in self._config["cameras"]
        ]

        # Update title
        self.setWindowTitle(self._config["title"])

        self._grid = GridWidget(
            cameras=self._readers,
            layout=self._config["layout"],
            fps=self._config.get("fps", 15),
            positions=positions,
        )
        self._grid.fullscreen_changed.connect(self._on_fullscreen_changed)

        # Rebuild central widget
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        edit_bar = QWidget()
        edit_bar.setFixedHeight(36)
        edit_bar.setStyleSheet("background-color: #14142a; border-bottom: 1px solid #2a2a4a;")
        bar_layout = QHBoxLayout(edit_bar)
        bar_layout.setContentsMargins(8, 2, 8, 2)

        edit_btn = QPushButton("Edit Layout")
        edit_btn.setStyleSheet(
            "QPushButton { background: #9b59b6; color: #fff; border: none; "
            "border-radius: 4px; padding: 4px 16px; font-weight: bold; font-size: 12px; }"
            "QPushButton:hover { background: #8e44ad; }"
        )
        edit_btn.clicked.connect(self._open_edit_window)
        bar_layout.addWidget(edit_btn)
        bar_layout.addStretch()

        layout.addWidget(edit_bar)
        layout.addWidget(self._grid, stretch=1)

        self.setCentralWidget(central)

        if self._config.get("fullscreen", False):
            self.showFullScreen()
        else:
            self.showMaximized()

    def _on_fullscreen_changed(self, fullscreen: bool) -> None:
        if fullscreen:
            self.showFullScreen()
        else:
            self.showMaximized()

    def closeEvent(self, event) -> None:
        logger.info("Shutting down...")
        if hasattr(self, "_grid"):
            self._grid.stop_all()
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
        "Starting Camera Grid: %d cameras, layout %s, %d FPS",
        len(config["cameras"]),
        config["layout"],
        config.get("fps", 15),
    )

    app = QApplication(sys.argv)
    app.setApplicationName("Camera Grid")
    app.setOrganizationName("CamGrid")

    window = CameraGridWindow(config, config_path)
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()