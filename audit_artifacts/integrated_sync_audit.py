"""Integrated local sync audit: BasketballSync + UNOAPI queue + HTTP mock.

The simulated game clocks are independent. The HTTP server is localhost only;
no UNO or Tailscale endpoint is contacted.
"""

from __future__ import annotations

import json
import math
import os
import statistics
import sys
import threading
import time
from collections import defaultdict
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

import uno_output


@dataclass
class MockState:
    period: int = 1
    game: float = 0.0  # elapsed seconds, as UNO's value field represents
    shot: float = 0.0
    running: bool = False
    shot_running: bool = False
    puts: int = 0
    gets: int = 0
    patches: int = 0
    failures: int = 0
    latencies_ms: list[float] | None = None
    updated_at: float = 0.0

    def __post_init__(self):
        self.latencies_ms = []
        self.lock = threading.Lock()
        self.updated_at = time.monotonic()

    def advance(self, now):
        elapsed = max(0.0, now - self.updated_at)
        if self.running:
            self.game = min(600.0, self.game + elapsed)
        if self.shot_running:
            self.shot = min(24.0, self.shot + elapsed)
        self.updated_at = now


def handler_for(state: MockState):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            return

        def reply(self, body, status=200):
            raw = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            started = time.perf_counter()
            with state.lock:
                state.advance(time.monotonic())
                state.gets += 1
                game_display = max(0, math.ceil(600.0 - state.game))
                shot_display = max(0, math.ceil(24.0 - state.shot))
                body = [
                    {
                        "subCompositionName": "Content",
                        "payload": {
                            "GameState": f"q{state.period}",
                            "ClockSource": "clock",
                            "MatchTimeMinutes": game_display // 60,
                            "MatchTimeSeconds": game_display % 60,
                            "ShotTimeSeconds": shot_display,
                            "MatchTime": {
                                "UTC": int(time.time() * 1000),
                                "isRunning": state.running,
                                "value": int(state.game * 1000),
                            },
                            "ShotTime": {
                                "UTC": int(time.time() * 1000),
                                "isRunning": state.shot_running,
                                "value": int(state.shot * 1000),
                            },
                        },
                    }
                ]
            self.reply(body)
            state.latencies_ms.append((time.perf_counter() - started) * 1000)

        def do_PATCH(self):
            n = int(self.headers.get("Content-Length", 0))
            patch = json.loads(self.rfile.read(n) or b"{}")
            with state.lock:
                state.patches += 1
                for item in patch if isinstance(patch, list) else []:
                    payload = item.get("payload", {})
                    if "MatchTime" in payload:
                        motion = payload["MatchTime"]
                        state.game = max(0.0, float(motion.get("value", 0)) / 1000)
                        state.running = bool(motion.get("isRunning", False))
                    if "ShotTime" in payload:
                        motion = payload["ShotTime"]
                        state.shot = max(0.0, float(motion.get("value", 0)) / 1000)
                        state.shot_running = bool(motion.get("isRunning", False))
                    if "GameState" in payload:
                        state.period = int(str(payload["GameState"]).removeprefix("q"))
                state.updated_at = time.monotonic()
            self.reply({"result": "ok", "patch": patch})

        def do_PUT(self):
            n = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(n) or b"{}")
            with state.lock:
                state.advance(time.monotonic())
                state.puts += 1
                command = payload.get("command")
                value = payload.get("value")
                if command == "SetPeriod":
                    state.period = int(str(value).removeprefix("q"))
                    state.game = 0.0
                    state.shot = 0.0
                    state.running = state.shot_running = False
                elif command == "StartGameClock":
                    state.running = True
                    state.shot_running = True
                elif command == "StopGameClock":
                    state.running = state.shot_running = False
                elif command == "StartShotClock":
                    state.shot_running = True
                elif command in ("StopShotClock",):
                    state.shot_running = False
                elif command == "ResetShotClockFull":
                    state.shot = 0.0
                elif command == "ResetShotClockReduced":
                    state.shot = 10.0
            self.reply({"result": "ok"})

    return Handler


def stats(values):
    values = sorted(values)
    if not values:
        return {"count": 0}
    return {
        "count": len(values),
        "mean": statistics.mean(values),
        "median": statistics.median(values),
        "p95": values[min(len(values) - 1, math.ceil(len(values) * 0.95) - 1)],
        "p99": values[min(len(values) - 1, math.ceil(len(values) * 0.99) - 1)],
        "max": max(values),
    }


