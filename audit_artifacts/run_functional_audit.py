#!/usr/bin/env python3
"""Run repeatable local OCR and UNO mock checks over the audit fixture."""

from __future__ import annotations
import json
import statistics
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import cv2
import sys

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))
from tesseract import TextDetector
from uno_output import UNOAPI


def ocr(video, truth, out):
    cap = cv2.VideoCapture(str(video))
    detector = TextDetector(TextDetector.OcrModelIndex.SCOREBOARD_GENERAL)
    boxes = {
        "Home Score": (80, 150, 220, 130),
        "Away Score": (660, 150, 220, 130),
        "Time": (300, 40, 360, 130),
    }
    rows = []
    i = 0
    while i < len(truth):
        ok, frame = cap.read()
        if not ok:
            break
        if i % 10 == 0:
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            got = {}
            for name, (x, y, w, h) in boxes.items():
                got[name] = detector.detect_text(gray[y : y + h, x : x + w])
            expected = truth[i]["expected"]
            rows.append(
                {"frame": i, "expected": {k: expected[k] for k in boxes}, "read": got}
            )
        i += 1
    cap.release()
    metrics = {
        "samples": len(rows),
        "exact": 0,
        "wrong": 0,
        "empty": 0,
        "confusion_1_pipe": 0,
    }
    for r in rows:
        for k, v in r["expected"].items():
            got = r["read"][k].replace("|", "1").strip()
            if not r["read"][k]:
                metrics["empty"] += 1
            elif got == v:
                metrics["exact"] += 1
            else:
                metrics["wrong"] += 1
            if "|" in r["read"][k]:
                metrics["confusion_1_pipe"] += 1
    metrics["accuracy"] = metrics["exact"] / max(
        1, metrics["exact"] + metrics["wrong"] + metrics["empty"]
    )
    (out / "ocr_samples.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    return metrics


class MockUNO:
    def __init__(self):
        self.calls = []
        self.fail_mode = None
        lock = threading.Lock()
        owner = self

        class H(BaseHTTPRequestHandler):
            def do_PUT(self):
                n = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(n)
                with lock:
                    owner.calls.append((time.perf_counter(), body.decode()))
                if owner.fail_mode == "429":
                    self.send_response(429)
                elif owner.fail_mode == "500":
                    self.send_response(500)
                else:
                    self.send_response(200)
                self.send_header(
                    "X-Singular-Ratelimit-Burst-Calls",
                    json.dumps({"limit": 100, "remaining": 90, "reset": 60}),
                )
                self.end_headers()

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def start(self):
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server.server_port}/api"


def uno(out):
    mock = MockUNO()
    mock.start()
    api = UNOAPI(
        mock.url,
        {
            "Home Score": "SetGoalsHome",
            "Away Score": "SetGoalsAway",
            "Time": "SetMatchTime",
            "Shot Clock": "SetShotClock",
        },
    )
    api.start()
    start = time.perf_counter()
    for period in range(4):
        for tick in range(100):
            api.send_uno_command(
                "SetMatchTime", f"{9 - tick // 12}:{59 - tick % 60:02d}"
            )
            api.send_uno_command("SetShotClock", str(24 - tick % 24))
            if tick % 7 == 0:
                api.send_uno_command("SetGoalsHome", str(tick // 7))
    idle = api._worker.wait_idle(30)
    elapsed = time.perf_counter() - start
    calls = list(mock.calls)
    mock.fail_mode = "500"
    api.send_uno_command("SetMatchTime", "0:00")
    failure_idle = api._worker.wait_idle(2)
    api.close()
    mock.close()
    intervals = [b - a for (a, _), (b, _) in zip(calls, calls[1:])]
    result = {
        "idle": idle,
        "calls": len(calls),
        "elapsed_s": elapsed,
        "mean_interval_ms": statistics.mean(intervals) * 1000 if intervals else 0,
        "max_interval_ms": max(intervals) * 1000 if intervals else 0,
        "failure_path_exercised": not failure_idle,
    }
    (out / "uno_calls.json").write_text(json.dumps(calls, indent=2), encoding="utf-8")
    return result


def main():
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--fixture", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    truth = json.loads((a.fixture / "ground_truth.json").read_text())
    result = {
        "ocr": ocr(a.fixture / "basketball_scoreboard.avi", truth, a.out),
        "uno": uno(a.out),
    }
    (a.out / "metrics.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
