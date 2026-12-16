"""
Single camera display widget with drag, resize, and edge snapping.

Uses VLC directly for video playback — no Python frame decoding.
VLC handles RTSP natively with hardware acceleration and renders
straight to the widget. This is how OBS does it: C/C++ rendering
pipeline, no Python involvement per frame.

Drag by the title bar, resize from any edge or corner.
Snaps face-to-face like Windows window management.
"""

import logging
import os
import platform
import sys
import threading
import time
from typing import Optional

# --- VLC DLL auto-detection (Windows) ---
# python-vlc searches for libvlc.dll in the current dir by default.
# On Windows, VLC is installed in Program Files. We set the env var
# so python-vlc can find it without copying DLLs into the project.
if sys.platform == "win32":
    program_files = os.environ.get("ProgramFiles", r"C:\Program Files")
    program_files_x86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    vlc_dirs = [
        os.path.join(program_files, "VideoLAN", "VLC"),
        os.path.join(program_files_x86, "VideoLAN", "VLC"),
        r"C:\Program Files\VideoLAN\VLC",
        r"C:\Program Files (x86)\VideoLAN\VLC",
    ]
    for vlc_dir in vlc_dirs:
        dll_path = os.path.join(vlc_dir, "libvlc.dll")
        if os.path.exists(dll_path):
            os.environ["PYTHON_VLC_LIB_PATH"] = dll_path
            os.environ["VLC_PLUGIN_PATH"] = vlc_dir
            break

import vlc

from PySide6.QtCore import Qt, QRect, QEvent, QTimer
from PySide6.QtGui import QMouseEvent, QResizeEvent
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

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
# VLC Video Surface
# ---------------------------------------------------------------------------

class VlcSurface(QWidget):
    """A widget that VLC renders video into directly.

    The native window handle (winId) is passed to VLC so it renders
    straight to this widget's backing surface — no frame copying, no
    Python processing, no QPainter overhead.

    VLC creates its own native child window (HWND on Windows, XWindow
    on Linux) for actual video rendering. Mouse clicks on the video
    area go to that native window, NOT through Qt's event system.
    We hook into the native window procedure to intercept clicks and
    raise the parent CameraWidget.
    """

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._vlc_player: Optional[object] = None
        self._native_hooked = False
        self._original_wndproc = None  # keep ref to prevent GC
        self._hook_wndproc = None      # keep ref to prevent GC
        self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setStyleSheet("background-color: #000000;")

    def set_vlc_player(self, player: object) -> None:
        """Associate this surface with a VLC MediaPlayer."""
        self._vlc_player = player

    def hook_native_events(self) -> None:
        """Find VLC's video child window and intercept mouse clicks.

        Must be called AFTER VLC has started playing and created its
        native child window (use QTimer.singleShot with ~500ms delay).
        Retries once if the child window hasn't appeared yet.
        """
        if self._native_hooked:
            return
        if sys.platform == "win32":
            self._hook_win32()

    def _hook_win32(self) -> None:
        """Windows: subclass VLC's video HWND to forward mouse clicks."""
        try:
            import ctypes
            from ctypes import wintypes
        except ImportError:
            return

        parent_hwnd = wintypes.HWND(int(self.winId()))

        # Find the VLC video child window (first child of our HWND)
        child_hwnd = wintypes.HWND()

        @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        def _enum_proc(hwnd, _):
            nonlocal child_hwnd
            child_hwnd.value = hwnd
            return False  # stop after first child

        ctypes.windll.user32.EnumChildWindows(parent_hwnd, _enum_proc, 0)

        if not child_hwnd.value:
            logger.debug("VLC child HWND not found yet — will retry")
            return

        # Store the VLC child HWND for later use in nativeEventFilter
        self._vlc_child_hwnd = child_hwnd.value

        GWL_WNDPROC = -4
        WM_LBUTTONDOWN = 0x0201
        WM_NCLBUTTONDOWN = 0x00A1
        WM_LBUTTONDBLCLK = 0x0203

        # Keep a strong ref so ctypes doesn't GC the callback
        self._hook_wndproc = ctypes.WINFUNCTYPE(
            ctypes.c_long,          # LRESULT CALLBACK
            wintypes.HWND,          # hwnd
            wintypes.UINT,          # uMsg
            wintypes.WPARAM,        # wParam
            wintypes.LPARAM,        # lParam
        )(self._make_win32_wndproc())

        self._original_wndproc = ctypes.windll.user32.SetWindowLongPtrW(
            child_hwnd.value,
            GWL_WNDPROC,
            self._hook_wndproc,
        )
        self._native_hooked = True
        logger.debug("VLC child HWND hooked — mouse clicks forwarded")

    def _make_win32_wndproc(self):
        """Return a WNDPROC closure that forwards mouse clicks to Qt."""
        WM_LBUTTONDOWN = 0x0201
        WM_NCLBUTTONDOWN = 0x00A1
        WM_LBUTTONDBLCLK = 0x0203

        def wndproc(hwnd, msg, wparam, lparam):
            if msg in (WM_LBUTTONDOWN, WM_NCLBUTTONDOWN, WM_LBUTTONDBLCLK):
                parent = self.parent()
                if parent and hasattr(parent, "raise_"):
                    # Schedule raise_ on Qt's main thread via zero-timer
                    from PySide6.QtCore import QTimer
                    QTimer.singleShot(0, parent.raise_)
            # Pass through to original VLC window proc (don't eat the event)
            return ctypes.windll.user32.CallWindowProcW(
                self._original_wndproc, hwnd, msg, wparam, lparam,
            )
        return wndproc

    def resizeEvent(self, event: QResizeEvent) -> None:
        """Update VLC aspect ratio to match widget size — forces stretch."""
        super().resizeEvent(event)
        if self._vlc_player is not None and event.size().isValid():
            w = event.size().width()
            h = event.size().height()
            if w > 0 and h > 0:
                try:
                    # Set VLC aspect ratio to match widget exactly = stretch!
                    self._vlc_player.video_set_aspect_ratio(f"{w}:{h}")
                except Exception:
                    pass


