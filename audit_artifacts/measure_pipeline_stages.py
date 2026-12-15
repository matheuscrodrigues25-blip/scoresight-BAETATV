"""Isolated timing probe for physical capture and PP-OCR inference.

It never imports UNOAPI and never sends network commands. The model path is
passed explicitly so the probe can use the portable bundle without changing it.
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort


def dist(values):
    values = sorted(values)
    return {
        "mean_ms": statistics.mean(values),
        "p50_ms": values[len(values) // 2],
        "p95_ms": values[min(len(values) - 1, int(len(values) * 0.95))],
        "max_ms": values[-1],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", type=Path, required=True)
    ap.add_argument("--device", default="2")
    ap.add_argument("--threads", type=int, default=2)
    ap.add_argument("--runs", type=int, default=30)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    source = int(a.device) if a.device.isdigit() else a.device
    cap = cv2.VideoCapture(source, cv2.CAP_DSHOW)
    capture = []
    ok, frame = False, None
    if cap.isOpened():
        for _ in range(10):
            cap.grab()
        for _ in range(a.runs):
            t0 = time.perf_counter()
            ok, frame = cap.read()
            capture.append((time.perf_counter() - t0) * 1000)
            if not ok:
                break
    cap.release()
    if not ok or frame is None:
        raise RuntimeError("capture did not produce a frame")

    options = ort.SessionOptions()
    options.intra_op_num_threads = a.threads
    options.inter_op_num_threads = 1
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    session = ort.InferenceSession(
        str(a.model), options, providers=["CPUExecutionProvider"]
    )
    inp = session.get_inputs()[0]
    shape = [1, 3, 48, 320]
    warm = np.zeros(shape, dtype=np.float32)
    session.run(None, {inp.name: warm})
    ocr = []
    for _ in range(a.runs):
        t0 = time.perf_counter()
        session.run(None, {inp.name: warm})
        ocr.append((time.perf_counter() - t0) * 1000)
    result = {
        "device": a.device,
        "backend": "DirectShow",
        "frame_shape": list(frame.shape),
        "onnxruntime": ort.__version__,
        "providers_available": ort.get_available_providers(),
        "providers_used": session.get_providers(),
        "capture_read": dist(capture),
        "ocr_model": str(a.model),
        "ocr_input_shape": shape,
        "ocr_inference_cpu": dist(ocr),
        "scope": "physical OBS capture plus isolated model inference; no UNO",
    }
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
