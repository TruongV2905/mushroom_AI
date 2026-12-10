"""Continuous RTSP/OpenCV camera grabber with auto-reconnect and freshness validation."""

from __future__ import annotations

import logging
import os
import time
from abc import ABC, abstractmethod
from io import BytesIO
from threading import Event, Lock, Thread

import cv2
import numpy as np
from PIL import Image, ImageDraw

logger = logging.getLogger(__name__)


class CameraStreamError(RuntimeError):
    """Raised when camera stream is offline, stale, or JPEG encoding fails."""


class CameraStream(ABC):
    """Abstract camera interface for Capture Service."""

    @abstractmethod
    def start(self) -> None:
        """Start reading camera frames."""

    @abstractmethod
    def is_ready(self) -> bool:
        """Return True if a fresh frame is available."""

    @abstractmethod
    def grab_jpeg(self, label: str = "") -> bytes:
        """Grab the latest fresh frame and encode it as JPEG bytes."""

    @abstractmethod
    def stop(self) -> None:
        """Stop reading and release camera resources."""


class RtspOpenCVCamera(CameraStream):
    """Keeps Tapo C222 RTSP (or local USB camera) open in background with auto-reconnect."""

    def __init__(
        self,
        source: str,
        jpeg_quality: int = 92,
        rtsp_transport: str = "tcp",
        max_frame_age_seconds: float = 3.0,
        reconnect_delay_seconds: float = 1.0,
    ) -> None:
        self.source = source
        self.jpeg_quality = jpeg_quality
        self.rtsp_transport = rtsp_transport
        self.max_frame_age_seconds = max_frame_age_seconds
        self.reconnect_delay_seconds = reconnect_delay_seconds

        self._lock = Lock()
        self._has_frame = Event()
        self._stop = Event()
        self._latest_frame: np.ndarray | None = None
        self._last_frame_at: float = 0.0
        self._last_error: str | None = "Camera stream not initialized yet"
        self._thread: Thread | None = None

    def _open_capture(self) -> cv2.VideoCapture | None:
        if self.source.lower().startswith("rtsp://") and self.rtsp_transport:
            os.environ.setdefault(
                "OPENCV_FFMPEG_CAPTURE_OPTIONS",
                f"rtsp_transport;{self.rtsp_transport}",
            )
        parsed_source: int | str = int(self.source) if self.source.isdigit() else self.source
        cap = cv2.VideoCapture(parsed_source)
        if not cap.isOpened():
            cap.release()
            return None
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return cap

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = Thread(
            target=self._run_loop,
            name="capture-svc-rtsp-reader",
            daemon=True,
        )
        self._thread.start()
        # Give initial stream connection a brief window to receive its first frame.
        self._has_frame.wait(timeout=3.0)

    def _run_loop(self) -> None:
        cap: cv2.VideoCapture | None = None
        consecutive_failures = 0
        try:
            while not self._stop.is_set():
                if cap is None:
                    cap = self._open_capture()
                    if cap is None:
                        with self._lock:
                            self._last_error = f"Unable to open camera source '{self.source}'"
                        self._stop.wait(timeout=self.reconnect_delay_seconds)
                        continue
                    consecutive_failures = 0
                    logger.info("Capture Service connected to camera source: %s", self.source)

                ok, frame = cap.read()
                if ok and frame is not None:
                    consecutive_failures = 0
                    with self._lock:
                        self._latest_frame = frame
                        self._last_frame_at = time.monotonic()
                        self._last_error = None
                    self._has_frame.set()
                else:
                    consecutive_failures += 1
                    if consecutive_failures >= 15:
                        logger.warning(
                            "Camera stream '%s' stalled; reconnecting...",
                            self.source,
                        )
                        with self._lock:
                            self._last_error = f"Camera stream stalled on '{self.source}'"
                        cap.release()
                        cap = None
                        self._stop.wait(timeout=self.reconnect_delay_seconds)
                    else:
                        time.sleep(0.02)
        finally:
            if cap is not None:
                cap.release()

    def is_ready(self) -> bool:
        with self._lock:
            if self._latest_frame is None:
                return False
            return (time.monotonic() - self._last_frame_at) <= self.max_frame_age_seconds

    def grab_jpeg(self, label: str = "") -> bytes:
        if not self._has_frame.wait(timeout=2.0):
            with self._lock:
                reason = self._last_error or f"Timed out waiting for frame from '{self.source}'"
            raise CameraStreamError(reason)

        with self._lock:
            frame = None if self._latest_frame is None else self._latest_frame.copy()
            age = time.monotonic() - self._last_frame_at
            err = self._last_error

        if frame is None:
            raise CameraStreamError(err or "No frame available")
        if age > self.max_frame_age_seconds:
            raise CameraStreamError(
                f"Latest camera frame is stale ({age:.1f}s old); {err or 'stream disconnected'}"
            )

        encoded_ok, buffer = cv2.imencode(
            ".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), self.jpeg_quality]
        )
        if not encoded_ok:
            raise CameraStreamError("Failed to encode frame to JPEG")
        return buffer.tobytes()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        with self._lock:
            self._latest_frame = None
        self._has_frame.clear()


class DryRunCaptureCamera(CameraStream):
    """Generates lightweight JPEG test frames when CAPTURE_DRY_RUN=true."""

    def __init__(self, width: int = 640, height: int = 480) -> None:
        self.width = width
        self.height = height
        self._started = False
        self._counter = 0

    def start(self) -> None:
        self._started = True

    def is_ready(self) -> bool:
        return self._started

    def grab_jpeg(self, label: str = "") -> bytes:
        if not self._started:
            raise CameraStreamError("Dry-run camera has not started")
        self._counter += 1
        img = Image.new("RGB", (self.width, self.height), color=(36, 72, 48))
        draw = ImageDraw.Draw(img)
        draw.text((24, 24), label or f"CAPTURE SERVICE DRY-RUN #{self._counter}", fill=(245, 245, 245))
        buf = BytesIO()
        img.save(buf, format="JPEG", quality=88)
        return buf.getvalue()

    def stop(self) -> None:
        self._started = False
