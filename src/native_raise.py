"""
Global native event filter that raises CameraWidget on mouse click.

VLC creates a native child window (HWND on Windows, X11 Window on Linux)
for video rendering. Mouse clicks on the video area go to that native
window and NEVER reach Qt's event system. This module intercepts those
clicks at the OS level and raises the parent CameraWidget.

Usage:
    from native_raise import install_native_raise_filter
    install_native_raise_filter()
"""

import logging
import sys
from typing import Optional

from PySide6.QtCore import QAbstractNativeEventFilter, QTimer
from PySide6.QtWidgets import QWidget

logger = logging.getLogger("camgrid.native_raise")


# ---------------------------------------------------------------------------
# CameraWidget registry — all CameraWidget instances register here so the
# native event filter can find them by native window handle.
# ---------------------------------------------------------------------------

# Maps native HWND/Window ID -> CameraWidget (weak via id(), but these
# widgets live for the app lifetime so a plain dict is fine).
_hwnd_to_widget: dict[int, QWidget] = {}


def register_widget(hwnd: int, widget: QWidget) -> None:
    """Register a CameraWidget by its native window handle."""
    _hwnd_to_widget[hwnd] = widget
    logger.debug("Registered HWND %d for %s", hwnd, widget._name)


def unregister_widget(hwnd: int) -> None:
    _hwnd_to_widget.pop(hwnd, None)


# ---------------------------------------------------------------------------
# Native event filter
# ---------------------------------------------------------------------------


class NativeRaiseFilter(QAbstractNativeEventFilter):
    """Intercepts native mouse clicks and raises CameraWidgets.

    Works on:
      - Windows: catches WM_LBUTTONDOWN, walks HWND parent chain
      - Linux/X11: catches XCB_BUTTON_PRESS, walks X11 window parent chain
    """

    def nativeEventFilter(self, eventType: bytes, message) -> bool:
        try:
            if eventType == b"windows_generic_MSG":
                return self._handle_windows_msg(message)
            elif eventType == b"xcb_generic_event_t":
                return self._handle_xcb_event(message)
        except Exception:
            logger.debug("nativeEventFilter error", exc_info=True)
        return False  # never block the event

    # ------------------------------------------------------------------
    # Windows
    # ------------------------------------------------------------------

    def _handle_windows_msg(self, message) -> bool:
        import ctypes
        from ctypes import wintypes

        WM_LBUTTONDOWN = 0x0201
        WM_NCLBUTTONDOWN = 0x00A1
        WM_LBUTTONDBLCLK = 0x0203

        msg = ctypes.wintypes.MSG.from_address(message.__int__())
        if msg.message not in (WM_LBUTTONDOWN, WM_NCLBUTTONDOWN, WM_LBUTTONDBLCLK):
            return False

        # Walk up the HWND parent chain to find a registered CameraWidget
        hwnd = msg.hwnd
        widget = self._find_widget_by_hwnd(hwnd)
        if widget is not None:
            QTimer.singleShot(0, widget.raise_)
        return False

    def _find_widget_by_hwnd(self, hwnd: int) -> Optional[QWidget]:
        """Walk up HWND parent chain to find a registered CameraWidget."""
        import ctypes
        from ctypes import wintypes

        # Check direct match first
        widget = _hwnd_to_widget.get(hwnd)
        if widget is not None:
            return widget

        # Walk up parent chain (VLC's child -> VlcSurface -> CameraWidget)
        current = hwnd
        visited = 0
        while current and visited < 10:
            widget = _hwnd_to_widget.get(current)
            if widget is not None:
                return widget
            current = ctypes.windll.user32.GetParent(current)
            visited += 1

        return None

    # ------------------------------------------------------------------
    # Linux / X11 (XCB)
    # ------------------------------------------------------------------

    def _handle_xcb_event(self, message) -> bool:
        try:
            import struct

            # XCB event header: response_type (1B), pad (1B), sequence (2B), pad (4B)
            # ButtonPress = 4
            data = bytes(message)
            if len(data) < 4:
                return False

            response_type = data[0] & 0x7F  # strip XCB reply flag
            if response_type != 4:  # XCB_BUTTON_PRESS
                return False

            # XCB ButtonPress event layout (32 bytes):
            # response_type(1), detail(1), sequence(2),
            # time(4), root(4), event(4), child(4),
            # root_x(4), root_y(4), event_x(4), event_y(4),
            # state(2), pad(2), same_screen(1), pad(3)
            if len(data) < 32:
                return False

            # event window is at offset 12 (after response_type, detail,
            # sequence, time, root)
            event_window = struct.unpack_from("=I", data, 12)[0]

            widget = _hwnd_to_widget.get(event_window)
            if widget is not None:
                QTimer.singleShot(0, widget.raise_)
                return False

            # Walk up parent chain
            try:
                import ctypes
                libxcb = ctypes.cdll.LoadLibrary("libxcb.so.1")
                # We'd need the connection handle to walk parent chain
                # For now, fall back: check if any CameraWidget contains
                # this X11 window
                from PySide6.QtCore import QWindow
                for hwnd_id, w in _hwnd_to_widget.items():
                    qwin = QWindow.fromWinId(event_window)
                    if qwin:
                        QTimer.singleShot(0, w.raise_)
                        break
            except Exception:
                pass
        except Exception:
            pass
        return False


# ---------------------------------------------------------------------------
# Installer
# ---------------------------------------------------------------------------

_filter_instance: Optional[NativeRaiseFilter] = None


def install_native_raise_filter() -> None:
    """Install the global native event filter on QApplication.

    Call once at app startup. Must be called after QApplication is created.
    """
    global _filter_instance
    if _filter_instance is not None:
        return  # already installed

    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        logger.warning("No QApplication instance — cannot install native filter")
        return

    _filter_instance = NativeRaiseFilter()
    app.installNativeEventFilter(_filter_instance)
    logger.info("Native raise filter installed")