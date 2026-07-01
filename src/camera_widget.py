"""
Single camera display widget.

Displays a video stream from a StreamReader in a QLabel within a framed widget,
with a label showing the camera name and a connection status indicator.
"""

import logging
from typing import Optional

import cv2
import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QLabel, QSizePolicy, QVBoxLayout, QWidget

from .stream_reader import StreamReader

logger = logging.getLogger("camgrid.camera")


class CameraWidget(QWidget):
    """Widget that renders a single camera feed.

    Uses a QTimer to pull the latest frame from the StreamReader at a
    configurable interval. Displays a black placeholder + camera name when
    the stream is disconnected.
    """

    PLACEHOLDER_TEXT = "No Signal"
    RECONNECT_TEXT = "Reconnecting..."
    DISCONNECTED_COLOR = "#1a1a2e"
    CONNECTED_BORDER = "#2ecc71"
    DISCONNECTED_BORDER = "#e74c3c"

    def __init__(self, reader: StreamReader, fps: int = 15, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.reader = reader
        self._update_interval_ms = max(16, int(1000 / fps))

        self.setStyleSheet(f"""
            CameraWidget {{
                background-color: {self.DISCONNECTED_COLOR};
                border: 2px solid {self.DISCONNECTED_BORDER};
                border-radius: 6px;
            }}
        """)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self._setup_ui()

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._update_frame)
        self._timer.start(self._update_interval_ms)

    def _setup_ui(self) -> None:
        """Build the widget layout: video area + camera name label."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        self._video_label = QLabel(self.PLACEHOLDER_TEXT)
        self._video_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._video_label.setStyleSheet("color: #555; font-size: 18px; font-weight: bold;")
        self._video_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._video_label.setMinimumSize(160, 120)
        layout.addWidget(self._video_label, stretch=1)

        self._name_label = QLabel(self.reader.name)
        self._name_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._name_label.setStyleSheet(
            "color: #ccc; background: rgba(0,0,0,160); padding: 4px 10px; "
            "border-radius: 4px; font-size: 13px; font-weight: 600;"
        )
        layout.addWidget(self._name_label)

    def _update_frame(self) -> None:
        """Pull the latest frame from the reader and display it."""
        frame = self.reader.get_frame()

        if frame is not None and self.reader.connected:
            self._display_frame(frame)
            self.setStyleSheet(f"""
                CameraWidget {{
                    background-color: {self.DISCONNECTED_COLOR};
                    border: 2px solid {self.CONNECTED_BORDER};
                    border-radius: 6px;
                }}
            """)
        else:
            self._show_placeholder()

    def _display_frame(self, frame: np.ndarray) -> None:
        """Convert OpenCV BGR frame to QPixmap and display it."""
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        bytes_per_line = ch * w
        qimg = QImage(rgb.data.tobytes(), w, h, bytes_per_line, QImage.Format.Format_RGB888)

        # Scale to widget size while maintaining aspect ratio
        pixmap = QPixmap.fromImage(qimg)
        scaled = pixmap.scaled(
            self._video_label.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._video_label.setPixmap(scaled)

    def _show_placeholder(self) -> None:
        """Show a 'no signal' or 'reconnecting' placeholder."""
        text = self.RECONNECT_TEXT if self.reader.connected else self.PLACEHOLDER_TEXT
        self._video_label.setText(text)
        self._video_label.setPixmap(QPixmap())
        self.setStyleSheet(f"""
            CameraWidget {{
                background-color: {self.DISCONNECTED_COLOR};
                border: 2px solid {self.DISCONNECTED_BORDER};
                border-radius: 6px;
            }}
        """)

    def stop(self) -> None:
        """Stop the frame update timer."""
        self._timer.stop()

    def __del__(self) -> None:
        self.stop()
