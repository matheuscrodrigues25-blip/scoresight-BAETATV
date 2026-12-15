"""Optional primary video + fresh phone image in one fixed OCR canvas."""

import time

import cv2
import numpy as np

from base_video_capture import BaseVideoCapture

PANEL_WIDTH = 1280
PANEL_HEIGHT = 720
PHONE_MAX_AGE = 0.8


def fit_panel(frame, width=PANEL_WIDTH, height=PANEL_HEIGHT):
    panel = np.zeros((height, width, 3), dtype=np.uint8)
    if frame is None or not frame.size:
        return panel
    if frame.ndim == 2:
        frame = cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
    elif frame.shape[2] == 4:
        frame = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)
    h, w = frame.shape[:2]
    scale = min(width / w, height / h)
    size = (max(1, round(w * scale)), max(1, round(h * scale)))
    resized = cv2.resize(
        frame, size, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR
    )
    x, y = (width - size[0]) // 2, (height - size[1]) // 2
    panel[y : y + size[1], x : x + size[0]] = resized
    return panel


class DualPhoneCapture(BaseVideoCapture):
    """Primary capture owns pacing; secondary never blocks or repeats stale data.

    The right panel goes black if the phone is disconnected. This avoids
    publishing a frozen shot clock with a new primary frame's timestamp.
    """

    def __init__(self, primary, phone_feed, clock=time.monotonic):
        super().__init__("primary+phone")
        self.primary = primary
        self.phone_feed = phone_feed
        self.clock = clock
        self._seq = None
        self._phone_frame = None

    @property
    def backend(self):
        return getattr(self.primary, "backend", None)

    @property
    def last_read_lock_wait_ms(self):
        return getattr(self.primary, "last_read_lock_wait_ms", 0.0)

    @property
    def fourcc(self):
        return getattr(self.primary, "fourcc", None)

    def isOpened(self):
        return self.primary.isOpened()

    def read(self):
        ok, primary = self.primary.read()
        if not ok or primary is None or not primary.size:
            return False, None
        seq, jpeg, received = self.phone_feed.snapshot()
        if (
            received is None
            or jpeg is None
            or not 0 <= self.clock() - received <= PHONE_MAX_AGE
        ):
            self._phone_frame = None
            self._seq = None
        elif seq != self._seq:
            self._seq = seq
            self._phone_frame = cv2.imdecode(
                np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR
            )
        return True, np.concatenate(
            (fit_panel(primary), fit_panel(self._phone_frame)), axis=1
        )

    def release(self):
        self._phone_frame = None
        self.primary.release()

    def set(self, propId, value):
        return self.primary.set(propId, value)

    def get(self, propId):
        if propId == cv2.CAP_PROP_FRAME_WIDTH:
            return float(PANEL_WIDTH * 2)
        if propId == cv2.CAP_PROP_FRAME_HEIGHT:
            return float(PANEL_HEIGHT)
        return self.primary.get(propId)

    def metrics(self):
        metrics = getattr(self.primary, "metrics", None)
        return metrics() if metrics is not None else None
