"""
Camera View — the unified canvas that holds all camera widgets.

This replaces the old edit_window.py and freeform_view.py split.
Every camera is always draggable and resizable. No separate edit/view mode.
Positions are stored as fractions of the parent size for responsive scaling.
Layout auto-saves to config whenever a camera is moved or resized.
"""

import json
import logging
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QRect, QTimer
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QComboBox,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .camera_widget import CameraWidget
from .stream_reader import StreamReader

logger = logging.getLogger("camgrid.view")

CONFIG_SAVE_DELAY_MS = 800  # debounce auto-save


# ---------------------------------------------------------------------------
# Camera dialog (add / edit)
# ---------------------------------------------------------------------------

class CameraDialog(QDialog):
    def __init__(self, name: str = "", url: str = "",
                 protocol: str = "rtsp", parent: Optional[QWidget] = None) -> None:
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

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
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
# Camera canvas
# ---------------------------------------------------------------------------

class CameraView(QWidget):
    """Canvas that positions CameraWidget children at pixel coordinates.

    Cameras are freely draggable and resizable. On window resize, their
    positions scale proportionally using stored fractional positions.
    Auto-saves to config after each drag/resize with a debounce timer.
    """

    def __init__(
        self,
        cameras: list[StreamReader],
        fractions: Optional[list[Optional[tuple[float, float, float, float]]]] = None,
        config_path: Optional[Path] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._readers = cameras
        self._config_path = config_path
        self._cam_widgets: list[CameraWidget] = []
        self._fractions: list[Optional[tuple[float, float, float, float]]] = []
        self._window_title = "Camera Grid"

        self.setStyleSheet("background-color: #0d0d1a;")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAcceptDrops(True)

        # Load fractions from config or default to None (auto-arrange)
        if fractions and len(fractions) == len(self._readers):
            self._fractions = list(fractions)
        else:
            self._fractions = [None] * len(self._readers)

        # Auto-arrange on first show
        self._needs_auto = any(f is None for f in self._fractions)

        # Save debounce timer
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.timeout.connect(self._save_config)

    # ------------------------------------------------------------------
    # Fractional geometry helpers
    # ------------------------------------------------------------------

    def _frac_to_geom(self, f: tuple[float, float, float, float]) -> QRect:
        """Convert a fraction to pixel geometry at current canvas size."""
        pw = max(self.width(), 1)
        ph = max(self.height(), 1)
        fx, fy, fw, fh = f
        return QRect(
            int(fx * pw),
            int(fy * ph),
            max(int(fw * pw), 160),
            max(int(fh * ph), 120),
        )

    @staticmethod
    def _geom_to_frac(r: QRect, pw: int, ph: int) -> tuple[float, float, float, float]:
        """Convert pixel geometry to fraction at given parent size."""
        return (
            r.x() / max(pw, 1),
            r.y() / max(ph, 1),
            r.width() / max(pw, 1),
            r.height() / max(ph, 1),
        )

    def _update_fractions_from_children(self) -> None:
        """Read current widget geometries and store as fractions."""
        pw = max(self.width(), 1)
        ph = max(self.height(), 1)
        for i, cw in enumerate(self._cam_widgets):
            if i < len(self._fractions):
                g = cw.geometry()
                self._fractions[i] = self._geom_to_frac(g, pw, ph)

    # ------------------------------------------------------------------
    # Build / rebuild
    # ------------------------------------------------------------------

    def _build(self) -> None:
        """Create or recreate all camera widgets at fraction-scaled positions."""
        for cw in self._cam_widgets:
            try:
                cw.stop()
                cw.deleteLater()
            except Exception:
                pass
        self._cam_widgets.clear()

        if self._needs_auto:
            self._auto_arrange()
            self._needs_auto = False

        for idx, reader in enumerate(self._readers):
            frac = self._fractions[idx] if idx < len(self._fractions) else None
            if frac is None:
                frac = (0.02, 0.02 + idx * 0.06, 0.35, 0.35)
                if idx >= len(self._fractions):
                    self._fractions.append(frac)
                else:
                    self._fractions[idx] = frac

            geo = self._frac_to_geom(frac)

            cw = CameraWidget(reader, idx, fps=15, parent=self)
            cw.setGeometry(geo)
            cw.show()
            cw.update_size_label()
            self._cam_widgets.append(cw)

    def _auto_arrange(self) -> None:
        """Position cameras without a saved geometry in a grid."""
        pw = max(self.width(), 800)
        ph = max(self.height(), 600)
        margin = 20

        # Count unset fractions
        unset_indices = [i for i in range(len(self._fractions))
                         if self._fractions[i] is None]
        count = len(unset_indices)
        if count == 0:
            return

        cols = max(1, int((pw / ph) * (count ** 0.5)))
        cols = min(cols, count)
        rows = (count + cols - 1) // cols
        cell_w = (pw - margin * 2) // cols
        cell_h = (ph - margin * 2) // rows

        for idx_in_list, orig_idx in enumerate(unset_indices):
            r = idx_in_list // cols
            c = idx_in_list % cols
            rect = QRect(margin + c * cell_w, margin + r * cell_h, cell_w, cell_h)
            self._fractions[orig_idx] = self._geom_to_frac(rect, pw, ph)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._needs_auto or not self._cam_widgets:
            self._build()

    # ------------------------------------------------------------------
    # Window resize — scale all cameras proportionally
    # ------------------------------------------------------------------

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if not event.oldSize().isValid():
            return
        # Recompute all positions from fractions at the new canvas size
        for i, cw in enumerate(self._cam_widgets):
            if i < len(self._fractions) and self._fractions[i] is not None:
                geo = self._frac_to_geom(self._fractions[i])
                cw.setGeometry(geo)
                cw.update_size_label()

    # ------------------------------------------------------------------
    # Camera management
    # ------------------------------------------------------------------

    def on_camera_moved(self) -> None:
        """Called by a CameraWidget after a drag/resize completes."""
        self._update_fractions_from_children()
        self._schedule_save()

    def add_camera(self, name: str, url: str, protocol: str = "rtsp") -> None:
        reader = StreamReader(name=name, url=url, protocol=protocol)
        reader.start(fps_limit=15)
        self._readers.append(reader)

        # Auto-position new camera in a free spot
        used_positions = set()
        for f in self._fractions:
            if f is not None:
                used_positions.add((round(f[0], 2), round(f[1], 2)))
        offset = 0
        frac = (0.02 + offset * 0.03, 0.02 + offset * 0.03, 0.35, 0.35)
        while (round(frac[0], 2), round(frac[1], 2)) in used_positions:
            offset += 1
            frac = (0.02 + offset * 0.03, 0.02 + offset * 0.03, 0.35, 0.35)

        self._fractions.append(frac)
        self._build()

    def remove_camera(self, index: int) -> None:
        """Remove a camera by its index. Callback from CameraWidget."""
        if len(self._readers) <= 1:
            return  # parent should have checked this

        if index < 0 or index >= len(self._readers):
            return

        self._readers[index].stop()
        self._readers.pop(index)
        if index < len(self._fractions):
            self._fractions.pop(index)
        self._build()
        self._schedule_save()

    def stop_all(self) -> None:
        for cw in self._cam_widgets:
            cw.stop()
        for r in self._readers:
            r.stop()

    # ------------------------------------------------------------------
    # Config saving (debounced auto-save + explicit on close)
    # ------------------------------------------------------------------

    def set_config_path(self, path: Path) -> None:
        self._config_path = path

    def set_window_title(self, title: str) -> None:
        self._window_title = title

    def _schedule_save(self) -> None:
        self._save_timer.start(CONFIG_SAVE_DELAY_MS)

    def _save_config(self) -> None:
        if not self._config_path:
            return

        pw = max(self.width(), 1)
        ph = max(self.height(), 1)

        cameras_data = []
        for i, reader in enumerate(self._readers):
            frac = self._fractions[i] if i < len(self._fractions) else (0.02, 0.02, 0.35, 0.35)
            if frac is None:
                frac = (0.02, 0.02, 0.35, 0.35)
            fx, fy, fw, fh = frac
            cameras_data.append({
                "name": reader.name,
                "url": reader.url,
                "protocol": reader.protocol,
                "frac": {
                    "x": round(fx, 6),
                    "y": round(fy, 6),
                    "width": round(fw, 6),
                    "height": round(fh, 6),
                },
                "parent_size": {"width": pw, "height": ph},
            })

        config = {
            "title": self._window_title,
            "fullscreen": False,
            "fps": 15,
            "cameras": cameras_data,
        }

        try:
            tmp_path = self._config_path.with_suffix(".json.tmp")
            with open(tmp_path, "w") as f:
                json.dump(config, f, indent=2)
            tmp_path.replace(self._config_path)
            logger.info("Layout auto-saved to %s", self._config_path)
        except Exception as e:
            logger.warning("Failed to save config: %s", e)

    def save_now(self) -> None:
        """Force an immediate save (called on app close)."""
        if self._save_timer.isActive():
            self._save_timer.stop()
        self._update_fractions_from_children()
        self._save_config()

    def __del__(self) -> None:
        self.stop_all()