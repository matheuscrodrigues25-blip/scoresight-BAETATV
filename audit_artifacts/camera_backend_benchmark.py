"""Measure a real Windows camera through OpenCV, outside ScoreSight.

This intentionally does not import ScoreSight or contact UNO/Tailscale.  It
records requested/actual properties, read/grab timings, and frame intervals.
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path

import cv2
import psutil


BACKENDS = {
    "any": cv2.CAP_ANY,
    "dshow": cv2.CAP_DSHOW,
    "msmf": cv2.CAP_MSMF,
}


def percentile(values, p):
    if not values:
        return None
    return sorted(values)[min(len(values) - 1, int(len(values) * p))]


def run(device, backend_name, seconds, width, height, fps, fourcc=None):
    backend = BACKENDS[backend_name]
    source = int(device) if isinstance(device, str) and device.isdigit() else device
    cap = cv2.VideoCapture(source, backend)
    result = {"device": device, "backend": backend_name, "opened": bool(cap.isOpened())}
    if not cap.isOpened():
        result["error"] = "open failed"
        return result
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    if fourcc:
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*fourcc))
    cap.set(cv2.CAP_PROP_FPS, fps)
    # Let the driver settle before timing.
    for _ in range(10):
        cap.grab()
    reads = []
    grabs = []
    retrieves = []
    grabs = []
    intervals = []
    sizes = []
    last = None
    frames = 0
    pass_started = time.perf_counter()
    deadline = pass_started + seconds
    cpu_before = psutil.cpu_times_percent(interval=None)
    while time.perf_counter() < deadline:
        t0 = time.perf_counter()
        ok, frame = cap.read()
        t1 = time.perf_counter()
        reads.append((t1 - t0) * 1000)
        if not ok:
            continue
        frames += 1
        sizes.append(list(frame.shape))
        if last is not None:
            intervals.append((t1 - last) * 1000)
        last = t1
    # A separate grab/retrieve pass is deliberately not mixed with the read
    # pass: it measures the same device mode without the convenience wrapper.
    # This is useful for spotting a blocking driver versus Python processing.
    for _ in range(10):
        cap.grab()
    deadline2 = time.perf_counter() + seconds
    while time.perf_counter() < deadline2:
        t0 = time.perf_counter()
        grabbed = cap.grab()
        t1 = time.perf_counter()
        grabs.append((t1 - t0) * 1000)
        if grabbed:
            t2 = time.perf_counter()
            ok, _ = cap.retrieve()
            t3 = time.perf_counter()
            if ok:
                retrieves.append((t3 - t2) * 1000)
    elapsed = deadline - pass_started
    actual = {
        "width": cap.get(cv2.CAP_PROP_FRAME_WIDTH),
        "height": cap.get(cv2.CAP_PROP_FRAME_HEIGHT),
        "fps": cap.get(cv2.CAP_PROP_FPS),
        "buffer_size": cap.get(cv2.CAP_PROP_BUFFERSIZE),
        "fourcc": int(cap.get(cv2.CAP_PROP_FOURCC)),
    }
    cap.release()
    cpu_after = psutil.cpu_times_percent(interval=None)
    result.update(
        {
            "elapsed_s": elapsed,
            "frames": frames,
            "measured_fps": frames / elapsed if elapsed else 0,
            "frame_interval_ms": {
                "mean": statistics.mean(intervals) if intervals else None,
                "p50": percentile(intervals, 0.50),
                "p95": percentile(intervals, 0.95),
                "max": max(intervals) if intervals else None,
            },
            "read_ms": {
                "mean": statistics.mean(reads) if reads else None,
                "p50": percentile(reads, 0.50),
                "p95": percentile(reads, 0.95),
                "max": max(reads) if reads else None,
            },
            "grab_ms": {
                "mean": statistics.mean(grabs) if grabs else None,
                "p50": percentile(grabs, 0.50),
                "p95": percentile(grabs, 0.95),
                "max": max(grabs) if grabs else None,
            },
            "retrieve_ms": {
                "mean": statistics.mean(retrieves) if retrieves else None,
                "p50": percentile(retrieves, 0.50),
                "p95": percentile(retrieves, 0.95),
                "max": max(retrieves) if retrieves else None,
            },
            "actual": {
                **actual,
            },
            "sample_shapes": sorted({tuple(s) for s in sizes}),
            "cpu_snapshot_before": cpu_before._asdict(),
            "cpu_snapshot_after": cpu_after._asdict(),
        }
    )
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--device", default="ACER HD User Facing")
    ap.add_argument("--seconds", type=float, default=10)
    ap.add_argument("--width", type=int, default=640)
    ap.add_argument("--height", type=int, default=480)
    ap.add_argument("--fps", type=float, default=30)
    ap.add_argument("--fourcc", default=None, help="e.g. YUY2 or MJPG")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    rows = [
        run(
            args.device,
            name,
            args.seconds,
            args.width,
            args.height,
            args.fps,
            args.fourcc,
        )
        for name in BACKENDS
    ]
    payload = {
        "opencv": cv2.__version__,
        "requested": vars(args) | {"out": str(args.out)},
        "runs": rows,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    print(json.dumps(payload, indent=2, default=str))


if __name__ == "__main__":
    main()
