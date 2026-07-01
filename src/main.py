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

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox

from .config import ConfigError, load
from .grid_widget import GridWidget
from .stream_reader import StreamReader

logger = logging.getLogger("camgrid")


class CameraGridWindow(QMainWindow):
    """Main application window containing the camera grid."""

    def __init__(self, config: dict) -> None:
        super().__init__()
        self._config = config
        self._readers: list[StreamReader] = []
        self._setup_window()
        self._setup_cameras()
        self._setup_grid()

    def _setup_window(self) -> None:
        """Configure the main window."""
        self.setWindowTitle(self._config["title"])
        self.setStyleSheet("background-color: #0d0d1a;")

        # Start maximized by default (or fullscreen if configured)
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
        """Build the grid widget and set it as the central widget."""
        self._grid = GridWidget(
            cameras=self._readers,
            layout=self._config["layout"],
            fps=self._config.get("fps", 15),
        )
        self._grid.fullscreen_changed.connect(self._on_fullscreen_changed)
        self.setCentralWidget(self._grid)

    def _on_fullscreen_changed(self, fullscreen: bool) -> None:
        """Handle fullscreen toggle from the grid widget."""
        if fullscreen:
            self.showFullScreen()
        else:
            self.showMaximized()

    def closeEvent(self, event) -> None:
        """Clean up resources on close."""
        logger.info("Shutting down...")
        if hasattr(self, "_grid"):
            self._grid.stop_all()
        super().closeEvent(event)


def setup_logging() -> None:
    """Configure logging for the application."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    # Quiet down OpenCV and FFMPEG logging
    logging.getLogger("camgrid").setLevel(logging.INFO)


def main() -> None:
    """Application entry point."""
    setup_logging()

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

    window = CameraGridWindow(config)
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()