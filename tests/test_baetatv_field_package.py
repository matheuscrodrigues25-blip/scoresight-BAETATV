"""Focused regression tests for the optional field setup."""

from unittest.mock import Mock

import cv2
import numpy as np

from dual_phone_capture import DualPhoneCapture, PANEL_HEIGHT, PANEL_WIDTH
from phone_camera import PhoneFeed, tailscale_camera_origin
from ppocr_engine import class_groups, hybrid_numeric_retry


def test_dual_capture_independent_phone_loss_and_recovery():
    clock = [100.0]
    feed = PhoneFeed(clock=lambda: clock[0])
    primary = Mock()
    primary.read.return_value = (
        True,
        np.full((90, 160, 3), 120, dtype=np.uint8),
    )
    capture = DualPhoneCapture(primary, feed, clock=lambda: clock[0])
    ok, frame = capture.read()
    assert ok
    assert frame.shape == (PANEL_HEIGHT, PANEL_WIDTH * 2, 3)
    assert frame[:, :PANEL_WIDTH].mean() > 100
    assert not frame[:, PANEL_WIDTH:].any()
    _, encoded = cv2.imencode(".jpg", np.full((90, 160, 3), 200, dtype=np.uint8))
    feed.push("test", encoded.tobytes())
    ok, frame = capture.read()
    assert ok and frame[:, PANEL_WIDTH:].mean() > 190
    clock[0] += 0.9
    ok, frame = capture.read()
    assert ok and not frame[:, PANEL_WIDTH:].any()
    assert frame[:, :PANEL_WIDTH].mean() > 100
    feed.push("test", encoded.tobytes())
    assert capture.read()[1][:, PANEL_WIDTH:].mean() > 190
    primary.read.return_value = (False, None)
    assert capture.read() == (False, None)
    capture.release()
    primary.release.assert_called_once()


def test_led_one_only_numeric():
    chars = ["", "1", "|", "4", "A"]
    numeric = class_groups(chars, "0123456789", led_one=True)
    assert numeric.labels == ["", "1", "4"]
    assert numeric.reduce(np.array([[0.1, 0.2, 0.4, 0.3, 0]]))[0, 1] > 0.59
    text = class_groups(chars, "1|4A", led_one=True)
    assert "|" in text.labels


def test_hybrid_rechecks_only_one_and_preserves_other_text():
    accurate = Mock()
    accurate.ready = True
    accurate.recognize.return_value = [("41", 0.95)]
    reads = [("4", 0.6), ("7", 0.8), ("TEAM", 0.7), ("24", 0.99)]
    crops = [object() for _ in reads]
    allowed = ["0123456789", "0123456789", "TEAM", "0123456789"]
    actual, cursor = hybrid_numeric_retry(reads, crops, allowed, accurate, 0, True)
    assert actual == [("41", 0.95), None, reads[2], reads[3]]
    assert cursor == 1
    accurate.recognize.assert_called_once_with([crops[0]], [allowed[0]])
    accurate.recognize.reset_mock()
    actual, cursor = hybrid_numeric_retry(reads, crops, allowed, accurate, cursor, True)
    assert actual[0] is None and actual[1] == ("41", 0.95)
    accurate.recognize.assert_called_once_with([crops[1]], [allowed[1]])


def test_hybrid_never_publishes_uncertain_read_when_no_budget():
    accurate = Mock()
    accurate.ready = True
    actual, _ = hybrid_numeric_retry(
        [("4", 0.8)], [object()], ["0123456789"], accurate, 0, False
    )
    assert actual == [None]
    accurate.recognize.assert_not_called()


def test_private_tailscale_origin(monkeypatch):
    for address in (
        "http://host.tail.ts.net",
        "https://host.example.com",
        "https://host.tail.ts.net/camera",
        "https://user@host.tail.ts.net",
    ):
        monkeypatch.setenv("SCORESIGHT_PHONE_TAILSCALE_URL", address)
        assert tailscale_camera_origin() is None
    monkeypatch.setenv(
        "SCORESIGHT_PHONE_TAILSCALE_URL", "https://host.tail.ts.net:8443"
    )
    assert tailscale_camera_origin() == "https://host.tail.ts.net:8443"
