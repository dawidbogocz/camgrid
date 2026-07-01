"""
Edit Window — visual layout editor for Camera Grid.

Allows drag-to-reorder cameras, resize them (rowspan/colspan),
add/remove cameras, and save the layout back to config.json.
"""

import json
import logging
import shutil
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QPoint, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .stream_reader import StreamReader

logger = logging.getLogger("camgrid.edit")


# ---------------------------------------------------------------------------
# Camera dialog
# ---------------------------------------------------------------------------

class CameraDialog(QDialog):
    """Dialog to add or edit a camera."""

    def __init__(self, name: str = "", url: str = "", protocol: str = "rtsp", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Camera")
        self.setMinimumWidth(450)

        layout = QVBoxLayout(self)

        form = QFormLayout()
        self._name_input = QLineEdit(name)
        self._name_input.setPlaceholderText("e.g. Front Door")
        form.addRow("Name:", self._name_input)

        self._url_input = QLineEdit(url)
        self._url_input.setPlaceholderText("e.g. rtsp://192.168.1.100:554/stream1")
        form.addRow("URL:", self._url_input)

        self._protocol_input = QComboBox()
        self._protocol_input.addItems(["rtsp", "http", "https"])
        self._protocol_input.setCurrentText(protocol)
        form.addRow("Protocol:", self._protocol_input)

        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def get_data(self) -> dict:
        return {
            "name": self._name_input.text().strip(),
            "url": self._url_input.text().strip(),
            "protocol": self._protocol_input.currentText(),
        }


# ---------------------------------------------------------------------------
# Edit-mode camera cell
# ---------------------------------------------------------------------------

class CameraEditWidget(QWidget):
    """A camera cell in the edit grid — shows feed preview, drag bar, resize handle."""

    resize_started = Signal(int)      # camera index
    resize_moved = Signal(int, int)   # dx, dy (grid cells)
    resize_finished = Signal(int)     # camera index
    remove_requested = Signal(int)    # camera index

    RESIZE_HANDLE_SIZE = 16

    def __init__(self, reader: StreamReader, index: int, fps: int = 15, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.reader = reader
        self.index = index
        self.fps = fps

        self.setStyleSheet("background-color: #1a1a2e; border: 2px solid #2ecc71; border-radius: 6px;")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(0)

        # --- Top bar: name + remove button ---
        top_bar = QHBoxLayout()
        top_bar.setContentsMargins(0, 0, 0, 0)
        top_bar.setSpacing(4)

        self._name_label = QLabel(f"{reader.name}")
        self._name_label.setStyleSheet(
            "color: #fff; background: #2ecc71; padding: 4px 8px; "
            "border-radius: 4px; font-size: 12px; font-weight: 700;"
        )
        self._name_label.setCursor(Qt.CursorShape.OpenHandCursor)
        self._name_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        top_bar.addWidget(self._name_label)

        self._remove_btn = QPushButton("X")
        self._remove_btn.setFixedSize(24, 24)
        self._remove_btn.setStyleSheet(
            "QPushButton { background: #e74c3c; color: #fff; border: none; "
            "border-radius: 4px; font-weight: bold; font-size: 11px; }"
            "QPushButton:hover { background: #c0392b; }"
        )
        self._remove_btn.clicked.connect(lambda: self.remove_requested.emit(self.index))
        top_bar.addWidget(self._remove_btn)

        layout.addLayout(top_bar)

        # --- Feed preview (compact placeholder or actual frame) ---
        self._feed_label = QLabel()
        self._feed_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._feed_label.setStyleSheet("color: #555; font-size: 12px;")
        self._feed_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout.addWidget(self._feed_label, stretch=1)

        # --- Bottom bar: size label + resize handle area ---
        bottom_bar = QHBoxLayout()
        bottom_bar.setContentsMargins(0, 0, 0, 0)
        bottom_bar.setSpacing(4)

        self._pos_label = QLabel("1x1")
        self._pos_label.setStyleSheet("color: #888; font-size: 10px; padding: 2px 4px;")
        bottom_bar.addWidget(self._pos_label)
        bottom_bar.addStretch()

        # Resize handle area — an invisible widget that catches mouse events
        self._resize_area = QLabel()
        self._resize_area.setFixedSize(self.RESIZE_HANDLE_SIZE, self.RESIZE_HANDLE_SIZE)
        self._resize_area.setCursor(Qt.CursorShape.SizeFDiagCursor)
        self._resize_area.setStyleSheet("background: #2ecc71; border-radius: 2px;")
        self._resize_area.mousePressEvent = self._resize_press
        self._resize_area.mouseMoveEvent = self._resize_move
        self._resize_area.mouseReleaseEvent = self._resize_release
        bottom_bar.addWidget(self._resize_area)

        layout.addLayout(bottom_bar)

        # Resize drag state
        self._resizing = False
        self._resize_start_cell = QPoint()
        self._resize_cell_delta = QPoint(0, 0)

    def update_position_label(self, rowspan: int, colspan: int) -> None:
        self._pos_label.setText(f"{rowspan}x{colspan}")

    # -- Resize handle events --

    def _resize_press(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._resizing = True
            self._resize_cell_delta = QPoint(0, 0)
            self.resize_started.emit(self.index)
            event.accept()

    def _resize_move(self, event: QMouseEvent) -> None:
        if self._resizing:
            # Calculate delta in pixels, we'll convert to grid cells in the edit window
            delta = event.position().toPoint()
            self.resize_moved.emit(delta.x(), delta.y())
            event.accept()

    def _resize_release(self, event: QMouseEvent) -> None:
        if self._resizing:
            self._resizing = False
            self.resize_finished.emit(self.index)
            event.accept()


# ---------------------------------------------------------------------------
# Edit window
# ---------------------------------------------------------------------------

class EditWindow(QMainWindow):
    """Main edit window for visual camera layout editing.

    Features:
    - Drag camera name bars to reorder (swap positions)
    - Drag bottom-right handle to resize (change rowspan/colspan)
    - Add/remove cameras
    - Save layout to config.json
    - Switch to view mode
    """

    def __init__(self, config: dict, config_path: Path, readers: list[StreamReader]) -> None:
        super().__init__()
        self._config = config
        self._config_path = config_path
        self._readers = readers
        self._rows, self._cols = self._parse_layout(config.get("layout", "2x2"))
        self._positions: list[Optional[dict]] = []

        # Load existing positions from config
        for cam in config["cameras"]:
            self._positions.append(cam.get("position"))
        while len(self._positions) < len(self._readers):
            self._positions.append(None)

        self._edit_widgets: list[CameraEditWidget] = []
        self._drag_source_index: Optional[int] = None
        self._drag_over_index: Optional[int] = None

        # Resize tracking
        self._resizing_index: Optional[int] = None
        self._resize_start_grid: tuple[int, int, int, int] | None = None  # row, col, rowspan, colspan

        self.setWindowTitle(f"Edit Layout — {config.get('title', 'Camera Grid')}")
        self.setStyleSheet("background-color: #0d0d1a;")
        self.resize(1200, 800)

        self._setup_ui()
        self._build_edit_grid()

    # -- helpers --

    def _parse_layout(self, layout: str) -> tuple[int, int]:
        parts = layout.lower().split("x")
        return int(parts[0].strip()), int(parts[1].strip())

    # -- UI setup --

    def _setup_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # Toolbar
        toolbar = QWidget()
        toolbar.setFixedHeight(48)
        toolbar.setStyleSheet("background-color: #14142a; border-bottom: 1px solid #2a2a4a;")
        toolbar_layout = QHBoxLayout(toolbar)
        toolbar_layout.setContentsMargins(12, 6, 12, 6)
        toolbar_layout.setSpacing(8)

        title_label = QLabel(f"Layout Editor — {self._config.get('title', 'Camera Grid')}")
        title_label.setStyleSheet("color: #ddd; font-size: 15px; font-weight: 700;")
        toolbar_layout.addWidget(title_label)
        toolbar_layout.addStretch()

        toolbar_layout.addWidget(self._make_label("Grid:"))
        self._grid_size_combo = QComboBox()
        self._grid_size_combo.addItems(["1x1", "2x2", "3x3", "2x3", "3x2", "4x4", "5x5", "6x6"])
        self._grid_size_combo.setCurrentText(f"{self._rows}x{self._cols}")
        self._grid_size_combo.currentTextChanged.connect(self._on_grid_size_changed)
        self._grid_size_combo.setStyleSheet(
            "QComboBox { background: #2a2a4a; color: #ddd; border: none; "
            "border-radius: 4px; padding: 4px 8px; }"
            "QComboBox::drop-down { border: none; }"
        )
        toolbar_layout.addWidget(self._grid_size_combo)
        toolbar_layout.addSpacing(16)

        add_btn = self._make_button("+ Add Camera", "#2ecc71", "#27ae60")
        add_btn.clicked.connect(self._add_camera)
        toolbar_layout.addWidget(add_btn)
        toolbar_layout.addStretch()

        save_btn = self._make_button("Save Layout", "#3498db", "#2980b9")
        save_btn.clicked.connect(self._save_layout)
        toolbar_layout.addWidget(save_btn)

        view_btn = self._make_button("View Mode", "#9b59b6", "#8e44ad")
        view_btn.clicked.connect(self.close)
        toolbar_layout.addWidget(view_btn)

        main_layout.addWidget(toolbar)

        # Grid container
        self._grid_container = QWidget()
        self._grid_container.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._grid_layout = QGridLayout(self._grid_container)
        self._grid_layout.setSpacing(4)
        self._grid_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.addWidget(self._grid_container, stretch=1)

        # Status bar
        status = QWidget()
        status.setFixedHeight(32)
        status.setStyleSheet("background-color: #14142a; border-top: 1px solid #2a2a4a;")
        status_layout = QHBoxLayout(status)
        status_layout.setContentsMargins(12, 4, 12, 4)
        self._status_label = QLabel(
            "Drag camera name bars to reorder. "
            "Drag green resize handle (bottom-right) to enlarge cameras."
        )
        self._status_label.setStyleSheet("color: #888; font-size: 12px;")
        status_layout.addWidget(self._status_label)
        main_layout.addWidget(status)

    def _make_label(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setStyleSheet("color: #aaa; font-size: 12px;")
        return lbl

    def _make_button(self, text: str, bg: str, hover: str) -> QPushButton:
        btn = QPushButton(text)
        btn.setStyleSheet(
            f"QPushButton {{ background: {bg}; color: #fff; border: none; "
            f"border-radius: 4px; padding: 6px 16px; font-weight: bold; }}"
            f"QPushButton:hover {{ background: {hover}; }}"
        )
        return btn

    # -- Grid building --

    def _build_edit_grid(self) -> None:
        """Rebuild the edit grid from current positions."""
        for ew in self._edit_widgets:
            try:
                ew.deleteLater()
            except Exception:
                pass
        self._edit_widgets.clear()

        for i in reversed(range(self._grid_layout.count())):
            item = self._grid_layout.itemAt(i)
            if item and item.widget():
                item.widget().deleteLater()

        max_slots = self._rows * self._cols
        cameras_to_show = self._readers[:max_slots]
        occupied: set[tuple[int, int]] = set()

        for idx, reader in enumerate(cameras_to_show):
            pos = self._positions[idx] if idx < len(self._positions) else None

            if pos and "row" in pos and "col" in pos:
                row = min(pos["row"], self._rows - 1)
                col = min(pos["col"], self._cols - 1)
                rowspan = min(pos.get("rowspan", 1), self._rows - row)
                colspan = min(pos.get("colspan", 1), self._cols - col)
            else:
                # Find first free cell
                placed = False
                for r in range(self._rows):
                    for c in range(self._cols):
                        if (r, c) not in occupied:
                            row, col, rowspan, colspan = r, c, 1, 1
                            placed = True
                            break
                    if placed:
                        break

            for r in range(row, row + rowspan):
                for c in range(col, col + colspan):
                    occupied.add((r, c))

            ew = CameraEditWidget(reader, idx, fps=self._config.get("fps", 15))
            ew.remove_requested.connect(self._remove_camera)
            ew.resize_started.connect(self._on_resize_start)
            ew.resize_moved.connect(self._on_resize_move)
            ew.resize_finished.connect(self._on_resize_finish)

            # Wire drag on name label
            ew._name_label.mousePressEvent = lambda e, i=idx: self._on_drag_start(e, i)
            ew._name_label.mouseMoveEvent = self._on_drag_move
            ew._name_label.mouseReleaseEvent = self._on_drag_end

            self._grid_layout.addWidget(ew, row, col, rowspan, colspan)
            self._edit_widgets.append(ew)

        # Fill empty cells
        for r in range(self._rows):
            for c in range(self._cols):
                if (r, c) not in occupied:
                    spacer = QLabel()
                    spacer.setStyleSheet("background-color: #0d0d1a; border: 1px dashed #2a2a4a; border-radius: 4px;")
                    self._grid_layout.addWidget(spacer, r, c)

        self._update_position_labels()

    def _update_position_labels(self) -> None:
        for i, ew in enumerate(self._edit_widgets):
            idx = self._grid_layout.indexOf(ew)
            if idx >= 0:
                info = self._grid_layout.getItemPosition(idx)
                _, _, rowspan, colspan = info
                ew.update_position_label(rowspan, colspan)

    # -- grid size --

    def _on_grid_size_changed(self, layout: str) -> None:
        self._rows, self._cols = self._parse_layout(layout)
        for i in range(len(self._positions)):
            pos = self._positions[i]
            if pos and (pos["row"] >= self._rows or pos["col"] >= self._cols):
                self._positions[i] = None
        self._build_edit_grid()
        self._status_label.setText(f"Grid changed to {layout}")

    # -- Drag to reorder --

    def _on_drag_start(self, event: QMouseEvent, index: int) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_source_index = index
            event.accept()

    def _on_drag_move(self, event: QMouseEvent) -> None:
        if self._drag_source_index is None:
            return
        pos = event.globalPosition().toPoint()
        widget_under = QApplication.widgetAt(pos)

        target_index = None
        for i, ew in enumerate(self._edit_widgets):
            if ew == widget_under or ew.isAncestorOf(widget_under):
                target_index = i
                break

        if target_index is not None and target_index != self._drag_source_index:
            self._drag_over_index = target_index
            for i, ew in enumerate(self._edit_widgets):
                if i == target_index:
                    ew.setStyleSheet("background-color: #1a1a2e; border: 3px solid #f1c40f; border-radius: 6px;")
                else:
                    ew.setStyleSheet("background-color: #1a1a2e; border: 2px solid #2ecc71; border-radius: 6px;")

    def _on_drag_end(self, event: QMouseEvent) -> None:
        if self._drag_source_index is None:
            return

        source = self._drag_source_index
        target = self._drag_over_index

        if target is not None and source != target and target < len(self._readers) and source < len(self._readers):
            # Swap positions and readers
            self._readers[source], self._readers[target] = self._readers[target], self._readers[source]
            self._positions[source], self._positions[target] = self._positions[target], self._positions[source]
            self._build_edit_grid()
            self._status_label.setText("Camera reordered")

        # Reset visual
        for ew in self._edit_widgets:
            ew.setStyleSheet("background-color: #1a1a2e; border: 2px solid #2ecc71; border-radius: 6px;")

        self._drag_source_index = None
        self._drag_over_index = None

    # -- Resize --

    def _on_resize_start(self, index: int) -> None:
        self._resizing_index = index
        # Find current grid position of this camera
        if index < len(self._edit_widgets):
            ew = self._edit_widgets[index]
            idx = self._grid_layout.indexOf(ew)
            if idx >= 0:
                info = self._grid_layout.getItemPosition(idx)
                self._resize_start_grid = info  # row, col, rowspan, colspan

    def _on_resize_move(self, dx: int, dy: int) -> None:
        """Handle resize handle drag — convert pixel delta to grid cells."""
        if self._resizing_index is None or self._resize_start_grid is None:
            return

        # Calculate how many pixels per grid cell in this widget
        ew = self._edit_widgets[self._resizing_index]
        if not ew:
            return

        cell_w = max(ew.width() // max(self._resize_start_grid[3], 1), 20)
        cell_h = max(ew.height() // max(self._resize_start_grid[2], 1), 20)

        # Delta in grid cells (both positive = enlarging)
        dc = max(dx // cell_w, 0)
        dr = max(dy // cell_h, 0)

        row, col, rspan, cspan = self._resize_start_grid
        new_rspan = min(rspan + dr, self._rows - row)
        new_cspan = min(cspan + dc, self._cols - col)

        # Apply directly to position store
        pos = self._positions[self._resizing_index] or {}
        pos["row"] = row
        pos["col"] = col
        pos["rowspan"] = new_rspan
        pos["colspan"] = new_cspan
        self._positions[self._resizing_index] = pos

        # Rebuild grid
        self._build_edit_grid()

    def _on_resize_finish(self, index: int) -> None:
        self._resizing_index = None
        self._resize_start_grid = None
        self._status_label.setText("Camera resized — remember to Save Layout")

    # -- Add / Remove --

    def _add_camera(self) -> None:
        dialog = CameraDialog(parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            data = dialog.get_data()
            if not data["name"] or not data["url"]:
                QMessageBox.warning(self, "Invalid", "Name and URL are required.")
                return

            reader = StreamReader(
                name=data["name"],
                url=data["url"],
                protocol=data.get("protocol", "rtsp"),
            )
            reader.start(fps_limit=self._config.get("fps", 15))
            self._readers.append(reader)
            self._positions.append(None)

            self._build_edit_grid()
            self._status_label.setText(f"Added camera: {data['name']}")

    def _remove_camera(self, index: int) -> None:
        if len(self._readers) <= 1:
            QMessageBox.warning(self, "Cannot Remove", "At least one camera is required.")
            return

        reply = QMessageBox.question(
            self, "Remove Camera",
            f"Remove '{self._readers[index].name}' from the grid?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._readers[index].stop()
            self._readers.pop(index)
            self._positions.pop(index)
            self._build_edit_grid()
            self._status_label.setText("Camera removed")

    # -- Save --

    def _save_layout(self) -> None:
        """Save current camera list and positions back to config.json."""
        cameras_data = []
        for i, reader in enumerate(self._readers):
            pos = self._positions[i] if i < len(self._positions) else None
            # Validate position bounds
            position = None
            if pos and "row" in pos and "col" in pos:
                row = min(pos["row"], self._rows - 1)
                col = min(pos["col"], self._cols - 1)
                rowspan = min(pos.get("rowspan", 1), self._rows - row)
                colspan = min(pos.get("colspan", 1), self._cols - col)
                position = {"row": row, "col": col, "rowspan": rowspan, "colspan": colspan}

            cam_entry = {
                "name": reader.name,
                "url": reader.url,
                "protocol": reader.protocol,
            }
            if position:
                cam_entry["position"] = position
            cameras_data.append(cam_entry)

        self._config["cameras"] = cameras_data
        self._config["layout"] = f"{self._rows}x{self._cols}"

        try:
            if self._config_path.exists():
                backup = self._config_path.with_suffix(".json.bak")
                shutil.copy2(self._config_path, backup)

            with open(self._config_path, "w") as f:
                json.dump(self._config, f, indent=2)

            self._status_label.setText(f"Layout saved to {self._config_path.name}")
            logger.info("Layout saved to %s", self._config_path)
        except Exception as e:
            QMessageBox.critical(self, "Save Error", f"Failed to save config:\n{e}")

    def closeEvent(self, event) -> None:
        super().closeEvent(event)