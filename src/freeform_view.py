"""
Freeform View — cameras positioned at absolute pixel coordinates.

Each camera is a child widget placed with setGeometry(x, y, w, h).
No grid, no snapping. In view mode positions are locked.
Supports assigning default positions for cameras without saved geometry.
"""

import logging
from typing import Optional

from PySide6.QtCore import Qt, QRect
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget

from .camera_widget import CameraWidget
from .stream_reader import StreamReader

logger = logging.getLogger("camgrid.freeform")


def auto_arrange(camera_count: int, canvas_w: int, canvas_h: int) -> list[QRect]:
    """Arrange N cameras in a rough grid filling the canvas.

    Used when cameras have no saved geometry yet.
    """
    if camera_count == 0:
        return []

    cols = max(1, int((canvas_w / canvas_h) * (camera_count ** 0.5)))
    cols = min(cols, camera_count)
    rows = (camera_count + cols - 1) // cols

    cell_w = canvas_w // cols
    cell_h = canvas_h // rows

    rects = []
    for i in range(camera_count):
        r = i // cols
        c = i % cols
        rects.append(QRect(c * cell_w, r * cell_h, cell_w, cell_h))
    return rects


class FreeformView(QWidget):
    """A canvas that positions camera widgets at absolute pixel coordinates.

    Config:
        geometries: list of QRect (x, y, w, h) per camera, or None for auto-arrange.
    """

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

        # Normalise geometry list
        self._geometries: list[Optional[QRect]] = []
        if geometries:
            for g in geometries:
                self._geometries.append(g)
        while len(self._geometries) < len(self._cameras):
            self._geometries.append(None)

        self._widgets: list[CameraWidget] = []
        self._build()

    def _build(self) -> None:
        """Create or recreate camera widgets."""
        for w in self._widgets:
            try:
                w.stop()
                w.deleteLater()
            except Exception:
                pass
        self._widgets.clear()

        missing_geos = sum(1 for g in self._geometries if g is None)
        if missing_geos > 0:
            canvas_w = max(self.width(), 800)
            canvas_h = max(self.height(), 600)
            auto_rects = auto_arrange(missing_geos, canvas_w, canvas_h)
            ai = 0
            for i in range(len(self._geometries)):
                if self._geometries[i] is None and ai < len(auto_rects):
                    self._geometries[i] = auto_rects[ai]
                    ai += 1

        for idx, reader in enumerate(self._cameras):
            geo = self._geometries[idx] if idx < len(self._geometries) else None
            if geo is None:
                geo = QRect(0, 0, 400, 300)

            widget = CameraWidget(reader, fps=self._fps, edit_mode=self._edit_mode)
            widget.setParent(self)
            widget.setGeometry(geo)
            widget.show()
            self._widgets.append(widget)

    def resizeEvent(self, event: QResizeEvent) -> None:
        """On first resize (or window resize in auto mode), position unplaced cameras."""
        super().resizeEvent(event)
        # If we have unpositioned widgets, rebuild with new size
        if any(g is None for g in self._geometries):
            self._build()

    def get_geometries(self) -> list[QRect]:
        """Return current widget geometries."""
        geos = []
        for w in self._widgets:
            geos.append(w.geometry())
        # Pad for any cameras beyond what's shown
        while len(geos) < len(self._cameras):
            geos.append(QRect(0, 0, 400, 300))
        return geos

    def stop_all(self) -> None:
        for w in self._widgets:
            w.stop()
        for r in self._cameras:
            r.stop()

    def __del__(self) -> None:
        self.stop_all()
