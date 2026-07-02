"""
Single camera display widget with drag, resize, and edge snapping.

Each camera is a freely draggable, resizable widget on a canvas.
When dragged near the edge of another camera or the container, it
snaps face-to-face (like Windows / Visual Studio window management).

Positions are stored as fractions of the parent size so the layout
scales proportionally on window resize.
"""

import logging
from typing import Optional

import cv2
import numpy as np
from PySide6.QtCore import Qt, QRect, QRectF, QTimer
from PySide6.QtGui import QImage, QMouseEvent, QPainter, QPaintEvent
from PySide6.QtWidgets import QLabel, QSizePolicy, QVBoxLayout, QWidget

from .stream_reader import StreamReader

logger = logging.getLogger("camgrid.camera")

SNAP_THRESHOLD = 18  # px — distance at which edges snap together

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

RESIZE_MARGIN = 10  # px from edge to activate resize zone


# ---------------------------------------------------------------------------
# Video canvas — custom widget that paints the QImage directly with QPainter.
# Much faster than QLabel + QPixmap.fromImage + scaled().
# ---------------------------------------------------------------------------

class VideoCanvas(QWidget):
    """A lightweight widget that paints a QImage directly with QPainter.

    Avoids the expensive QPixmap.fromImage() conversion that QLabel requires.
    Uses drawImage() with a target rect — scaling happens on-the-fly.
    """

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._image: Optional[QImage] = None
        self._placeholder: Optional[str] = None
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)

    def set_image(self, qimg: QImage) -> None:
        self._image = qimg
        self._placeholder = None
        self.update()  # triggers paintEvent

    def set_placeholder(self, text: str) -> None:
        self._image = None
        self._placeholder = text
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)

        # Fill background
        painter.fillRect(self.rect(), Qt.GlobalColor.black)

        if self._image is not None and not self._image.isNull():
            # Draw the image stretched to fill the widget
            painter.drawImage(QRectF(self.rect()), self._image)
        elif self._placeholder:
            painter.setPen(Qt.GlobalColor.gray)
            font = painter.font()
            font.setPointSize(14)
            painter.setFont(font)
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._placeholder)

        painter.end()


# ---------------------------------------------------------------------------
# Main camera widget
# ---------------------------------------------------------------------------

