"""
Grid layout manager for camera feeds.

Arranges CameraWidget instances in a dynamic rows x cols grid.
Supports layout switching at runtime, fullscreen toggle, and keyboard
shortcuts for common actions.
"""

import logging
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .camera_widget import CameraWidget
from .stream_reader import StreamReader

logger = logging.getLogger("camgrid.grid")


class GridWidget(QWidget):
    """Container that displays camera widgets in a rows x cols grid.

    Layouts are defined as strings like "2x2", "3x3", "2x3" (rows x cols).
    Cameras fill left-to-right, top-to-bottom. Empty slots show as blank.
    """

    fullscreen_changed = Signal(bool)

    # Predefined layout options for quick switching
    LAYOUT_PRESETS = ["1x1", "2x2", "3x3", "2x3", "3x2", "4x4"]

    def __init__(self, cameras: list[StreamReader], layout: str = "2x2", fps: int = 15, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._cameras = cameras
        self._fps = fps
        self._fullscreen = False
        self._rows, self._cols = self._parse_layout(layout)
        self._widgets: list[CameraWidget] = []

        self.setStyleSheet("background-color: #0d0d1a;")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self._setup_ui()

    def _parse_layout(self, layout: str) -> tuple[int, int]:
        """Parse 'rows x cols' string into (rows, cols)."""
        parts = layout.lower().split("x")
        return int(parts[0].strip()), int(parts[1].strip())

    def _setup_ui(self) -> None:
        """Build the main layout."""
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # --- Grid area ---
        self._grid_widget = QWidget()
        self._grid_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._grid_layout = QGridLayout(self._grid_widget)
        self._grid_layout.setSpacing(2)
        self._grid_layout.setContentsMargins(4, 4, 4, 4)
        main_layout.addWidget(self._grid_widget, stretch=1)

        # --- Bottom bar (layout switcher, fullscreen button, FPS) ---
        self._control_bar = QWidget()
        self._control_bar.setFixedHeight(42)
        self._control_bar.setStyleSheet("background-color: #14142a; border-top: 1px solid #2a2a4a;")
        bar_layout = QHBoxLayout(self._control_bar)
        bar_layout.setContentsMargins(8, 4, 8, 4)
        bar_layout.setSpacing(6)

        # Layout switcher buttons
        for preset in self.LAYOUT_PRESETS:
            btn = QPushButton(preset)
            btn.setFixedSize(52, 28)
            btn.setStyleSheet(self._button_style(preset == f"{self._rows}x{self._cols}"))
            btn.clicked.connect(lambda checked, p=preset: self._switch_layout(p))
            bar_layout.addWidget(btn)

        bar_layout.addStretch()

        # Camera count label
        self._cam_count_label = QLabel(f"{len(self._cameras)} cameras")
        self._cam_count_label.setStyleSheet("color: #888; font-size: 12px; padding: 0 8px;")
        bar_layout.addWidget(self._cam_count_label)

        # Fullscreen button
        self._fs_btn = QPushButton("Fullscreen")
        self._fs_btn.setFixedSize(100, 28)
        self._fs_btn.setStyleSheet(self._button_style(False))
        self._fs_btn.clicked.connect(self._toggle_fullscreen)
        bar_layout.addWidget(self._fs_btn)

        main_layout.addWidget(self._control_bar)

        # Build initial grid
        self._build_grid()

        # Keyboard shortcuts via keyPressEvent
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def _button_style(self, active: bool) -> str:
        """Stylesheet for control bar buttons."""
        if active:
            return (
                "QPushButton { background: #2ecc71; color: #fff; border: none; "
                "border-radius: 4px; font-size: 12px; font-weight: bold; }"
                "QPushButton:hover { background: #27ae60; }"
            )
        return (
            "QPushButton { background: #2a2a4a; color: #aaa; border: none; "
            "border-radius: 4px; font-size: 12px; }"
            "QPushButton:hover { background: #3a3a5a; color: #ddd; }"
        )

    def _build_grid(self) -> None:
        """(Re)build the grid layout with current cameras."""
        # Clear existing widgets
        for widget in self._widgets:
            widget.stop()
        for i in reversed(range(self._grid_layout.count())):
            item = self._grid_layout.itemAt(i)
            if item and item.widget():
                item.widget().deleteLater()
        self._widgets.clear()

        # Stop all readers first (they keep running from previous grid)
        # Actually readers persist, only the display widgets are recreated

        max_slots = self._rows * self._cols
        cameras_to_show = self._cameras[:max_slots]

        for idx, reader in enumerate(cameras_to_show):
            row = idx // self._cols
            col = idx % self._cols
            widget = CameraWidget(reader, fps=self._fps)
            self._grid_layout.addWidget(widget, row, col)
            self._widgets.append(widget)

        # Fill remaining slots with empty spacers
        for idx in range(len(cameras_to_show), max_slots):
            row = idx // self._cols
            col = idx % self._cols
            spacer = QLabel()
            spacer.setStyleSheet("background-color: #0d0d1a;")
            self._grid_layout.addWidget(spacer, row, col)

        # Update button active states
        current_layout = f"{self._rows}x{self._cols}"
        for btn in self._control_bar.findChildren(QPushButton):
            if btn.text() in self.LAYOUT_PRESETS:
                btn.setStyleSheet(self._button_style(btn.text() == current_layout))

    def _switch_layout(self, layout: str) -> None:
        """Switch to a different grid layout."""
        self._rows, self._cols = self._parse_layout(layout)
        self._build_grid()
        logger.info("Switched to layout %s", layout)

    def _toggle_fullscreen(self) -> None:
        """Toggle fullscreen mode."""
        self._fullscreen = not self._fullscreen
        self.fullscreen_changed.emit(self._fullscreen)
        self._fs_btn.setText("Exit Fullscreen" if self._fullscreen else "Fullscreen")
        self._fs_btn.setStyleSheet(self._button_style(self._fullscreen))

    def keyPressEvent(self, event) -> None:
        """Handle keyboard shortcuts."""
        key = event.key()

        if key == Qt.Key.Key_Escape:
            if self._fullscreen:
                self._toggle_fullscreen()
        elif key == Qt.Key.Key_F:
            self._toggle_fullscreen()
        elif key == Qt.Key.Key_1:
            self._switch_layout("1x1")
        elif key == Qt.Key.Key_2:
            self._switch_layout("2x2")
        elif key == Qt.Key.Key_3:
            self._switch_layout("3x3")
        elif key == Qt.Key.Key_4:
            self._switch_layout("4x4")

        super().keyPressEvent(event)

    def stop_all(self) -> None:
        """Stop all camera widgets and readers."""
        for widget in self._widgets:
            widget.stop()
        for reader in self._cameras:
            reader.stop()

    @property
    def fullscreen(self) -> bool:
        return self._fullscreen

    def __del__(self) -> None:
        self.stop_all()