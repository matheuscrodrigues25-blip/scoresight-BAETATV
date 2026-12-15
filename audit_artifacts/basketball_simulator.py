#!/usr/bin/env python3
"""Deterministic basketball scoreboard/video generator for functional audits.

The video is time-compressed: every logical game event is represented by a
short run of frames, while the manifest preserves the full four-period game
timeline and all clock interruptions.
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path
import cv2
import numpy as np

W, H, FPS = 960, 540, 12
BOXES = {
    "Home Score": (80, 150, 220, 130),
    "Away Score": (660, 150, 220, 130),
    "Time": (300, 40, 360, 130),
    "Shot Clock": (390, 300, 180, 95),
    "Period": (30, 35, 150, 80),
    "Fouls": (780, 35, 150, 80),
}
SEG = {
    "0": "abcdef",
    "1": "bc",
    "2": "abdeg",
    "3": "abcdg",
    "4": "bcfg",
    "5": "acdfg",
    "6": "acdefg",
    "7": "abc",
    "8": "abcdefg",
    "9": "abcdfg",
    "-": "g",
    " ": "",
}


def led(text: str, scale=1.0) -> np.ndarray:
    out = np.zeros((110, max(80, len(text) * 72), 3), np.uint8)
    out[:] = (8, 8, 8)
    for n, ch in enumerate(text):
        x = 10 + n * 72
        y = 10
        t = max(5, int(8 * scale))
        c = (25, 40, 245)
        segs = {
            "a": (x + 15, y, x + 55, y + t),
            "g": (x + 15, y + 48, x + 55, y + 48 + t),
            "d": (x + 15, y + 96, x + 55, y + 96 + t),
            "f": (x + 8, y + 8, x + 8 + t, y + 42),
            "b": (x + 55, y + 8, x + 55 + t, y + 42),
            "e": (x + 8, y + 56, x + 8 + t, y + 90),
            "c": (x + 55, y + 56, x + 55 + t, y + 90),
        }
        for s in SEG.get(ch, ""):
            cv2.rectangle(out, segs[s][:2], segs[s][2:], c, -1)
    return out


def draw_box(frame, name, value, rng, effect):
    x, y, w, h = BOXES[name]
    cv2.rectangle(frame, (x, y), (x + w, y + h), (20, 20, 20), -1)
    cv2.rectangle(frame, (x, y), (x + w, y + h), (70, 70, 70), 2)
    im = led(value, effect["scale"])
    im = cv2.resize(im, (min(w - 20, im.shape[1]), min(h - 25, im.shape[0])))
    frame[y + 20 : y + 20 + im.shape[0], x + 10 : x + 10 + im.shape[1]] = im


def make_game(seed=209):
    rng = random.Random(seed)
    events = []
    home = away = 0
    for period in range(1, 5):
        remaining = 600.0
        for tick in range(80):
            remaining = max(0, remaining - rng.choice([3, 5, 7, 10]))
            if tick % 5 == 0:
                points = rng.choice([1, 2, 3])
                (home if rng.random() < 0.5 else away)
                if rng.random() < 0.5:
                    home += points
                else:
                    away += points
            events.append(
                {
                    "period": period,
                    "home": home,
                    "away": away,
                    "time": f"{int(remaining) // 60}:{int(remaining) % 60:02d}",
                    "shot_clock": 24,
                    "fouls": (tick // 13) % 5,
                    "event": "score" if tick % 5 == 0 else "tick",
                }
            )
            if sum(e.get("pause", False) for e in events) < 320 or rng.random() < 0.7:
                events.append({**events[-1], "event": "pause", "pause": True})
        events.append(
            {
                "period": period,
                "home": home,
                "away": away,
                "time": "0:00",
                "shot_clock": 24,
                "fouls": 0,
                "event": "period_end",
            }
        )
    return events


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    events = make_game()
    rng = random.Random(42)
    writer = cv2.VideoWriter(
        str(args.out / "basketball_scoreboard.avi"),
        cv2.VideoWriter_fourcc(*"MJPG"),
        FPS,
        (W, H),
    )
    manifest = []
    try:
        for i, state in enumerate(events):
            frame = np.full((H, W, 3), 12, np.uint8)
            effect = {"scale": rng.choice([0.8, 1.0, 1.15])}
            for name, val in [
                ("Home Score", str(state["home"])),
                ("Away Score", str(state["away"])),
                ("Time", state["time"]),
                ("Shot Clock", str(state["shot_clock"])),
                ("Period", str(state["period"])),
                ("Fouls", str(state["fouls"])),
            ]:
                draw_box(frame, name, val, rng, effect)
            if i % 37 == 0:
                frame = cv2.GaussianBlur(frame, (7, 7), 0)
            if i % 53 == 0:
                frame = np.clip(frame.astype(np.float32) * 0.45, 0, 255).astype(
                    np.uint8
                )
            if i % 71 == 0:
                frame[:] = 0
            writer.write(frame)
            manifest.append(
                {
                    "frame": i,
                    **state,
                    "expected": {
                        k: str(v)
                        for k, v in {
                            "Home Score": state["home"],
                            "Away Score": state["away"],
                            "Time": state["time"],
                            "Shot Clock": state["shot_clock"],
                            "Period": state["period"],
                            "Fouls": state["fouls"],
                        }.items()
                    },
                }
            )
    finally:
        writer.release()
    (args.out / "ground_truth.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "video": str(args.out / "basketball_scoreboard.avi"),
                "frames": len(manifest),
                "periods": 4,
                "pause_events": sum(e.get("pause", False) for e in manifest),
                "score_events": sum(e["event"] == "score" for e in manifest),
            }
        )
    )


if __name__ == "__main__":
    main()