class CameraWidget(QWidget):
    """A camera widget that shows video, can be dragged (by the label bar),
    resized from any edge/corner, and snaps to other cameras / parent edges."""

    def __init__(self, reader: StreamReader, index: int, fps: int = 15,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.reader = reader
        self.index = index
        self._fps = fps
        self._update_interval_ms = max(16, int(1000 / fps))
        self._connected = False  # track connection state to avoid style recalc spam

        # Visual styling
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(
            "background-color: #1a1a2e; border: 1px solid #2ecc71; border-radius: 6px;"
        )
        self.setMinimumSize(160, 120)
        self.setMouseTracking(True)

        # --- Layout ---
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(0)

        # Title bar (drag handle)
        title_bar = QVBoxLayout()
        title_bar.setContentsMargins(4, 4, 4, 2)
        title_bar.setSpacing(4)

        self._name_label = QLabel(reader.name)
        self._name_label.setStyleSheet(
            "color: #fff; background: #2ecc71; padding: 4px 10px; "
            "border-radius: 4px; font-size: 12px; font-weight: 700;"
        )
        self._name_label.setCursor(Qt.CursorShape.SizeAllCursor)
        title_bar.addWidget(self._name_label)

        layout.addLayout(title_bar)

        # Video canvas (custom painted, no QPixmap)
        self._video_canvas = VideoCanvas(parent=self)
        self._video_canvas.set_placeholder("No Signal")
        layout.addWidget(self._video_canvas, stretch=1)

        # --- Frame update timer ---
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._update_frame)
        self._timer.start(self._update_interval_ms)

        # --- Drag / resize state ---
        self._dragging = False
        self._resize_zone = ZONE_NONE
        self._drag_start: Optional[QMouseEvent] = None
        self._drag_rect = QRect()

    # ======================================================================
    # Public helpers
    # ======================================================================

    def stop(self) -> None:
        self._timer.stop()

    def update_size_label(self) -> None:
        pass  # removed — no longer needed

    # ======================================================================
    # Frame display — QPainter-based for performance
    # ======================================================================

    def _update_frame(self) -> None:
        frame = self.reader.get_frame()
        if frame is not None and self.reader.connected:
            if not self._connected:
                self._connected = True
                self.setStyleSheet(
                    "background-color: #1a1a2e; border: 1px solid #2ecc71; border-radius: 6px;"
                )
            self._display_frame(frame)
        else:
            if self._connected:
                self._connected = False
                self.setStyleSheet(
                    "background-color: #1a1a2e; border: 1px solid #e74c3c; border-radius: 6px;"
                )
            self._video_canvas.set_placeholder(
                "Reconnecting..." if self.reader.connected else "No Signal"
            )

    def _display_frame(self, frame: np.ndarray) -> None:
        """Convert OpenCV BGR frame to QImage and paint directly."""
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape

        # Create QImage from the frame data (no copy if possible)
        # QImage can take a pointer to existing data — but we need the data to
        # stay alive until the QImage is painted. Since we use it immediately
        # in paintEvent (triggered by update()), we make a copy for safety.
        qimg = QImage(rgb.data.tobytes(), w, h, ch * w, QImage.Format.Format_RGB888)

        self._video_canvas.set_image(qimg)

    # ======================================================================
    # Hit testing for resize zones
    # ======================================================================

    def _get_resize_zone(self, pos) -> int:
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

    # ======================================================================
    # Overlap helpers for snap filtering
    # ======================================================================

    @staticmethod
    def _ranges_overlap(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
        """Return True if [a_start, a_end] and [b_start, b_end] overlap by at least 10 px."""
        overlap = min(a_end, b_end) - max(a_start, b_start)
        return overlap > 10

    # ======================================================================
    # Container helper
    # ======================================================================

    def _get_other_geometries(self) -> list[tuple[int, ...]]:
        """Return list of (x, y, w, h) for all sibling CameraWidgets except self."""
        others = []
        parent = self.parent()
        if not parent:
            return others
        for child in parent.findChildren(CameraWidget):
            if child is not self:
                g = child.geometry()
                others.append((g.x(), g.y(), g.width(), g.height()))
        return others

    def _get_canvas_size(self) -> tuple[int, int]:
        parent = self.parent()
        if not parent:
            return (800, 600)
        return (parent.width(), parent.height())

    # ======================================================================
    # Snapping
    # ======================================================================

    def _snap_position(self, new_x: int, new_y: int, new_w: int, new_h: int) -> tuple[int, int]:
        """Apply edge snapping to the target position.

        Checks every edge of this widget against every edge of every other
        camera and the container. Returns the (x, y) with snaps applied.
        Only snaps in an axis if there is sufficient overlap in the other axis.
        """
        others = self._get_other_geometries()
        canvas_w, canvas_h = self._get_canvas_size()

        left, right = new_x, new_x + new_w
        top, bottom = new_y, new_y + new_h

        # ---- Horizontal snap candidates ----
        best_x = new_x
        best_x_dist = SNAP_THRESHOLD  # only improve if closer than this

        def _check_x(candidate_x: int) -> None:
            nonlocal best_x, best_x_dist
            d = abs(candidate_x - new_x)
            if d < best_x_dist:
                best_x = candidate_x
                best_x_dist = d

        # Container horizontal
        _check_x(0)               # left -> container left
        _check_x(canvas_w - new_w)  # right -> container right

        # Other cameras horizontal
        for ox, oy, ow, oh in others:
            o_left, o_right = ox, ox + ow
            o_top, o_bottom = oy, oy + oh

            vert_overlap = self._ranges_overlap(top, bottom, o_top, o_bottom)
            if not vert_overlap:
                continue

            # Face-to-face: my right -> their left
            _check_x(ox - new_w)
            # Face-to-face: my left -> their right
            _check_x(ox + ow)
            # Align left: my left -> their left
            _check_x(ox)
            # Align right: my right -> their right
            _check_x(ox + ow - new_w)

        # ---- Vertical snap candidates ----
        best_y = new_y
        best_y_dist = SNAP_THRESHOLD

        def _check_y(candidate_y: int) -> None:
            nonlocal best_y, best_y_dist
            d = abs(candidate_y - new_y)
            if d < best_y_dist:
                best_y = candidate_y
                best_y_dist = d

        # Container vertical
        _check_y(0)                # top -> container top
        _check_y(canvas_h - new_h) # bottom -> container bottom

        # Other cameras vertical
        for ox, oy, ow, oh in others:
            o_left, o_right = ox, ox + ow
            o_top, o_bottom = oy, oy + oh

            horiz_overlap = self._ranges_overlap(left, right, o_left, o_right)
            if not horiz_overlap:
                continue

            # Face-to-face: my bottom -> their top
            _check_y(oy - new_h)
            # Face-to-face: my top -> their bottom
            _check_y(oy + oh)
            # Align top: my top -> their top
            _check_y(oy)
            # Align bottom: my bottom -> their bottom
            _check_y(oy + oh - new_h)

        return best_x, best_y

    def _snap_resize_edge(self, x: int, y: int, w: int, h: int,
                          zone: int) -> tuple[int, int, int, int]:
        """Snap the active resize edge to nearby camera / container edges.

        The opposite edge stays fixed. Returns (x, y, w, h) with snapping.
        """
        others = self._get_other_geometries()
        canvas_w, canvas_h = self._get_canvas_size()

        left, right = x, x + w
        top, bottom = y, y + h

        # Determine which edges are active
        active_left = zone in (ZONE_LEFT, ZONE_TOPLEFT, ZONE_BOTTOMLEFT)
        active_right = zone in (ZONE_RIGHT, ZONE_TOPRIGHT, ZONE_BOTTOMRIGHT)
        active_top = zone in (ZONE_TOP, ZONE_TOPLEFT, ZONE_TOPRIGHT)
        active_bottom = zone in (ZONE_BOTTOM, ZONE_BOTTOMLEFT, ZONE_BOTTOMRIGHT)

        # ---- Snap active horizontal edge ----
        if active_left:
            best_x = left
            best_x_dist = SNAP_THRESHOLD

            def _check_xl(candidate: int) -> None:
                nonlocal best_x, best_x_dist
                d = abs(candidate - left)
                if d < best_x_dist:
                    best_x = candidate
                    best_x_dist = d

            _check_xl(0)  # my left -> container left
            for ox, oy, ow, oh in others:
                o_top, o_bottom = oy, oy + oh
                if not self._ranges_overlap(top, bottom, o_top, o_bottom):
                    continue
                # My left -> their right (face-to-face)
                _check_xl(ox + ow)
                # My left -> their left (align)
                _check_xl(ox)
            new_w = w - (best_x - left)
            if new_w >= self.minimumWidth():
                x, w = best_x, new_w

        elif active_right:
            best_right = right
            best_x_dist = SNAP_THRESHOLD

            def _check_xr(candidate: int) -> None:
                nonlocal best_right, best_x_dist
                d = abs(candidate - right)
                if d < best_x_dist:
                    best_right = candidate
                    best_x_dist = d

            _check_xr(canvas_w)  # my right -> container right
            for ox, oy, ow, oh in others:
                o_top, o_bottom = oy, oy + oh
                if not self._ranges_overlap(top, bottom, o_top, o_bottom):
                    continue
                # My right -> their left (face-to-face)
                _check_xr(ox)
                # My right -> their right (align)
                _check_xr(ox + ow)
            new_w = best_right - x
            if new_w >= self.minimumWidth():
                w = new_w

        # ---- Snap active vertical edge ----
        if active_top:
            best_y = top
            best_y_dist = SNAP_THRESHOLD

            def _check_yt(candidate: int) -> None:
                nonlocal best_y, best_y_dist
                d = abs(candidate - top)
                if d < best_y_dist:
                    best_y = candidate
                    best_y_dist = d

            _check_yt(0)  # my top -> container top
            for ox, oy, ow, oh in others:
                o_left, o_right = ox, ox + ow
                if not self._ranges_overlap(left, right, o_left, o_right):
                    continue
                # My top -> their bottom (face-to-face)
                _check_yt(oy + oh)
                # My top -> their top (align)
                _check_yt(oy)
            new_h = h - (best_y - top)
            if new_h >= self.minimumHeight():
                y, h = best_y, new_h

        elif active_bottom:
            best_bottom = bottom
            best_y_dist = SNAP_THRESHOLD

            def _check_yb(candidate: int) -> None:
                nonlocal best_bottom, best_y_dist
                d = abs(candidate - bottom)
                if d < best_y_dist:
                    best_bottom = candidate
                    best_y_dist = d

            _check_yb(canvas_h)  # my bottom -> container bottom
            for ox, oy, ow, oh in others:
                o_left, o_right = ox, ox + ow
                if not self._ranges_overlap(left, right, o_left, o_right):
                    continue
                # My bottom -> their top (face-to-face)
                _check_yb(oy)
                # My bottom -> their bottom (align)
                _check_yb(oy + oh)
            new_h = best_bottom - y
            if new_h >= self.minimumHeight():
                h = new_h

        return x, y, w, h

    # ======================================================================
    # Mouse events — drag and resize
    # ======================================================================

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging:
            if self._resize_zone != ZONE_NONE:
                self._handle_resize_move(event)
            else:
                self._handle_drag_move(event)
            event.accept()
            return

        # Hover — show resize cursor
        zone = self._get_resize_zone(event.position().toPoint())
        self.setCursor(self._zone_cursor(zone))
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start = event.globalPosition().toPoint()
            self._drag_rect = self.geometry()
            zone = self._get_resize_zone(event.position().toPoint())

            if zone != ZONE_NONE:
                self._resize_zone = zone
                self._dragging = True
            elif event.position().y() <= 32:  # title bar
                self._resize_zone = ZONE_NONE
                self._dragging = True
            else:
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
            self._notify_parent()
            event.accept()
        super().mouseReleaseEvent(event)

    def _constrain_to_parent(self, new_x: int, new_y: int,
                             new_w: int, new_h: int) -> tuple[int, int]:
        """Clamp position so the widget stays fully inside the parent."""
        parent = self.parent()
        if not parent:
            return new_x, new_y
        pw, ph = parent.width(), parent.height()

        new_x = max(0, min(new_x, pw - new_w))
        new_y = max(0, min(new_y, ph - new_h))
        return new_x, new_y

    def _handle_drag_move(self, event: QMouseEvent) -> None:
        if self._drag_start is None:
            return
        delta = event.globalPosition().toPoint() - self._drag_start

        new_x = self._drag_rect.x() + delta.x()
        new_y = self._drag_rect.y() + delta.y()
        new_w = self._drag_rect.width()
        new_h = self._drag_rect.height()

        # Snap
        new_x, new_y = self._snap_position(new_x, new_y, new_w, new_h)

        # Constrain to parent
        new_x, new_y = self._constrain_to_parent(new_x, new_y, new_w, new_h)

        self.move(new_x, new_y)
        self.update_size_label()

    def _handle_resize_move(self, event: QMouseEvent) -> None:
        if self._drag_start is None:
            return
        delta = event.globalPosition().toPoint() - self._drag_start
        r = self._drag_rect
        x, y, w, h = r.x(), r.y(), r.width(), r.height()
        zone = self._resize_zone

        # Compute new bounds from resize direction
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

        # Apply resize edge snapping
        x, y, w, h = self._snap_resize_edge(x, y, w, h, zone)

        # Constrain to parent
        x, y = self._constrain_to_parent(x, y, w, h)

        self.setGeometry(x, y, w, h)
        self.update_size_label()

    # ======================================================================
    # Parent notification
    # ======================================================================

    def _notify_parent(self) -> None:
        """Tell the parent view to save updated positions."""
        parent = self.parent()
        if parent and hasattr(parent, "on_camera_moved"):
            parent.on_camera_moved()

    def __del__(self) -> None:
        try:
            self.stop()
        except RuntimeError:
            pass  # QTimer already deleted during Qt shutdown