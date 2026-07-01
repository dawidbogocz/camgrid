"""
Freeform View — cameras positioned at absolute pixel coordinates that scale
proportionally when the window is resized.

Each camera stores pixel geometry (x, y, w, h) from config. On window resize,
all positions scale by the resize ratio so the layout stays proportional.
"""

import logging
from typing import Optional

from PySide6.QtCore import Qt, QRect, QSize
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import QLabel, QScrollArea, QSizePolicy, QWidget

from .camera_widget import CameraWidget
from .stream_reader import StreamReader

logger = logging.getLogger("camgrid.freeform")


class FreeformView(QWidget):
    """A canvas that positions camera widgets at absolute pixel coordinates.

    Config:
        geometries: list of QRect (x, y, w, h) per camera, or None for auto-arrange.
    """

    MIN_CAMERA_W = 320
    MIN_CAMERA_H = 240
    CANVAS_MARGIN = 20

    def __init__(
        self,
        cameras: list[StreamReader],
        fps: int = 15,
        geometries: Optional[list[Optional[QRect]]] = None,
        edit_mode: bool = False,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._cameras = cameras
        self._fps = fps
        self._edit_mode = edit_mode

        self.setStyleSheet("background-color: #0d0d1a;")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAcceptDrops(True)

        # Normalise geometry list: store base geometries that are always the
        # 'reference' positions. On resize we scale from these.
        self._base_geometries: list[Optional[QRect]] = []
        if geometries:
            for g in geometries:
                self._base_geometries.append(g)
        while len(self._base_geometries) < len(self._cameras):
            self._base_geometries.append(None)

        # Track the canvas size at which base positions were set
        self._reference_size = QSize(1200, 800)

        self._widgets: list[CameraWidget] = []

    def _build(self) -> None:
        """Create or recreate camera widgets at their scaled positions."""
        for w in self._widgets:
            try:
                w.stop()
                w.deleteLater()
            except Exception:
                pass
        self._widgets.clear()

        canvas_w = max(self.width(), 800)
        canvas_h = max(self.height(), 600)

        # Fill in auto-arrange for any missing geometries
        missing = sum(1 for g in self._base_geometries if g is None)
        if missing:
            self._auto_fill_missing(canvas_w, canvas_h)

        # Scale each base geometry to current canvas size
        scale_x = canvas_w / max(self._reference_size.width(), 1)
        scale_y = canvas_h / max(self._reference_size.height(), 1)

        for idx, reader in enumerate(self._cameras):
            base = self._base_geometries[idx] if idx < len(self._base_geometries) else None
            if base is None:
                base = QRect(self.CANVAS_MARGIN, self.CANVAS_MARGIN, 400, 300)
                self._base_geometries[idx] = base

            scaled = QRect(
                int(base.x() * scale_x),
                int(base.y() * scale_y),
                max(int(base.width() * scale_x), self.MIN_CAMERA_W),
                max(int(base.height() * scale_y), self.MIN_CAMERA_H),
            )

            widget = CameraWidget(reader, fps=self._fps, edit_mode=self._edit_mode)
            widget.setParent(self)
            widget.setGeometry(scaled)
            widget.show()
            self._widgets.append(widget)

    def _auto_fill_missing(self, canvas_w: int, canvas_h: int) -> None:
        """Position cameras without a saved geometry in a grid layout."""
        count = sum(1 for g in self._base_geometries if g is None)
        if count == 0:
            return

        cols = max(1, int((canvas_w / canvas_h) * (count ** 0.5)))
        cols = min(cols, count)
        rows = (count + cols - 1) // cols

        cell_w = (canvas_w - self.CANVAS_MARGIN * 2) // cols
        cell_h = (canvas_h - self.CANVAS_MARGIN * 2) // rows

        ai = 0
        for i in range(len(self._base_geometries)):
            if self._base_geometries[i] is None:
                r = ai // cols
                c = ai % cols
                self._base_geometries[i] = QRect(
                    self.CANVAS_MARGIN + c * cell_w,
                    self.CANVAS_MARGIN + r * cell_h,
                    cell_w, cell_h,
                )
                ai += 1

    def resizeEvent(self, event: QResizeEvent) -> None:
        """Scale all camera positions proportionally on window resize."""
        super().resizeEvent(event)
        if event.oldSize().isValid():
            self._rebuild_scaled()
        else:
            # First show — build with current size as reference
            self._reference_size = event.size()
            self._build()

    def _rebuild_scaled(self) -> None:
        """Rebuild all widgets scaled to current canvas size."""
        current_w = max(self.width(), 800)
        current_h = max(self.height(), 600)

        # Update reference to current size so next resize scales from here
        scale_x = current_w / max(self._reference_size.width(), 1)
        scale_y = current_h / max(self._reference_size.height(), 1)

        # We need to update base_geometries to reflect current positions before
        # scaling to the new size. But the base geometries ARE the reference positions.
        # Actually, let's just rebuild with current size as new reference.
        for idx, widget in enumerate(self._widgets):
            geo = widget.geometry()
            if idx < len(self._base_geometries):
                # Convert current pixel position back to base reference coordinates
                inv_scale_x = 1.0 / scale_x if scale_x != 0 else 1.0
                inv_scale_y = 1.0 / scale_y if scale_y != 0 else 1.0
                self._base_geometries[idx] = QRect(
                    int(geo.x() * inv_scale_x),
                    int(geo.y() * inv_scale_y),
                    int(geo.width() * inv_scale_x),
                    int(geo.height() * inv_scale_y),
                )

        self._reference_size = QSize(current_w, current_h)
        self._build()

    def get_geometries(self) -> list[QRect]:
        """Return current widget geometries in reference coordinates."""
        geos = []
        for w in self._widgets:
            geos.append(w.geometry())
        while len(geos) < len(self._cameras):
            geos.append(QRect(self.CANVAS_MARGIN, self.CANVAS_MARGIN, 400, 300))
        return geos

    def get_base_geometries(self) -> list[QRect]:
        """Return base (reference-scale) geometries suitable for saving.

        These are the positions normalized to the reference size so they
        scale properly when the window is resized.
        """
        return [g or QRect(self.CANVAS_MARGIN, self.CANVAS_MARGIN, 400, 300)
                for g in self._base_geometries]

    def stop_all(self) -> None:
        for w in self._widgets:
            w.stop()
        for r in self._cameras:
            r.stop()

    def __del__(self) -> None:
        self.stop_all()