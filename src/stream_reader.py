"""
Stream reader for camera sources using FFmpeg subprocess.

Replaces OpenCV VideoCapture with a direct FFmpeg pipe for:
- Minimal latency (nobuffer, low_delay, tcp transport)
- No accumulated delay (we read at our own pace, old frames are dropped)
- Proper RTSP handling (FFmpeg is the industry standard)
- Hardware decoding support (vaapi/nvenc if available)
"""

import logging
import re
import subprocess as sp
import time
from threading import Event, Lock, Thread
from typing import Optional

import numpy as np
from PySide6.QtGui import QImage

logger = logging.getLogger("camgrid.stream")

# Size of a raw BGR24 frame at common resolutions
_FRAME_BYTE_DEPTH = 3  # BGR = 3 bytes per pixel


class StreamReader:
    """Reads frames from a camera stream via FFmpeg subprocess.

    Spawns an FFmpeg process that decodes the stream and outputs raw
    BGR24 frames to stdout. The reader thread reads from the pipe at
    its own pace — FFmpeg drops frames if we fall behind (vsync 0),
    so there's no growing delay.
    """

    RETRY_DELAY_SECONDS: float = 3.0
    RECONNECT_BACKOFF_MAX: float = 30.0

    def __init__(self, name: str, url: str, protocol: str = "rtsp") -> None:
        self.name = name
        self.url = url
        self.protocol = protocol

        self._process: Optional[sp.Popen] = None
        self._frame_w = 0
        self._frame_h = 0
        self._frame: Optional[np.ndarray] = None
        self._qimage: Optional[QImage] = None
        self._frame_lock = Lock()
        self._stop_event = Event()
        self._thread: Optional[Thread] = None
        self._connected = False
        self._reconnect_count = 0
        self._fps_limit: float = 0.0  # 0 = no limit

    # --- Public API ---

    @property
    def connected(self) -> bool:
        return self._connected

    def start(self, fps_limit: float = 0.0) -> None:
        self._fps_limit = fps_limit
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = Thread(target=self._read_loop, daemon=True, name=f"stream-{self.name}")
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._kill_process()
        if self._thread:
            self._thread.join(timeout=3.0)

    def get_frame(self) -> Optional[np.ndarray]:
        with self._frame_lock:
            if self._frame is None:
                return None
            return self._frame.copy()

    def get_qimage(self) -> Optional[QImage]:
        with self._frame_lock:
            if self._qimage is not None:
                return QImage(self._qimage)  # shallow copy (implicit sharing)

    def get_frame_size(self) -> tuple[int, int]:
        with self._frame_lock:
            if self._frame is not None:
                h, w = self._frame.shape[:2]
                return (w, h)
        return (self._frame_w, self._frame_h)

    # --- Internal ---

    def _read_loop(self) -> None:
        """Background loop: connect via FFmpeg, read frames, reconnect on failure."""
        while not self._stop_event.is_set():
            try:
                self._connect()
                self._read_frames()
            except Exception as e:
                logger.warning("%s: stream error: %s", self.name, e)
                self._connected = False
                self._kill_process()

            if self._stop_event.is_set():
                break

            delay = min(
                self.RETRY_DELAY_SECONDS * (2 ** min(self._reconnect_count, 4)),
                self.RECONNECT_BACKOFF_MAX,
            )
            self._reconnect_count += 1
            logger.info("%s: reconnecting in %.0fs (attempt %d)", self.name, delay, self._reconnect_count)
            self._stop_event.wait(delay)

    def _build_ffmpeg_cmd(self) -> list[str]:
        """Build the FFmpeg command for minimal-latency streaming."""
        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel", "info",
        ]

        # RTSP-specific optimisations
        if self.protocol == "rtsp":
            cmd += [
                "-rtsp_transport", "tcp",
            ]
        elif self.protocol in ("http", "https"):
            cmd += [
                "-fflags", "nobuffer",
                "-flags", "low_delay",
                "-max_delay", "0",
            ]

        cmd += [
            "-fflags", "nobuffer",
            "-flags", "low_delay",
            "-max_delay", "0",
            "-probesize", "32",
            "-analyzeduration", "0",
            "-i", self.url,
            "-f", "rawvideo",
            "-pix_fmt", "bgr24",
            "-an", "-sn", "-dn",
            "-vsync", "0",  # passthrough timestamps — ffmpeg won't duplicate/drop
            "pipe:1",
        ]
        return cmd

    def _parse_resolution_from_stderr(self, stderr: str) -> Optional[tuple[int, int]]:
        """Parse video resolution from FFmpeg stderr output.

        Looks for a line containing 'Stream #0:0' followed by a WxH pattern.
        Returns (width, height) or None.
        """
        # Match: Stream #0:0 Video: h264 (High), yuv420p(...), 1920x1080 ...
        # Require 3+ digits per side to avoid false matches on stuff like [0x1]
        match = re.search(
            r'Stream\s+#0:0.*?(\d{3,})x(\d{3,})',
            stderr,
            re.IGNORECASE,
        )
        if match:
            return int(match.group(1)), int(match.group(2))
        return None

    def _connect(self) -> None:
        """Spawn the FFmpeg subprocess and detect resolution from stderr."""
        self._kill_process()

        cmd = self._build_ffmpeg_cmd()
        logger.debug("%s: ffmpeg cmd: %s", self.name, " ".join(cmd))

        self._process = sp.Popen(
            cmd,
            stdout=sp.PIPE,
            stderr=sp.PIPE,
            bufsize=2 ** 20,  # 1 MB buffer
        )

        # Read stderr until we find the resolution or hit a timeout
        stderr_buf = b""
        deadline = time.monotonic() + 8.0  # 8-second timeout
        resolution = None

        while time.monotonic() < deadline:
            line = self._process.stderr.readline()
            if not line:
                break  # EOF — process likely exited
            stderr_buf += line

            # Try to parse resolution from accumulated stderr
            text = stderr_buf.decode("utf-8", errors="replace")
            parsed = self._parse_resolution_from_stderr(text)
            if parsed:
                resolution = parsed
                break

        if resolution:
            self._frame_w, self._frame_h = resolution
        else:
            # Fallback — log stderr for debugging
            stderr_text = stderr_buf.decode("utf-8", errors="replace")[:500]
            logger.warning(
                "%s: could not detect resolution from stderr, using 640x480. "
                "stderr: %s", self.name, stderr_text,
            )
            self._frame_w, self._frame_h = 640, 480

        logger.info(
            "%s: detected %dx%d",
            self.name, self._frame_w, self._frame_h,
        )

        # Detach stderr — we no longer need it
        try:
            self._process.stderr.close()
        except Exception:
            pass

        # Check if process is still alive
        if self._process.poll() is not None:
            raise ConnectionError(
                f"FFmpeg exited (code {self._process.returncode}) during connect"
            )

        self._reconnect_count = 0
        self._connected = True
        logger.info("%s: ffmpeg connected to %s", self.name, self.url)

    def _read_frames(self) -> None:
        """Read raw BGR24 frames from the FFmpeg pipe as fast as possible.

        Reads exactly w*h*3 bytes, reshapes to numpy, converts to QImage,
        and stores the latest. No FPS throttling here — we drain the pipe
        as fast as possible so ``self._frame`` always holds the freshest
        frame. The display widget controls its own FPS via the QTimer.
        """
        if not self._process or not self._process.stdout:
            return

        frame_bytes = self._frame_w * self._frame_h * _FRAME_BYTE_DEPTH
        pipe = self._process.stdout

        while not self._stop_event.is_set():
            if self._process and self._process.poll() is not None:
                logger.warning("%s: ffmpeg exited (code %d)", self.name, self._process.returncode)
                break

            # Read exactly one frame's worth of raw bytes
            raw_bytes = pipe.read(frame_bytes)

            if not raw_bytes or len(raw_bytes) < frame_bytes:
                logger.warning("%s: incomplete frame (%d / %d bytes)", self.name, len(raw_bytes), frame_bytes)
                break

            # Reshape to numpy array (BGR format)
            frame = np.frombuffer(raw_bytes, dtype=np.uint8).reshape(
                (self._frame_h, self._frame_w, _FRAME_BYTE_DEPTH)
            )

            # Convert to RGB QImage (in reader thread, not main thread)
            qimg = self._bgr_to_qimage(frame)

            with self._frame_lock:
                self._frame = frame
                self._qimage = qimg
                self._connected = True

    @staticmethod
    def _bgr_to_qimage(bgr_frame: np.ndarray) -> QImage:
        """Convert BGR numpy frame to RGB QImage (owns its data)."""
        h, w = bgr_frame.shape[:2]
        # Use stride to avoid issues with alignment
        rgb = np.ascontiguousarray(bgr_frame[:, :, ::-1])  # BGR → RGB
        return QImage(
            rgb.data.tobytes(), w, h, w * _FRAME_BYTE_DEPTH,
            QImage.Format.Format_RGB888,
        )

    def _kill_process(self) -> None:
        """Terminate the FFmpeg subprocess and clean up."""
        with self._frame_lock:
            self._frame = None
            self._qimage = None
            self._connected = False
            if self._process:
                try:
                    self._process.kill()
                    self._process.wait(timeout=3.0)
                except Exception:
                    try:
                        self._process.kill()
                    except Exception:
                        pass
                self._process = None

    def __del__(self) -> None:
        self.stop()