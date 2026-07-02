"""
Stream reader for camera sources using PyAV (direct FFmpeg/libav bindings).

PyAV is a Python binding for FFmpeg's libraries (libavformat, libavcodec,
libswscale). It provides direct, reliable access to video streams without
the wrapper layer that makes OpenCV's VideoCapture unreliable for RTSP.

Key advantages over OpenCV:
1. Direct libavformat access — proper RTSP transport handling
2. No internal frame buffering — we control the decode pipeline
3. Frame skipping at the packet level — decode only what we display
4. Built-in TCP transport, keepalive, and reconnection
5. Returns frames as numpy arrays (same as OpenCV)
6. Cross-platform with pre-built wheels
"""

import logging
import time
from threading import Event, Lock, Thread
from typing import Optional

import av
import av.container
import av.stream
import numpy as np
from PySide6.QtGui import QImage

logger = logging.getLogger("camgrid.stream")


class StreamReader:
    """Reads frames from a camera stream via PyAV (libavformat).

    Opens the stream with FFmpeg's low-latency options (tcp transport,
    nobuffer, low_delay). The background thread decodes frames and stores
    only the latest one — the display widget controls its own FPS.
    """

    RETRY_DELAY_SECONDS: float = 3.0
    RECONNECT_BACKOFF_MAX: float = 30.0

    def __init__(self, name: str, url: str, protocol: str = "rtsp") -> None:
        self.name = name
        self.url = url
        self.protocol = protocol

        self._container: Optional[av.container.InputContainer] = None
        self._stream: Optional[av.stream.Stream] = None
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
            fps_limit: Ignored — the reader runs at full decode speed.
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
        shallow copy (implicit sharing). Safe to use after the lock.
        """
        with self._frame_lock:
            if self._qimage is not None:
                return QImage(self._qimage)

    def get_frame_size(self) -> tuple[int, int]:
        """Get the (width, height) of the most recent frame."""
        with self._frame_lock:
            if self._frame is not None:
                h, w = self._frame.shape[:2]
                return (w, h)
        return (0, 0)

    # --- Internal ---

    def _read_loop(self) -> None:
        """Background loop: connect, decode frames, reconnect on failure.

        Decodes frames at full speed — no throttling. This keeps the
        internal decode pipeline empty so we always hold the freshest
        frame. The display widget controls its own update rate.
        """
        while not self._stop_event.is_set():
            try:
                self._connect()
                self._decode_frames()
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
        """Open the RTSP/HTTP stream via PyAV with low-latency options."""
        self._release()

        options = {
            "rtsp_transport": "tcp",
            "fflags": "nobuffer",
            "flags": "low_delay",
            "max_delay": "0",
            "probesize": "32",
            "analyzeduration": "0",
        }

        # Use TCP for RTSP, default for HTTP
        if self.protocol != "rtsp":
            del options["rtsp_transport"]

        self._container = av.open(
            self.url,
            options=options,
            timeout=8.0,
        )

        # Select the first video stream
        self._stream = self._container.streams.video[0]
        self._stream.thread_type = "AUTO"  # multi-threaded decode

        # Read and discard the first frame to confirm the stream works
        for packet in self._container.demux(self._stream):
            for _ in packet.decode():
                break
            break

        rate = float(self._stream.average_rate) if self._stream.average_rate else 0
        self._reconnect_count = 0
        self._connected = True
        logger.info(
            "%s: connected (%s, %dx%d, %.1f fps)",
            self.name,
            self._stream.codec_context.name,
            self._stream.codec_context.width,
            self._stream.codec_context.height,
            rate,
        )

    def _decode_frames(self) -> None:
        """Decode frames at full speed, storing only the latest.

        Iterates over demuxed packets, decodes frames, converts to RGB
        QImage, and stores the latest under a lock. Old frames are
        overwritten — we always hold the freshest one.
        """
        for packet in self._container.demux(self._stream):
            if self._stop_event.is_set():
                break

            for frame in packet.decode():
                if self._stop_event.is_set():
                    break

                # Convert AVFrame to numpy (BGR format, same as old OpenCV code)
                img = frame.to_ndarray(format="bgr24")

                # Convert to RGB QImage in reader thread
                qimg = self._bgr_to_qimage(img)

                with self._frame_lock:
                    self._frame = img
                    self._qimage = qimg
                    self._connected = True

    @staticmethod
    def _bgr_to_qimage(bgr_frame: np.ndarray) -> QImage:
        """Convert BGR numpy frame to RGB QImage (owns its data)."""
        h, w = bgr_frame.shape[:2]
        # BGR → RGB via numpy (avoids cv2 dependency)
        rgb = bgr_frame[:, :, ::-1].copy()  # flip channels + ensure contiguous
        return QImage(
            rgb.data.tobytes(), w, h, w * 3,
            QImage.Format.Format_RGB888,
        )

    def _release(self) -> None:
        """Close the container and release resources."""
        with self._frame_lock:
            self._frame = None
            self._qimage = None
            self._connected = False
            if self._container:
                try:
                    self._container.close()
                except Exception:
                    pass
                self._container = None
            self._stream = None

    def __del__(self) -> None:
        self.stop()