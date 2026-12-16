"""
Global native event filter that raises CameraWidget on mouse click.

VLC creates a native child window (HWND on Windows, X11 Window on Linux)
for video rendering. Mouse clicks on the video area go to that native
window and NEVER reach Qt's event system. This module intercepts those
clicks at the OS level and raises the parent CameraWidget.

Strategy (Windows):
  1. QAbstractNativeEventFilter — catches messages in Qt's event loop
     (may not work in all PySide6 versions)
  2. SetWindowsHookEx(WH_MOUSE_LL) — low-level mouse hook, catches ALL
     mouse events system-wide before any window sees them (fallback)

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
# CameraWidget registry
# ---------------------------------------------------------------------------

# Maps native HWND (as plain Python int) -> CameraWidget
_hwnd_to_widget: dict[int, QWidget] = {}


def register_widget(hwnd: int, widget: QWidget) -> None:
    """Register a CameraWidget by its native window handle (int)."""
    key = int(hwnd)
    _hwnd_to_widget[key] = widget
    logger.debug("Registered HWND %d for %s", key, widget._name)


def unregister_widget(hwnd: int) -> None:
    _hwnd_to_widget.pop(int(hwnd), None)


# ---------------------------------------------------------------------------
# Native event filter (QAbstractNativeEventFilter)
# ---------------------------------------------------------------------------


class NativeRaiseFilter(QAbstractNativeEventFilter):
    """Intercepts native mouse clicks and raises CameraWidgets."""

    def nativeEventFilter(self, eventType: bytes, message) -> bool:
        try:
            if eventType == b"windows_generic_MSG":
                self._handle_windows_msg(message)
            elif eventType == b"xcb_generic_event_t":
                self._handle_xcb_event(message)
        except Exception:
            pass
        return False  # never block the event

    def _handle_windows_msg(self, message) -> None:
        import ctypes
        from ctypes import wintypes

        WM_LBUTTONDOWN = 0x0201
        WM_NCLBUTTONDOWN = 0x00A1
        WM_LBUTTONDBLCLK = 0x0203

        # message is a void* — in PySide6 it's either int or voidptr
        try:
            addr = int(message)
        except (TypeError, ValueError):
            addr = message.__int__()

        msg = ctypes.wintypes.MSG.from_address(addr)
        if msg.message not in (WM_LBUTTONDOWN, WM_NCLBUTTONDOWN, WM_LBUTTONDBLCLK):
            return

        self._raise_for_hwnd(int(msg.hwnd))

    def _handle_xcb_event(self, message) -> None:
        try:
            import struct
            data = bytes(message)
            if len(data) < 32:
                return
            response_type = data[0] & 0x7F
            if response_type != 4:  # XCB_BUTTON_PRESS
                return
            event_window = struct.unpack_from("=I", data, 12)[0]
            self._raise_for_hwnd(event_window)
        except Exception:
            pass

    @staticmethod
    def _raise_for_hwnd(hwnd_int: int) -> None:
        """Walk up HWND parent chain and raise the owning CameraWidget."""
        _raise_widget_for_hwnd(hwnd_int)


def _raise_widget_for_hwnd(hwnd_int: int) -> None:
    """Module-level: find and raise CameraWidget by HWND."""
    widget = _find_widget_by_hwnd(hwnd_int)
    if widget is not None:
        logger.debug("Raising %s", widget._name)
        QTimer.singleShot(0, widget.raise_)


def _find_widget_by_hwnd(hwnd_int: int) -> Optional[QWidget]:
    """Walk up HWND parent chain to find a registered CameraWidget."""
    import ctypes

    # Check direct match
    widget = _hwnd_to_widget.get(hwnd_int)
    if widget is not None:
        logger.debug("Direct HWND match: %d -> %s", hwnd_int, widget._name)
        return widget

    # Walk up parent chain (VLC's child -> VlcSurface -> CameraWidget)
    current = hwnd_int
    visited = 0
    while current and visited < 20:
        widget = _hwnd_to_widget.get(current)
        if widget is not None:
            logger.debug("Parent walk: %d -> parent %d -> %s",
                         hwnd_int, current, widget._name)
            return widget
        current = ctypes.windll.user32.GetParent(current)
        visited += 1

    logger.debug("No CameraWidget found for HWND %d (walked %d levels)",
                 hwnd_int, visited)
    return None


# ---------------------------------------------------------------------------
# Low-level mouse hook (WH_MOUSE_LL) — bulletproof fallback for Windows
# ---------------------------------------------------------------------------

_mouse_hook = None  # keep ref to prevent GC
_mouse_hook_id = 0


def _install_ll_mouse_hook() -> None:
    """Install a low-level mouse hook via SetWindowsHookEx.

    WH_MOUSE_LL (14) catches ALL mouse events before any window sees
    them. This is the most reliable way to intercept clicks on VLC's
    native child window.

    The hook procedure runs in a separate thread context, so we must
    use QTimer.singleShot to dispatch to Qt's main thread.
    """
    global _mouse_hook, _mouse_hook_id

    if _mouse_hook_id != 0:
        return  # already installed

    try:
        import ctypes
        from ctypes import wintypes

        WH_MOUSE_LL = 14
        WM_LBUTTONDOWN = 0x0201

        HOOKPROC = ctypes.WINFUNCTYPE(
            ctypes.c_long,          # LRESULT
            ctypes.c_int,           # nCode
            wintypes.WPARAM,        # wParam
            wintypes.LPARAM,        # lParam
        )

        # Set proper argtypes for CallNextHookEx to avoid 64-bit overflow
        ctypes.windll.user32.CallNextHookEx.argtypes = [
            wintypes.HHOOK,     # hhk
            ctypes.c_int,       # nCode
            wintypes.WPARAM,    # wParam
            wintypes.LPARAM,    # lParam
        ]
        ctypes.windll.user32.CallNextHookEx.restype = ctypes.c_long

        @HOOKPROC
        def mouse_proc(nCode, wParam, lParam):
            if nCode >= 0 and wParam == WM_LBUTTONDOWN:
                pt = ctypes.wintypes.POINT()
                ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
                hwnd = ctypes.windll.user32.WindowFromPoint(pt)
                if hwnd:
                    hwnd_int = int(hwnd)
                    logger.debug("LL hook: click at (%d,%d) HWND=%d",
                                 pt.x, pt.y, hwnd_int)
                    _raise_widget_for_hwnd(hwnd_int)
            return ctypes.windll.user32.CallNextHookEx(0, nCode, wParam, lParam)

        _mouse_hook = mouse_proc  # prevent GC
        _mouse_hook_id = ctypes.windll.user32.SetWindowsHookExW(
            WH_MOUSE_LL,
            mouse_proc,
            None,  # hMod=NULL — hook proc is in current module (Python), not a DLL
            0,     # dwThreadId=0 — global hook (required for WH_MOUSE_LL)
        )
        if _mouse_hook_id:
            logger.info("Low-level mouse hook installed (id=%d)", _mouse_hook_id)
        else:
            logger.warning("SetWindowsHookEx failed (error %d)",
                           ctypes.windll.kernel32.GetLastError())
            _mouse_hook = None
    except Exception as e:
        logger.warning("Failed to install low-level mouse hook: %s", e)
        _mouse_hook = None


# ---------------------------------------------------------------------------
# Installer
# ---------------------------------------------------------------------------

_filter_instance: Optional[NativeRaiseFilter] = None


def install_native_raise_filter() -> None:
    """Install all native raise mechanisms.

    Call once at app startup, after QApplication is created.
    Installs both QAbstractNativeEventFilter and (on Windows) a
    low-level mouse hook for maximum reliability.
    """
    global _filter_instance
    if _filter_instance is not None:
        return  # already installed

    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        logger.warning("No QApplication instance — cannot install native filter")
        return

    # 1. QAbstractNativeEventFilter (catches messages in Qt's event loop)
    _filter_instance = NativeRaiseFilter()
    app.installNativeEventFilter(_filter_instance)
    logger.info("NativeRaiseFilter installed via QAbstractNativeEventFilter")

    # 2. Low-level mouse hook (catches ALL mouse events, bulletproof)
    if sys.platform == "win32":
        _install_ll_mouse_hook()
        logger.info("Low-level mouse hook requested")
    else:
        logger.info("Platform is %s — skipping WH_MOUSE_LL hook", sys.platform)