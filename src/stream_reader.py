"""
Stream reader for camera sources using OpenCV.

Uses cv2.VideoCapture (which bundles FFmpeg internally, no separate
ffmpeg install needed). The reader thread reads frames as fast as
possible with no throttling, so the internal buffer stays nearly empty
and we always get the freshest frame.

On Windows OpenCV ships its own FFmpeg DLLs, so this works without
installing anything extra.
"""

import logging
import time
from threading import Event, Lock, Thread
from typing import Optional

import cv2
import numpy as np
from PySide6.QtGui import QImage

logger = logging.getLogger("camgrid.stream")


class StreamReader:
    """Reads frames from a single camera stream with auto-reconnect.

    Runs a background thread that continuously reads frames at full speed
    and keeps only the latest one. If the stream drops, it retries with
    exponential backoff.

    FPS control happens at the display level (CameraWidget), not here.
    """

    RETRY_DELAY_SECONDS: float = 3.0
    RECONNECT_BACKOFF_MAX: float = 30.0

    def __init__(self, name: str, url: str, protocol: str = "rtsp") -> None:
        self.name = name
        self.url = url
        self.protocol = protocol

        self._cap: Optional[cv2.VideoCapture] = None
        self._frame: Optional[np.ndarray] = None
        self._qimage: Optional[QImage] = None
        self._frame_lock = Lock()
        self._stop_event = Event()
        self._thread: Optional[Thread] = None
        self._connected = False
        self._reconnect_count = 0

    # --- Public API ---

    @property
    def connected(self) -> bool:
        return self._connected

    def start(self, fps_limit: float = 0.0) -> None:
        """Start reading frames in a background thread.

        Args:
            fps_limit: Ignored — the reader runs at full speed.
                       FPS control is at the display level.
        """
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = Thread(target=self._read_loop, daemon=True, name=f"stream-{self.name}")
        self._thread.start()

    def stop(self) -> None:
        """Signal the reader thread to stop and release resources."""
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=3.0)
        self._release()

    def get_frame(self) -> Optional[np.ndarray]:
        """Get the most recent frame, or None if no frame is available."""
        with self._frame_lock:
            if self._frame is None:
                return None
            return self._frame.copy()

    def get_qimage(self) -> Optional[QImage]:
        """Get the most recent frame as a pre-converted RGB QImage.

        Conversion happens in the reader thread, so this is a lightweight
        shallow copy (implicit sharing). Safe to use after the lock is
        released.
        """
        with self._frame_lock:
            if self._qimage is not None:
                return QImage(self._qimage)  # shallow copy, refcount++

    def get_frame_size(self) -> tuple[int, int]:
        """Get the (width, height) of the most recent frame."""
        with self._frame_lock:
            if self._frame is not None:
                h, w = self._frame.shape[:2]
                return (w, h)
        return (0, 0)

    # --- Internal ---

    def _read_loop(self) -> None:
        """Background loop: connect, read frames, reconnect on failure.

        Reads frames as fast as OpenCV delivers them — no FPS throttling.
        This keeps the internal decoder buffer nearly empty so we always
        get the freshest frame available.
        """
        while not self._stop_event.is_set():
            try:
                self._connect()
                self._read_frames()
            except Exception as e:
                logger.warning("%s: stream error: %s", self.name, e)
                self._connected = False
                self._release()

            if self._stop_event.is_set():
                break

            delay = min(
                self.RETRY_DELAY_SECONDS * (2 ** min(self._reconnect_count, 4)),
                self.RECONNECT_BACKOFF_MAX,
            )
            self._reconnect_count += 1
            logger.info("%s: reconnecting in %.0fs (attempt %d)", self.name, delay, self._reconnect_count)
            self._stop_event.wait(delay)

    def _connect(self) -> None:
        """Open the video capture with protocol-specific settings."""
        self._release()

        backend = cv2.CAP_FFMPEG if self.protocol == "rtsp" else cv2.CAP_ANY

        self._cap = cv2.VideoCapture(self.url, backend)

        # Minimise internal buffer — we want the freshest frame, not history
        self._cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

        if not self._cap.isOpened():
            raise ConnectionError(f"Failed to open stream: {self.url}")

        self._reconnect_count = 0
        logger.info("%s: connected to %s", self.name, self.url)

    def _read_frames(self) -> None:
        """Read frames at full speed and keep only the latest.

        No FPS throttling — reading as fast as possible keeps the
        internal buffer drained so each read returns a fresh frame.
        The display widget controls its own update rate via QTimer.
        """
        while not self._stop_event.is_set():
            if not self._cap or not self._cap.isOpened():
                break

            ret, frame = self._cap.read()
            if not ret or frame is None:
                break

            # Convert to RGB QImage in the reader thread (not main thread)
            qimg = self._bgr_to_qimage(frame)

            with self._frame_lock:
                self._frame = frame
                self._qimage = qimg
                self._connected = True

    @staticmethod
    def _bgr_to_qimage(bgr_frame: np.ndarray) -> QImage:
        """Convert BGR numpy frame to RGB QImage (owns its data)."""
        h, w = bgr_frame.shape[:2]
        rgb = cv2.cvtColor(bgr_frame, cv2.COLOR_BGR2RGB)
        return QImage(
            rgb.data.tobytes(), w, h, w * 3,
            QImage.Format.Format_RGB888,
        )

    def _release(self) -> None:
        """Release the VideoCapture resources."""
        with self._frame_lock:
            self._frame = None
            self._qimage = None
            self._connected = False
            if self._cap:
                try:
                    self._cap.release()
                except Exception:
                    pass
                self._cap = None

    def __del__(self) -> None:
        self.stop()