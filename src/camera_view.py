"""
Camera View — the unified canvas that holds all camera widgets.

Each camera uses VLC for native video rendering directly into the widget.
No frame decoding in Python — VLC handles everything in C/C++.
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
    QLabel,
    QLineEdit,
    QComboBox,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

try:
    from .camera_widget import CameraWidget
except ImportError:
    from camera_widget import CameraWidget

logger = logging.getLogger("camgrid.view")

CONFIG_SAVE_DELAY_MS = 800  # debounce auto-save


# ---------------------------------------------------------------------------
# Camera dialog (add)
# ---------------------------------------------------------------------------

class CameraDialog(QDialog):
    def __init__(self, name: str = "", url: str = "",
                 protocol: str = "rtsp", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Kamera")
        self.setMinimumWidth(450)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self._name_input = QLineEdit(name)
        self._name_input.setPlaceholderText("np. Drzwi wejściowe")
        form.addRow("Nazwa:", self._name_input)

        self._url_input = QLineEdit(url)
        self._url_input.setPlaceholderText("np. rtsp://192.168.1.100:554/stream1")
        form.addRow("URL:", self._url_input)

        self._protocol_input = QComboBox()
        self._protocol_input.addItems(["rtsp", "http", "https"])
        self._protocol_input.setCurrentText(protocol)
        form.addRow("Protokół:", self._protocol_input)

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
    """Canvas that positions VLC-based CameraWidget children at pixel coordinates.

    Cameras are freely draggable and resizable. On window resize, their
    positions scale proportionally using stored fractional positions.
    Auto-saves to config after each drag/resize with a debounce timer.
    """

    def __init__(
        self,
        cameras: list[dict],  # list of {"name", "url", "protocol"}
        fractions: Optional[list[Optional[tuple[float, float, float, float]]]] = None,
        config_path: Optional[Path] = None,
        db_mode: bool = False,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._cameras_config = list(cameras)  # keep config entries for saving
        self._config_path = config_path
        self._db_mode = db_mode
        self._cam_widgets: list[CameraWidget] = []
        self._fractions: list[Optional[tuple[float, float, float, float]]] = []
        self._window_title = "Siatka Kamer"

        self.setStyleSheet("background-color: #0d0d1a;")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAcceptDrops(True)

        # Load fractions from config or default to None (auto-arrange)
        if fractions and len(fractions) == len(self._cameras_config):
            self._fractions = list(fractions)
        else:
            self._fractions = [None] * len(self._cameras_config)

        self._needs_auto = any(f is None for f in self._fractions)

        # Save debounce timer
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.timeout.connect(self._save_config)

    # ------------------------------------------------------------------
    # Fractional geometry helpers
    # ------------------------------------------------------------------

    def _frac_to_geom(self, f: tuple[float, float, float, float]) -> QRect:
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
        return (
            r.x() / max(pw, 1),
            r.y() / max(ph, 1),
            r.width() / max(pw, 1),
            r.height() / max(ph, 1),
        )

    def _update_fractions_from_children(self) -> None:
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
        """Create or recreate all VLC camera widgets at fraction-scaled positions."""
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

        for idx, cam in enumerate(self._cameras_config):
            # Skip position-only records (saved from DB mode without URL)
            url = cam.get("url", "")
            if not url:
                logger.warning("Skipping camera '%s' — no URL (position-only record from DB mode)",
                               cam.get("name", "?"))
                continue

            frac = self._fractions[idx] if idx < len(self._fractions) else None
            if frac is None:
                frac = (0.02, 0.02 + idx * 0.06, 0.35, 0.35)
                if idx >= len(self._fractions):
                    self._fractions.append(frac)
                else:
                    self._fractions[idx] = frac

            geo = self._frac_to_geom(frac)

            cw = CameraWidget(
                name=cam["name"],
                url=cam["url"],
                index=idx,
                parent=self,
            )
            cw.setGeometry(geo)
            cw.show()
            self._cam_widgets.append(cw)

    def _auto_arrange(self) -> None:
        """Position cameras without a saved geometry in a grid,
        avoiding overlap with cameras that already have positions."""
        pw = max(self.width(), 800)
        ph = max(self.height(), 600)
        margin = 20

        # Collect cells already occupied by cameras with saved positions
        occupied_cells: set[tuple[int, int]] = set()
        for idx, frac in enumerate(self._fractions):
            if frac is not None:
                fx, fy, fw, fh = frac
                # Mark the center-ish cell as occupied
                cell_col = int(fx * pw / 200)
                cell_row = int(fy * ph / 200)
                occupied_cells.add((cell_row, cell_col))

        unset_indices = [i for i in range(len(self._fractions))
                         if self._fractions[i] is None]
        count = len(unset_indices)
        if count == 0:
            return

        cols = max(2, int((pw / ph) * (count ** 0.5)))
        cols = min(cols, count)
        rows = (count + cols - 1) // cols
        cell_w = (pw - margin * 2) // cols
        cell_h = (ph - margin * 2) // rows

        placed = 0
        for idx_in_list, orig_idx in enumerate(unset_indices):
            # Find first free cell that doesn't overlap existing cameras
            found = False
            for attempt in range(100):  # safety limit
                r = placed // cols
                c = placed % cols
                # Check if this cell overlaps any occupied cell
                cell_key = (r, c)
                if cell_key in occupied_cells:
                    placed += 1
                    continue
                rect = QRect(margin + c * cell_w, margin + r * cell_h, cell_w, cell_h)
                # Check pixel-level overlap with existing cameras
                overlaps = False
                for other_idx, other_frac in enumerate(self._fractions):
                    if other_frac is not None and other_idx != orig_idx:
                        ox, oy, ow, oh = other_frac
                        o_rect = QRect(int(ox * pw), int(oy * ph),
                                       int(ow * pw), int(oh * ph))
                        if rect.intersects(o_rect):
                            overlaps = True
                            placed += 1
                            break
                if not overlaps:
                    found = True
                    break

            if not found:
                # Stack with cascade offset — place below/right of last stack
                cascade_count = sum(1 for f in self._fractions if f is not None and
                                    f[0] < 0.05 and f[1] < 0.05)  # count stacked cameras
                offset_x = 30 * (cascade_count % 8)
                offset_y = 30 * (cascade_count % 8)
                rect = QRect(
                    max(0, margin + offset_x),
                    max(0, margin + offset_y),
                    min(cell_w, pw // 2),
                    min(cell_h, ph // 2),
                )

            self._fractions[orig_idx] = self._geom_to_frac(rect, pw, ph)
            placed += 1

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
        for i, cw in enumerate(self._cam_widgets):
            if i < len(self._fractions) and self._fractions[i] is not None:
                geo = self._frac_to_geom(self._fractions[i])
                cw.setGeometry(geo)

    # ------------------------------------------------------------------
    # Camera management
    # ------------------------------------------------------------------

    def on_camera_moved(self) -> None:
        """Called by a CameraWidget after a drag/resize completes."""
        self._update_fractions_from_children()
        self._schedule_save()

    def raise_camera_by_index(self, index: int) -> None:
        """Bring a specific camera to the front (z-order)."""
        if 0 <= index < len(self._cam_widgets):
            self._cam_widgets[index].raise_()

    def _on_camera_power_toggled(self) -> None:
        """Called when any camera toggles visibility — forward to main window."""
        parent = self.parent()
        while parent and not hasattr(parent, "_update_cam_toggles"):
            parent = parent.parent()
        if parent:
            parent._update_cam_toggles()

    def get_power_states(self) -> list[bool]:
        """Return power-on state for all cameras (for dropdown labels)."""
        return [cw._powered_on for cw in self._cam_widgets]

    def add_camera(self, name: str, url: str, protocol: str = "rtsp") -> None:
        self._cameras_config.append({"name": name, "url": url, "protocol": protocol})

        # Auto-position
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
        if len(self._cameras_config) <= 1:
            return
        if index < 0 or index >= len(self._cameras_config):
            return

        self._cam_widgets[index].stop()
        self._cameras_config.pop(index)
        if index < len(self._fractions):
            self._fractions.pop(index)
        self._build()
        self._schedule_save()

    def stop_all(self) -> None:
        for cw in self._cam_widgets:
            cw.stop()

    # ------------------------------------------------------------------
    # Config saving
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
        for i, cam_conf in enumerate(self._cameras_config):
            frac = self._fractions[i] if i < len(self._fractions) else (0.02, 0.02, 0.35, 0.35)
            if frac is None:
                frac = (0.02, 0.02, 0.35, 0.35)
            fx, fy, fw, fh = frac
            entry = {"name": cam_conf["name"], "frac": {
                "x": round(fx, 6), "y": round(fy, 6),
                "width": round(fw, 6), "height": round(fh, 6),
            }}
            # In DB mode, don't save URL/protocol — they stay in the DB
            # Only positions are persisted so layout survives reloads
            if not self._db_mode:
                url = cam_conf.get("url", "")
                if url:
                    entry["url"] = url
                    entry["protocol"] = cam_conf.get("protocol", "rtsp")
            cameras_data.append(entry)

        config = {
            "title": self._window_title,
            "fullscreen": False,
            "fps": 30,
            "cameras": cameras_data,
        }

        # Preserve existing config values (like fullscreen, fps, etc.)
        # instead of overwriting them with hardcoded defaults
        if self._config_path and self._config_path.exists():
            try:
                with open(self._config_path, "r") as f_existing:
                    existing = json.load(f_existing)
                for key in ("title", "fullscreen", "fps", "layout"):
                    if key in existing:
                        config[key] = existing[key]
            except Exception:
                pass

        try:
            tmp_path = self._config_path.with_suffix(".json.tmp")
            with open(tmp_path, "w") as f:
                json.dump(config, f, indent=2)
            tmp_path.replace(self._config_path)
            logger.info("Layout auto-saved to %s", self._config_path)
        except Exception as e:
            logger.warning("Failed to save config: %s", e)

    def save_now(self) -> None:
        if self._save_timer.isActive():
            self._save_timer.stop()
        self._update_fractions_from_children()
        self._save_config()

    def __del__(self) -> None:
        self.stop_all()