# ---------------------------------------------------------------------------
# Camera Widget
# ---------------------------------------------------------------------------

class CameraWidget(QWidget):
    """A camera widget that plays RTSP/HTTP video via VLC.

    The widget is freely draggable by the title bar, resizable from any
    edge/corner, and snaps to other cameras and container edges like
    Windows window management.

    VLC handles all video decoding and rendering natively (C/C++),
    providing smooth, hardware-accelerated playback.
    """

    def __init__(self, name: str, url: str, index: int,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._name = name
        self._url = url
        self.index = index
        self._powered_on = True

        # Visual styling
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(
            "CameraWidget { background-color: #1a1a2e; "
            "border: 1px solid #2ecc71; border-radius: 6px; }"
        )
        self.setMinimumSize(160, 120)
        self.setMouseTracking(True)

        # --- Layout ---
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(0)

        # Title bar (drag handle) — name + power toggle
        title_bar = QHBoxLayout()
        title_bar.setContentsMargins(4, 4, 4, 2)
        title_bar.setSpacing(4)

        self._name_label = QLabel(name)
        self._name_label.setStyleSheet(
            "color: #fff; background: #2ecc71; padding: 4px 10px; "
            "border-radius: 4px; font-size: 12px; font-weight: 700;"
        )
        self._name_label.setCursor(Qt.CursorShape.SizeAllCursor)
        title_bar.addWidget(self._name_label, stretch=1)

        self._power_btn = QPushButton("WŁ.")
        self._power_btn.setFixedSize(28, 22)
        self._power_btn.setStyleSheet(
            "QPushButton { background: #2ecc71; color: #fff; border: none; "
            "border-radius: 3px; font-size: 9px; font-weight: bold; }"
            "QPushButton:hover { background: #27ae60; }"
        )
        self._power_btn.clicked.connect(self._toggle_visible)
        title_bar.addWidget(self._power_btn)

        layout.addLayout(title_bar)

        # VLC video surface — fills the rest of the widget
        self._vlc_surface = VlcSurface()
        layout.addWidget(self._vlc_surface, stretch=1)

        # --- VLC setup ---
        self._vlc_instance: Optional[vlc.Instance] = None
        self._vlc_player: Optional[vlc.MediaPlayer] = None
        self._setup_vlc()

        # --- Drag / resize state ---
        self._dragging = False
        self._resize_zone = ZONE_NONE
        self._drag_start: Optional[QMouseEvent] = None
        self._drag_rect = QRect()

        # Install event filters on all children so clicking ANYWHERE
        # on this widget raises it to front (not just the 2px border)
        self._name_label.installEventFilter(self)
        self._power_btn.installEventFilter(self)
        self._vlc_surface.installEventFilter(self)

    def _setup_vlc(self) -> None:
        """Initialize VLC instance and player for this camera."""
        vlc_args = [
            "--no-xlib",  # prevent X11 threading issues on Linux
            "--network-caching=5000",  # 5s cache for HEVC high-bitrate streams
            "--rtsp-tcp",  # TCP transport for RTSP
            "--live-caching=500",  # live cache (buffer the stream properly)
            "--clock-synchro=0",  # no clock syncing
            "--avcodec-hw=disable",  # force software decoding (HEVC on old GPUs)
            "--avcodec-threads=4",  # multi-threaded HEVC software decoding
            "--no-drop-late-frames",  # don't drop frames when decoder is slow
            "--rtsp-frame-buffer-size=2000000",  # 2MB RTSP buffer (default way too small for HEVC)
        ]
        self._vlc_instance = vlc.Instance(*vlc_args)
        self._vlc_player = self._vlc_instance.media_player_new()
        media = self._vlc_instance.media_new(self._url)
        self._vlc_player.set_media(media)

        # Set the render surface — this is the key step
        # VLC renders directly into the Qt widget via native window handle
        if platform.system() == "Windows":
            self._vlc_player.set_hwnd(int(self._vlc_surface.winId()))
        else:
            self._vlc_player.set_xwindow(int(self._vlc_surface.winId()))

        # Tell the surface to update VLC's aspect ratio on every resize
        self._vlc_surface.set_vlc_player(self._vlc_player)

        # Start playback
        self._vlc_player.play()

        # Hook VLC's native child window to intercept mouse clicks
        # VLC creates the child window async after play(), so we retry
        QTimer.singleShot(500, self._vlc_surface.hook_native_events)
        QTimer.singleShot(1500, self._vlc_surface.hook_native_events)

        # Set initial aspect ratio to match current widget size
        w = self._vlc_surface.width()
        h = self._vlc_surface.height()
        if w > 0 and h > 0:
            self._vlc_player.video_set_aspect_ratio(f"{w}:{h}")

        logger.info("%s: VLC started for %s", self._name, self._url)

    def eventFilter(self, obj, event):
        """Catch mouse presses on ANY child to raise z-order.

        Clicking a child widget (title bar, power button, VLC surface)
        dispatches the event to the child, not to CameraWidget.
        This filter intercepts those and raises the whole widget.
        """
        if event.type() == QEvent.Type.MouseButtonPress:
            self.raise_()
        return super().eventFilter(obj, event)

    def _toggle_visible(self) -> None:
        """Toggle this camera's visibility in the grid."""
        self._powered_on = not self._powered_on
        if self._powered_on:
            self._vlc_player.play()
            self.show()
            self._power_btn.setText("WŁ.")
            self._power_btn.setStyleSheet(
                "QPushButton { background: #2ecc71; color: #fff; border: none; "
                "border-radius: 3px; font-size: 9px; font-weight: bold; }"
                "QPushButton:hover { background: #27ae60; }"
            )
        else:
            self._vlc_player.stop()
            self.hide()
            self._power_btn.setText("WYŁ.")
            self._power_btn.setStyleSheet(
                "QPushButton { background: #555; color: #888; border: none; "
                "border-radius: 3px; font-size: 9px; font-weight: bold; }"
                "QPushButton:hover { background: #666; }"
            )
        # Notify parent so dropdown gets updated
        parent = self.parent()
        if parent and hasattr(parent, "_on_camera_power_toggled"):
            parent._on_camera_power_toggled()

    def stop(self) -> None:
        """Stop VLC playback and release resources (with 2-second timeout)."""
        player = self._vlc_player
        instance = self._vlc_instance
        self._vlc_player = None
        self._vlc_instance = None

        if player is None:
            return

        # Stop VLC with a timeout — stop() can hang on RTSP disconnect
        stop_done = threading.Event()

        def _do_stop() -> None:
            try:
                player.stop()
            except Exception:
                pass
            try:
                if instance:
                    instance.release()
            except Exception:
                pass
            stop_done.set()

        t = threading.Thread(target=_do_stop, daemon=True)
        t.start()
        stop_done.wait(timeout=2.0)  # don't wait forever

    def update_size_label(self) -> None:
        pass  # not needed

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
        """Apply edge snapping — face-to-face like Windows window management."""
        others = self._get_other_geometries()
        canvas_w, canvas_h = self._get_canvas_size()

        left, right = new_x, new_x + new_w
        top, bottom = new_y, new_y + new_h

        # ---- Horizontal snap candidates ----
        best_x = new_x
        best_x_dist = SNAP_THRESHOLD

        def _check_x(candidate_x: int) -> None:
            nonlocal best_x, best_x_dist
            d = abs(candidate_x - new_x)
            if d < best_x_dist:
                best_x = candidate_x
                best_x_dist = d

        _check_x(0)
        _check_x(canvas_w - new_w)

        for ox, oy, ow, oh in others:
            o_left, o_right = ox, ox + ow
            o_top, o_bottom = oy, oy + oh
            if not self._ranges_overlap(top, bottom, o_top, o_bottom):
                continue
            _check_x(ox - new_w)        # right → their left
            _check_x(ox + ow)           # left → their right
            _check_x(ox)                # left → their left
            _check_x(ox + ow - new_w)   # right → their right

        # ---- Vertical snap candidates ----
        best_y = new_y
        best_y_dist = SNAP_THRESHOLD

        def _check_y(candidate_y: int) -> None:
            nonlocal best_y, best_y_dist
            d = abs(candidate_y - new_y)
            if d < best_y_dist:
                best_y = candidate_y
                best_y_dist = d

        _check_y(0)
        _check_y(canvas_h - new_h)

        for ox, oy, ow, oh in others:
            o_left, o_right = ox, ox + ow
            o_top, o_bottom = oy, oy + oh
            if not self._ranges_overlap(left, right, o_left, o_right):
                continue
            _check_y(oy - new_h)        # bottom → their top
            _check_y(oy + oh)           # top → their bottom
            _check_y(oy)                # top → their top
            _check_y(oy + oh - new_h)   # bottom → their bottom

        return best_x, best_y

    def _snap_resize_edge(self, x: int, y: int, w: int, h: int,
                          zone: int) -> tuple[int, int, int, int]:
        """Snap the active resize edge to nearby camera / container edges."""
        others = self._get_other_geometries()
        canvas_w, canvas_h = self._get_canvas_size()

        left, right = x, x + w
        top, bottom = y, y + h

        active_left = zone in (ZONE_LEFT, ZONE_TOPLEFT, ZONE_BOTTOMLEFT)
        active_right = zone in (ZONE_RIGHT, ZONE_TOPRIGHT, ZONE_BOTTOMRIGHT)
        active_top = zone in (ZONE_TOP, ZONE_TOPLEFT, ZONE_TOPRIGHT)
        active_bottom = zone in (ZONE_BOTTOM, ZONE_BOTTOMLEFT, ZONE_BOTTOMRIGHT)

        if active_left:
            best_x = left
            best_x_dist = SNAP_THRESHOLD
            def _check_xl(candidate: int) -> None:
                nonlocal best_x, best_x_dist
                d = abs(candidate - left)
                if d < best_x_dist:
                    best_x = candidate
                    best_x_dist = d
            _check_xl(0)
            for ox, oy, ow, oh in others:
                o_top, o_bottom = oy, oy + oh
                if not self._ranges_overlap(top, bottom, o_top, o_bottom):
                    continue
                _check_xl(ox + ow)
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
            _check_xr(canvas_w)
            for ox, oy, ow, oh in others:
                o_top, o_bottom = oy, oy + oh
                if not self._ranges_overlap(top, bottom, o_top, o_bottom):
                    continue
                _check_xr(ox)
                _check_xr(ox + ow)
            new_w = best_right - x
            if new_w >= self.minimumWidth():
                w = new_w

        if active_top:
            best_y = top
            best_y_dist = SNAP_THRESHOLD
            def _check_yt(candidate: int) -> None:
                nonlocal best_y, best_y_dist
                d = abs(candidate - top)
                if d < best_y_dist:
                    best_y = candidate
                    best_y_dist = d
            _check_yt(0)
            for ox, oy, ow, oh in others:
                o_left, o_right = ox, ox + ow
                if not self._ranges_overlap(left, right, o_left, o_right):
                    continue
                _check_yt(oy + oh)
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
            _check_yb(canvas_h)
            for ox, oy, ow, oh in others:
                o_left, o_right = ox, ox + ow
                if not self._ranges_overlap(left, right, o_left, o_right):
                    continue
                _check_yb(oy)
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
            self._notify_parent()
            event.accept()
        super().mouseReleaseEvent(event)

    def _constrain_to_parent(self, new_x: int, new_y: int,
                             new_w: int, new_h: int) -> tuple[int, int]:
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
        new_x, new_y = self._snap_position(new_x, new_y, new_w, new_h)
        new_x, new_y = self._constrain_to_parent(new_x, new_y, new_w, new_h)
        self.move(new_x, new_y)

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

        x, y, w, h = self._snap_resize_edge(x, y, w, h, zone)
        x, y = self._constrain_to_parent(x, y, w, h)
        self.setGeometry(x, y, w, h)

    # ======================================================================
    # Parent notification
    # ======================================================================

    def _notify_parent(self) -> None:
        parent = self.parent()
        if parent and hasattr(parent, "on_camera_moved"):
            parent.on_camera_moved()

    def __del__(self) -> None:
        self.stop()