def run(rate, direct, period_seconds=600.0):
    state = MockState()
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(state))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    original_fetch = uno_output.fetch_data
    original_subscribe = uno_output.subscribe_to_data
    uno_output.fetch_data = lambda *_args: False
    uno_output.subscribe_to_data = lambda *_args: None
    os.environ["SCORESIGHT_ALLOW_UNO_HTTP_MOCK"] = "1"
    api = uno_output.UNOAPI(f"http://127.0.0.1:{server.server_port}/api", {})
    api.set_basketball(True)
    api.set_basketball_direct_clock(direct)
    api.start()
    good = uno_output.TextDetectionTargetWithResult.ResultState.Success
    api_state = SimpleNamespace(
        sport="basketball",
        roles={"period": "Period", "clock": "Clock", "shot_clock": "Shot"},
        period=1,
        clock_running=False,
        home=0,
        away=0,
        home_fouls=0,
        away_fouls=0,
    )
    phase_values = defaultdict(list)
    source_main = 600.0
    source_shot = 24.0
    phase = "normal"
    recovery_at = None
    was_lost = False
    recoveries = []
    drift = []
    for period in range(1, 5):
        source_main, source_shot = 600.0, 24.0
        for i in range(int(period_seconds * rate)):
            signal_lost = period == 2 and 5 <= (i / rate) < 9
            transition = i == 0
            if transition:
                phase = "transition"
                recovery_at = None
                was_lost = False
                with state.lock:
                    # The independent UNO clock starts the new period; the
                    # production SetPeriod command must then converge to it.
                    state.period = period
                    state.game = 0.0
                    state.shot = 0.0
                    state.running = state.shot_running = False
                    state.updated_at = time.monotonic()
            elif signal_lost:
                phase = "loss"
            elif recovery_at is not None and i / rate - recovery_at < 2:
                phase = "recovery"
            else:
                phase = "normal"
            if not signal_lost:
                source_main = max(0.0, source_main - 1 / rate)
                source_shot = max(0.0, source_shot - 1 / rate)
            if i and i % int(12 * rate) == 0:
                source_shot = 14.0 if (i // int(12 * rate)) % 2 else 24.0
            now = i / rate
            if signal_lost:
                was_lost = True
                recovery_at = None
            elif recovery_at is None and was_lost:
                recovery_at = now
                was_lost = False
            api_state.period = period
            api_state.clock_running = not signal_lost
            readings = (
                [
                    SimpleNamespace(
                        name="Period", result=str(period), result_state=good
                    ),
                    SimpleNamespace(
                        name="Clock",
                        result=f"{int(source_main) // 60}:{int(source_main) % 60:02d}",
                        result_state=good,
                    ),
                    SimpleNamespace(
                        name="Shot", result=str(int(source_shot)), result_state=good
                    ),
                ]
                if not signal_lost
                else []
            )
            api.update_basketball(api_state, readings, readings)
            api._worker.wait_idle(2)
            with state.lock:
                state.advance(time.monotonic())
                server_remaining = 600.0 - state.game
            value = abs(server_remaining - source_main)
            drift.append(value)
            phase_values[phase].append(value)
            if (
                value > 0
                and recovery_at is not None
                and phase == "recovery"
                and value < 0.5
            ):
                recoveries.append(now - recovery_at)
            time.sleep(1 / rate)
        # Ensure period boundary command is processed before next period.
        api._worker.wait_idle(5)
    api._worker.wait_idle(20)
    result = {
        "ocr_rate": rate,
        "direct_clock": direct,
        "divergence_all": stats(drift),
        "divergence_by_phase": {
            key: stats(value) for key, value in phase_values.items()
        },
        "recovery_seconds": stats(recoveries),
        "api": {
            "puts": state.puts,
            "gets": state.gets,
            "patches": state.patches,
            "total": state.puts + state.gets + state.patches,
            "per_virtual_minute": (state.puts + state.gets + state.patches) / 40,
        },
        "http_handler_ms": stats(state.latencies_ms),
        "queue_idle": api._worker.wait_idle(5),
        "scope": "real BasketballSync + UNOAPI queue + localhost HTTP mock; independent virtual clocks",
    }
    api.close()
    server.shutdown()
    server.server_close()
    uno_output.fetch_data = original_fetch
    uno_output.subscribe_to_data = original_subscribe
    os.environ.pop("SCORESIGHT_ALLOW_UNO_HTTP_MOCK", None)
    return result


def main():
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--period-seconds", type=float, default=600.0)
    ap.add_argument("--rates", type=float, nargs="+", default=(5.4, 9.1, 15.0))
    args = ap.parse_args()
    results = [
        run(rate, direct, args.period_seconds)
        for rate in args.rates
        for direct in (False, True)
    ]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
