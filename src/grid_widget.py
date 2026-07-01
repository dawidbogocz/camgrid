"""
Grid layout manager for camera feeds.

Arranges CameraWidget instances in a dynamic rows x cols grid.
Supports layout switching at runtime, fullscreen toggle, keyboard
shortcuts, and per-camera position (row/col/rowspan/colspan) for
custom layouts created in the Edit Window.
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

    Layouts are defined as strings like "2x2", "3x3" (rows x cols).
    Each camera can have an optional 'position' dict for custom placement
    (row, col, rowspan, colspan), otherwise they fill left-to-right.
    """

    fullscreen_changed = Signal(bool)

    LAYOUT_PRESETS = ["1x1", "2x2", "3x3", "2x3", "3x2", "4x4"]

    def __init__(
        self,
        cameras: list[StreamReader],
        layout: str = "2x2",
        fps: int = 15,
        positions: Optional[list[dict]] = None,
        edit_mode: bool = False,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._cameras = cameras
        self._fps = fps
        self._fullscreen = False
        self._edit_mode = edit_mode
        self._rows, self._cols = self._parse_layout(layout)
        self._positions = positions or []
        self._widgets: list[CameraWidget] = []

        # Pad positions to match camera count
        while len(self._positions) < len(self._cameras):
            self._positions.append(None)

        self.setStyleSheet("background-color: #0d0d1a;")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self._setup_ui()

    def _parse_layout(self, layout: str) -> tuple[int, int]:
        parts = layout.lower().split("x")
        return int(parts[0].strip()), int(parts[1].strip())

    def _setup_ui(self) -> None:
        """Build the main layout: grid area + control bar."""
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        self._grid_widget = QWidget()
        self._grid_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._grid_layout = QGridLayout(self._grid_widget)
        self._grid_layout.setSpacing(2)
        self._grid_layout.setContentsMargins(4, 4, 4, 4)
        main_layout.addWidget(self._grid_widget, stretch=1)

        self._control_bar = QWidget()
        self._control_bar.setFixedHeight(42)
        self._control_bar.setStyleSheet("background-color: #14142a; border-top: 1px solid #2a2a4a;")
        bar_layout = QHBoxLayout(self._control_bar)
        bar_layout.setContentsMargins(8, 4, 8, 4)
        bar_layout.setSpacing(6)

        for preset in self.LAYOUT_PRESETS:
            btn = QPushButton(preset)
            btn.setFixedSize(52, 28)
            btn.setStyleSheet(self._button_style(preset == f"{self._rows}x{self._cols}"))
            btn.clicked.connect(lambda checked, p=preset: self._switch_layout(p))
            bar_layout.addWidget(btn)

        bar_layout.addStretch()

        self._cam_count_label = QLabel(f"{len(self._cameras)} cameras")
        self._cam_count_label.setStyleSheet("color: #888; font-size: 12px; padding: 0 8px;")
        bar_layout.addWidget(self._cam_count_label)

        self._fs_btn = QPushButton("Fullscreen")
        self._fs_btn.setFixedSize(100, 28)
        self._fs_btn.setStyleSheet(self._button_style(False))
        self._fs_btn.clicked.connect(self._toggle_fullscreen)
        bar_layout.addWidget(self._fs_btn)

        main_layout.addWidget(self._control_bar)

        self._build_grid()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def _button_style(self, active: bool) -> str:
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
        """(Re)build the grid layout using stored positions or auto-fill."""
        for widget in self._widgets:
            widget.stop()
        for i in reversed(range(self._grid_layout.count())):
            item = self._grid_layout.itemAt(i)
            if item and item.widget():
                item.widget().deleteLater()
        self._widgets.clear()

        max_slots = self._rows * self._cols
        cameras_to_show = self._cameras[:max_slots]

        # Track occupied cells
        occupied: set[tuple[int, int]] = set()

        for idx, reader in enumerate(cameras_to_show):
            pos = self._positions[idx] if idx < len(self._positions) else None

            if pos and "row" in pos and "col" in pos:
                row = pos["row"]
                col = pos["col"]
                rowspan = pos.get("rowspan", 1)
                colspan = pos.get("colspan", 1)
            else:
                # Auto-fill: find first free cell
                placed = False
                for r in range(self._rows):
                    for c in range(self._cols):
                        if (r, c) not in occupied:
                            row, col = r, c
                            rowspan, colspan = 1, 1
                            placed = True
                            break
                    if placed:
                        break

            # Mark occupied cells
            for r in range(row, min(row + rowspan, self._rows)):
                for c in range(col, min(col + colspan, self._cols)):
                    occupied.add((r, c))

            widget = CameraWidget(reader, fps=self._fps, edit_mode=self._edit_mode)
            self._grid_layout.addWidget(widget, row, col, rowspan, colspan)
            self._widgets.append(widget)

        # Fill remaining empty slots with spacers
        for r in range(self._rows):
            for c in range(self._cols):
                if (r, c) not in occupied:
                    spacer = QLabel()
                    spacer.setStyleSheet("background-color: #0d0d1a;")
                    self._grid_layout.addWidget(spacer, r, c)

        current_layout = f"{self._rows}x{self._cols}"
        for btn in self._control_bar.findChildren(QPushButton):
            if btn.text() in self.LAYOUT_PRESETS:
                btn.setStyleSheet(self._button_style(btn.text() == current_layout))

    def _switch_layout(self, layout: str) -> None:
        self._rows, self._cols = self._parse_layout(layout)
        # Clear positions when switching layout presets
        self._positions = [None] * len(self._cameras)
        self._build_grid()
        logger.info("Switched to layout %s", layout)

    def _toggle_fullscreen(self) -> None:
        self._fullscreen = not self._fullscreen
        self.fullscreen_changed.emit(self._fullscreen)
        self._fs_btn.setText("Exit Fullscreen" if self._fullscreen else "Fullscreen")
        self._fs_btn.setStyleSheet(self._button_style(self._fullscreen))

    def keyPressEvent(self, event) -> None:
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
        for widget in self._widgets:
            widget.stop()
        for reader in self._cameras:
            reader.stop()

    @property
    def fullscreen(self) -> bool:
        return self._fullscreen

    @property
    def grid_rows(self) -> int:
        return self._rows

    @property
    def grid_cols(self) -> int:
        return self._cols

    def get_positions(self) -> list[dict]:
        """Return the current camera positions from the grid layout."""
        positions = []
        for i, widget in enumerate(self._widgets):
            idx = self._grid_layout.indexOf(widget)
            if idx >= 0:
                info = self._grid_layout.getItemPosition(idx)
                row, col, rowspan, colspan = info
                positions.append({
                    "row": row,
                    "col": col,
                    "rowspan": rowspan,
                    "colspan": colspan,
                })
            else:
                positions.append({"row": 0, "col": 0, "rowspan": 1, "colspan": 1})
        # Pad for any cameras beyond what's shown
        while len(positions) < len(self._cameras):
            positions.append({"row": 0, "col": 0, "rowspan": 1, "colspan": 1})
        return positions

    def __del__(self) -> None:
        self.stop_all()