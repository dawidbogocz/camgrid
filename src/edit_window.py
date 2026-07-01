"""
Edit Window — free-form visual layout editor.

Each camera is a freely draggable, resizable window on a canvas.
Drag by the title bar, resize from any edge or corner.
Positions are saved back as pixel geometry (x, y, w, h).
"""

import json
import logging
import shutil
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QRect, Signal
from PySide6.QtGui import QMouseEvent, QResizeEvent
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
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

# Resize zone constants
ZONE_NONE = 0
ZONE_TOP = 1
ZONE_BOTTOM = 2
ZONE_LEFT = 3
ZONE_RIGHT = 4
ZONE_TOPLEFT = 5
ZONE_TOPRIGHT = 6
ZONE_BOTTOMLEFT = 7
ZONE_BOTTOMRIGHT = 8

RESIZE_MARGIN = 8  # px from edge to activate resize zone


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
# Free-form draggable/resizable camera cell
# ---------------------------------------------------------------------------

class DraggableCamera(QWidget):
    """A camera window that can be freely dragged and resized.

    Drag by the title bar. Resize from any edge or corner (8 zones).
    Emits signals on geometry changes so the edit window can track positions.
    """

    geometry_changed = Signal(int, int, int, int)  # x, y, w, h
    remove_requested = Signal(int)

    def __init__(self, reader: StreamReader, index: int, fps: int = 15, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.reader = reader
        self.index = index
        self._fps = fps

        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet("background-color: #1a1a2e; border: 2px solid #2ecc71; border-radius: 6px;")
        self.setMinimumSize(160, 120)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(0)

        # Title bar
        title_bar = QHBoxLayout()
        title_bar.setContentsMargins(4, 4, 4, 2)
        title_bar.setSpacing(4)

        self._name_label = QLabel(reader.name)
        self._name_label.setStyleSheet(
            "color: #fff; background: #2ecc71; padding: 4px 10px; "
            "border-radius: 4px; font-size: 12px; font-weight: 700;"
        )
        self._name_label.setCursor(Qt.CursorShape.SizeAllCursor)
        title_bar.addWidget(self._name_label, stretch=1)

        self._size_label = QLabel()
        self._size_label.setStyleSheet("color: #aaa; font-size: 10px; padding: 2px 4px;")
        title_bar.addWidget(self._size_label)

        self._remove_btn = QPushButton("X")
        self._remove_btn.setFixedSize(22, 22)
        self._remove_btn.setStyleSheet(
            "QPushButton { background: #e74c3c; color: #fff; border: none; "
            "border-radius: 4px; font-weight: bold; font-size: 10px; }"
            "QPushButton:hover { background: #c0392b; }"
        )
        self._remove_btn.clicked.connect(lambda: self.remove_requested.emit(self.index))
        title_bar.addWidget(self._remove_btn)

        layout.addLayout(title_bar)

        # Feed area
        self._feed_label = QLabel()
        self._feed_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._feed_label.setStyleSheet("color: #555; font-size: 12px;")
        self._feed_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout.addWidget(self._feed_label, stretch=1)

        # Drag/resize state
        self._dragging = False
        self._resize_zone = ZONE_NONE
        self._drag_start = None
        self._drag_rect = QRect()

    def update_size_label(self) -> None:
        geo = self.geometry()
        self._size_label.setText(f"{geo.width()}x{geo.height()}")

    # -- Hit testing for resize zones --

    def _get_resize_zone(self, pos) -> int:
        """Determine which resize zone a mouse position is in."""
        w, h = self.width(), self.height()
        x, y = pos.x(), pos.y()

        on_left = x <= RESIZE_MARGIN
        on_right = x >= w - RESIZE_MARGIN
        on_top = y <= RESIZE_MARGIN
        on_bottom = y >= h - RESIZE_MARGIN

        if on_top and on_left:
            return ZONE_TOPLEFT
        if on_top and on_right:
            return ZONE_TOPRIGHT
        if on_bottom and on_left:
            return ZONE_BOTTOMLEFT
        if on_bottom and on_right:
            return ZONE_BOTTOMRIGHT
        if on_left:
            return ZONE_LEFT
        if on_right:
            return ZONE_RIGHT
        if on_top:
            return ZONE_TOP
        if on_bottom:
            return ZONE_BOTTOM

        return ZONE_NONE

    def _zone_cursor(self, zone: int):
        cursors = {
            ZONE_TOP: Qt.CursorShape.SizeVerCursor,
            ZONE_BOTTOM: Qt.CursorShape.SizeVerCursor,
            ZONE_LEFT: Qt.CursorShape.SizeHorCursor,
            ZONE_RIGHT: Qt.CursorShape.SizeHorCursor,
            ZONE_TOPLEFT: Qt.CursorShape.SizeFDiagCursor,
            ZONE_BOTTOMRIGHT: Qt.CursorShape.SizeFDiagCursor,
            ZONE_TOPRIGHT: Qt.CursorShape.SizeBDiagCursor,
            ZONE_BOTTOMLEFT: Qt.CursorShape.SizeBDiagCursor,
        }
        return cursors.get(zone, Qt.CursorShape.ArrowCursor)

    # -- Mouse events --

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging:
            # Track drag
            if self._resize_zone != ZONE_NONE:
                self._handle_resize_move(event)
            else:
                self._handle_drag_move(event)
            event.accept()
            return

        # Update cursor based on zone
        zone = self._get_resize_zone(event.position().toPoint())
        self.setCursor(self._zone_cursor(zone))
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start = event.globalPosition().toPoint()
            self._drag_rect = self.geometry()
            zone = self._get_resize_zone(event.position().toPoint())

            # Only drag from title bar zone, resize from edges
            if zone != ZONE_NONE:
                self._resize_zone = zone
                self._dragging = True
            elif event.position().y() <= 30:  # title bar area
                self._resize_zone = ZONE_NONE
                self._dragging = True
            else:
                # Click in feed area — also allow drag for convenience
                self._resize_zone = ZONE_NONE
                self._dragging = True

            event.accept()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self._resize_zone = ZONE_NONE
            self._drag_start = None
            self.update_size_label()
            self.geometry_changed.emit(self.x(), self.y(), self.width(), self.height())
            event.accept()
        super().mouseReleaseEvent(event)

    def _handle_drag_move(self, event: QMouseEvent) -> None:
        if self._drag_start is None:
            return
        delta = event.globalPosition().toPoint() - self._drag_start
        new_x = max(0, self._drag_rect.x() + delta.x())
        new_y = max(0, self._drag_rect.y() + delta.y())
        self.move(new_x, new_y)
        self.update_size_label()

    def _handle_resize_move(self, event: QMouseEvent) -> None:
        if self._drag_start is None:
            return
        delta = event.globalPosition().toPoint() - self._drag_start
        r = self._drag_rect
        x, y, w, h = r.x(), r.y(), r.width(), r.height()

        zone = self._resize_zone
        if zone in (ZONE_LEFT, ZONE_TOPLEFT, ZONE_BOTTOMLEFT):
            new_w = max(self.minimumWidth(), w - delta.x())
            x = r.x() + (w - new_w)
            w = new_w
        if zone in (ZONE_RIGHT, ZONE_TOPRIGHT, ZONE_BOTTOMRIGHT):
            w = max(self.minimumWidth(), w + delta.x())
        if zone in (ZONE_TOP, ZONE_TOPLEFT, ZONE_TOPRIGHT):
            new_h = max(self.minimumHeight(), h - delta.y())
            y = r.y() + (h - new_h)
            h = new_h
        if zone in (ZONE_BOTTOM, ZONE_BOTTOMLEFT, ZONE_BOTTOMRIGHT):
            h = max(self.minimumHeight(), h + delta.y())

        self.setGeometry(x, y, w, h)
        self.update_size_label()

    def stop(self) -> None:
        pass

    def __del__(self) -> None:
        self.stop()


# ---------------------------------------------------------------------------
# Edit window
# ---------------------------------------------------------------------------

class EditWindow(QMainWindow):
    """Free-form layout editor.

    Each camera is a freely draggable/resizable window on a dark canvas.
    """

    def __init__(self, config: dict, config_path: Path, readers: list[StreamReader]) -> None:
        super().__init__()
        self._config = config
        self._config_path = config_path
        self._readers = readers
        self._geometries: list[Optional[QRect]] = []

        # Load existing geometries from config
        for cam in config["cameras"]:
            g = cam.get("geometry")
            if g:
                self._geometries.append(QRect(g["x"], g["y"], g["width"], g["height"]))
            else:
                self._geometries.append(None)
        while len(self._geometries) < len(self._readers):
            self._geometries.append(None)

        self._cam_widgets: list[DraggableCamera] = []

        self.setWindowTitle(f"Edit Layout — {config.get('title', 'Camera Grid')}")
        self.setStyleSheet("background-color: #0d0d1a;")
        self.resize(1400, 900)

        self._setup_ui()

        # Set up the canvas with initial positions
        self._build_canvas()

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

        add_btn = self._make_btn("+ Add Camera", "#2ecc71", "#27ae60")
        add_btn.clicked.connect(self._add_camera)
        toolbar_layout.addWidget(add_btn)

        auto_btn = self._make_btn("Auto Arrange", "#f39c12", "#e67e22")
        auto_btn.clicked.connect(self._auto_arrange)
        toolbar_layout.addWidget(auto_btn)

        toolbar_layout.addStretch()

        save_btn = self._make_btn("Save Layout", "#3498db", "#2980b9")
        save_btn.clicked.connect(self._save_layout)
        toolbar_layout.addWidget(save_btn)

        view_btn = self._make_btn("View Mode", "#9b59b6", "#8e44ad")
        view_btn.clicked.connect(self.close)
        toolbar_layout.addWidget(view_btn)

        main_layout.addWidget(toolbar)

        # Canvas
        self._canvas = QWidget()
        self._canvas.setStyleSheet("background-color: #0d0d1a;")
        self._canvas.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._canvas.setAcceptDrops(True)
        main_layout.addWidget(self._canvas, stretch=1)

        # Status bar
        status = QWidget()
        status.setFixedHeight(32)
        status.setStyleSheet("background-color: #14142a; border-top: 1px solid #2a2a4a;")
        status_layout = QHBoxLayout(status)
        status_layout.setContentsMargins(12, 4, 12, 4)
        self._status_label = QLabel(
            "Drag by title bar to move. Drag any edge or corner to resize."
        )
        self._status_label.setStyleSheet("color: #888; font-size: 12px;")
        status_layout.addWidget(self._status_label)
        main_layout.addWidget(status)

    def _make_btn(self, text: str, bg: str, hover: str) -> QPushButton:
        btn = QPushButton(text)
        btn.setStyleSheet(
            f"QPushButton {{ background: {bg}; color: #fff; border: none; "
            f"border-radius: 4px; padding: 6px 16px; font-weight: bold; }}"
            f"QPushButton:hover {{ background: {hover}; }}"
        )
        return btn

    def _build_canvas(self) -> None:
        """Place all camera widgets on the canvas at their positions."""
        for cw in self._cam_widgets:
            try:
                cw.deleteLater()
            except Exception:
                pass
        self._cam_widgets.clear()

        canvas_w = max(self._canvas.width(), 1200)
        canvas_h = max(self._canvas.height(), 700)
        cx, cy = 30, 20  # starting offset

        for idx, reader in enumerate(self._readers):
            geo = self._geometries[idx] if idx < len(self._geometries) else None
            if geo is None:
                geo = QRect(cx, cy, 400, 300)
                cx += 420
                if cx > canvas_w - 400:
                    cx = 30
                    cy += 320
                self._geometries[idx] = geo

            cw = DraggableCamera(reader, idx, fps=self._config.get("fps", 15), parent=self._canvas)
            cw.setGeometry(geo)
            cw.geometry_changed.connect(self._on_geometry_changed)
            cw.remove_requested.connect(self._remove_camera)
            cw.show()
            cw.update_size_label()
            self._cam_widgets.append(cw)

    def _on_geometry_changed(self, x: int, y: int, w: int, h: int) -> None:
        """Track geometry when a camera is moved/resized."""
        # Find which widget emitted this
        sender = self.sender()
        if sender and isinstance(sender, DraggableCamera):
            idx = sender.index
            if idx < len(self._geometries):
                self._geometries[idx] = QRect(x, y, w, h)

    def _auto_arrange(self) -> None:
        """Auto-arrange all cameras in a grid on the canvas."""
        count = len(self._readers)
        if count == 0:
            return
        canvas_w = max(self._canvas.width(), 1200)
        canvas_h = max(self._canvas.height(), 700)
        margin = 20

        cols = max(1, int((canvas_w / canvas_h) * (count ** 0.5)))
        cols = min(cols, count)
        rows = (count + cols - 1) // cols

        cell_w = (canvas_w - margin * 2) // cols
        cell_h = (canvas_h - margin * 2) // rows

        for i in range(count):
            r = i // cols
            c = i % cols
            geo = QRect(margin + c * cell_w, margin + r * cell_h, cell_w, cell_h)
            self._geometries[i] = geo
            if i < len(self._cam_widgets):
                self._cam_widgets[i].setGeometry(geo)
                self._cam_widgets[i].update_size_label()

        self._status_label.setText(f"Auto-arranged {count} cameras in {rows}x{cols}")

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
            self._geometries.append(None)

            self._build_canvas()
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
            self._geometries.pop(index)
            self._build_canvas()
            self._status_label.setText("Camera removed")

    def _save_layout(self) -> None:
        """Save camera list and geometries back to config.json."""
        cameras_data = []
        for i, reader in enumerate(self._readers):
            geo = self._geometries[i] if i < len(self._geometries) else None
            cam_entry = {
                "name": reader.name,
                "url": reader.url,
                "protocol": reader.protocol,
            }
            if geo:
                cam_entry["geometry"] = {
                    "x": geo.x(),
                    "y": geo.y(),
                    "width": geo.width(),
                    "height": geo.height(),
                }
            cameras_data.append(cam_entry)

        self._config["cameras"] = cameras_data
        # Remove grid layout field, not relevant for freeform
        self._config.pop("layout", None)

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
