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
from collections import defaultdict, deque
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
    patch_events: list[dict] | None = None
    updated_at: float = 0.0

    def __post_init__(self):
        self.latencies_ms = []
        self.patch_events = []
        self.lock = threading.Lock()
        self.updated_at = time.monotonic()
        self.source_snapshot = None
        self.http_events = []

    def record_http(self, method, command=None):
        self.http_events.append(
            {
                "at": time.monotonic(),
                "method": method,
                "command": command,
                "period": self.period,
            }
        )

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
                state.record_http("GET")
                body = [
                    {
                        "subCompositionName": "Content",
                        "payload": {
                            "GameState": f"q{state.period}",
                            "ClockSource": "clock",
                            # Reset targets are independent of the current reading.
                            "MatchTimeMinutes": 10,
                            "MatchTimeSeconds": 0,
                            "QuarterDuration": 600,
                            "ShotTimeSeconds": 24,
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
                # Keep the other clock advancing even when only one is patched.
                now = time.monotonic()
                state.advance(now)
                source = state.source_snapshot
                reference = None
                if source is not None and source["period"] == state.period:
                    age = now - source["captured"] if source["running"] else 0.0
                    reference = {
                        "main_remaining": max(0.0, source["main"] - age),
                        "shot_remaining": max(0.0, source["shot"] - age),
                    }
                state.patches += 1
                state.record_http("PATCH")
                before = {
                    "period": state.period,
                    "game_elapsed": state.game,
                    "shot_elapsed": state.shot,
                    "game_running": state.running,
                    "shot_running": state.shot_running,
                }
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
                state.patch_events.append(
                    {
                        "before": before,
                        "after": {
                            "period": state.period,
                            "game_elapsed": state.game,
                            "shot_elapsed": state.shot,
                            "game_running": state.running,
                            "shot_running": state.shot_running,
                        },
                        "payload": patch,
                        "source_reference": reference,
                        "main_error_before_s": (
                            abs(
                                600.0
                                - before["game_elapsed"]
                                - reference["main_remaining"]
                            )
                            if reference is not None
                            else None
                        ),
                        "main_error_after_s": (
                            abs(600.0 - state.game - reference["main_remaining"])
                            if reference is not None
                            else None
                        ),
                        "shot_error_before_s": (
                            abs(
                                24.0
                                - before["shot_elapsed"]
                                - reference["shot_remaining"]
                            )
                            if reference is not None
                            else None
                        ),
                        "shot_error_after_s": (
                            abs(24.0 - state.shot - reference["shot_remaining"])
                            if reference is not None
                            else None
                        ),
                    }
                )
            self.reply({"result": "ok", "patch": patch})

        def do_PUT(self):
            n = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(n) or b"{}")
            with state.lock:
                state.advance(time.monotonic())
                state.puts += 1
                command = payload.get("command")
                state.record_http("PUT", command)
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


def peak_window(events, seconds=60.0):
    window = deque()
    peak = 0
    for event in events:
        now = event["at"]
        while window and now - window[0] >= seconds:
            window.popleft()
        window.append(now)
        peak = max(peak, len(window))
    return peak


def run(
    rate,
    direct,
    period_seconds=600.0,
    shot_offset=0.0,
    direct_poll_interval=5.0,
    main_threshold=1.25,
    shot_threshold=1.25,
):
    state = MockState()
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(state))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    original_fetch = uno_output.fetch_data
    original_subscribe = uno_output.subscribe_to_data
    uno_output.fetch_data = lambda *_args: False
    uno_output.subscribe_to_data = lambda *_args: None
    os.environ["SCORESIGHT_ALLOW_UNO_HTTP_MOCK"] = "1"
    api = uno_output.UNOAPI(
        f"http://127.0.0.1:{server.server_port}/api",
        {},
        basketball_direct_poll_interval=direct_poll_interval,
        basketball_main_correction_threshold=main_threshold,
        basketball_shot_correction_threshold=shot_threshold,
    )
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
    recovery_episodes = []
    recovery_episode = None
    drift = []
    shot_drift = []
    injected = []
    clock_samples = []
    recovery_streaks = {}
    excluded_period_samples = 0
    started = time.monotonic()
    for period in range(1, 5):
        source_main, source_shot = 600.0, 24.0
        period_started = previous_tick = time.monotonic()
        injected_this_period = False
        recovery_episode = None
        for i in range(int(period_seconds * rate)):
            captured = time.monotonic()
            elapsed = captured - period_started
            delta = captured - previous_tick
            previous_tick = captured
            signal_lost = period == 2 and 5 <= elapsed < 9
            source_running = elapsed >= 2 and not 10 <= elapsed < 12
            transition = i == 0
            if transition:
                phase = "transition"
                recovery_at = None
                was_lost = False
                # Only production commands may change the remote period.
            elif signal_lost:
                phase = "loss"
            elif recovery_at is not None and elapsed - recovery_at < 2:
                phase = "recovery"
            else:
                phase = "normal"
            # Physical clocks keep moving when the OCR signal disappears.
            if source_running:
                source_main = max(0.0, source_main - delta)
                source_shot = max(0.0, source_shot - delta)
            if i and i % max(1, int(12 * rate)) == 0:
                source_shot = 14.0 if period % 2 else 24.0
            if not injected_this_period and elapsed >= 6 and period != 2:
                offset = {1: 1.0, 3: 2.0, 4: 5.0}[period]
                with state.lock:
                    state.advance(captured)
                    state.game = min(600.0, state.game + offset)
                    if period == 4 and shot_offset:
                        state.shot = min(24.0, state.shot + shot_offset)
                injected.append(
                    {
                        "period": period,
                        "offset_s": offset,
                        "shot_offset_s": shot_offset if period == 4 else 0.0,
                    }
                )
                injected_this_period = True
            now = elapsed
            if signal_lost:
                was_lost = True
                recovery_at = None
            elif recovery_at is None and was_lost:
                recovery_at = now
                was_lost = False
                recovery_episode = {
                    "period": period,
                    "signal_return_s": now,
                    "observed_s": 0.0,
                    "main_first_within_0_5_s": None,
                    "main_first_within_1_s": None,
                    "shot_first_within_0_5_s": None,
                    "shot_first_within_1_s": None,
                }
                recovery_episodes.append(recovery_episode)
                recovery_streaks = {}
            api_state.period = period
            api_state.clock_running = source_running
            readings = (
                [
                    SimpleNamespace(
                        name="Period", result=str(period), result_state=good
                    ),
                    SimpleNamespace(
                        name="Clock",
                        result=(
                            f"{math.ceil(source_main) // 60}:"
                            f"{math.ceil(source_main) % 60:02d}"
                        ),
                        result_state=good,
                        capture_at=captured,
                    ),
                    SimpleNamespace(
                        name="Shot",
                        result=str(math.ceil(source_shot)),
                        result_state=good,
                        capture_at=captured,
                    ),
                ]
                if not signal_lost
                else []
            )
            with state.lock:
                state.source_snapshot = {
                    "period": period,
                    "captured": captured,
                    "main": source_main,
                    "shot": source_shot,
                    "running": source_running,
                }
            api.update_basketball(api_state, readings, readings)
            api._worker.wait_idle(2)
            with state.lock:
                state.advance(time.monotonic())
                server_remaining = 600.0 - state.game
                server_shot = 24.0 - state.shot
                remote_period = state.period
                remote_running = state.running
                remote_shot_running = state.shot_running
            # Compare at the same instant, not a pre-HTTP physical sample.
            age = time.monotonic() - captured if source_running else 0.0
            if remote_period != period:
                excluded_period_samples += 1
                recovery_streaks.clear()
                time.sleep(max(0.0, period_started + (i + 1) / rate - time.monotonic()))
                continue
            value = abs(server_remaining - max(0.0, source_main - age))
            shot_error = abs(server_shot - max(0.0, source_shot - age))
            shot_drift.append(shot_error)
            clock_samples.append(
                {
                    "at": captured - started,
                    "period": period,
                    "phase": phase,
                    "source_running": source_running,
                    "remote_running": remote_running,
                    "remote_shot_running": remote_shot_running,
                    "main_remaining": source_main,
                    "remote_main_remaining": server_remaining,
                    "shot_remaining": source_shot,
                    "remote_shot_remaining": server_shot,
                    "main_error_s": value,
                    "shot_error_s": shot_error,
                }
            )
            # The first two seconds remain a phase label, not a deadline.
            # Track recovery through the rest of the period, including slow polls.
            if recovery_episode is not None and not signal_lost:
                since_return = elapsed - recovery_episode["signal_return_s"]
                recovery_episode["observed_s"] = since_return
                for clock, error in (("main", value), ("shot", shot_error)):
                    for threshold, suffix in ((0.5, "0_5"), (1.0, "1")):
                        key = f"{clock}_first_within_{suffix}_s"
                        if error <= threshold and recovery_episode[key] is None:
                            recovery_episode[key] = since_return
                        sustained_key = f"{clock}_first_sustained_3s_within_{suffix}_s"
                        recovery_episode.setdefault(sustained_key, None)
                        if error > threshold:
                            recovery_streaks.pop(key, None)
                        else:
                            streak_start = recovery_streaks.setdefault(key, elapsed)
                            if (
                                elapsed - streak_start >= 3
                                and recovery_episode[sustained_key] is None
                            ):
                                recovery_episode[sustained_key] = (
                                    streak_start - recovery_episode["signal_return_s"]
                                )
            drift.append(value)
            phase_values[phase].append(value)
            if (
                value > 0
                and recovery_at is not None
                and phase == "recovery"
                and value < 0.5
            ):
                recoveries.append(now - recovery_at)
            time.sleep(max(0.0, period_started + (i + 1) / rate - time.monotonic()))
        # Ensure period boundary command is processed before next period.
        api._worker.wait_idle(5)
    api._worker.wait_idle(20)
    # HTTP arrivals are not worker enqueue times; keep the distinction explicit.
    events = sorted(state.http_events, key=lambda item: item["at"])
    result = {
        "ocr_rate": rate,
        "direct_clock": direct,
        "tuning": {
            "direct_poll_interval": direct_poll_interval,
            "main_threshold": main_threshold,
            "shot_threshold": shot_threshold,
        },
        "divergence_all": stats(drift),
        "shot_divergence_all": stats(shot_drift),
        "injected_offsets": injected,
        "wall_seconds": time.monotonic() - started,
        "divergence_by_phase": {
            key: stats(value) for key, value in phase_values.items()
        },
        "recovery_seconds": stats(recoveries),
        "recovery_episodes": recovery_episodes,
        "excluded_period_samples": excluded_period_samples,
        "clock_samples": clock_samples,
        "http_arrival_events": [
            dict(event, at=event["at"] - started) for event in events
        ],
        "api": {
            "puts": state.puts,
            "gets": state.gets,
            "patches": state.patches,
            "total": state.puts + state.gets + state.patches,
            "max_rolling_60s": peak_window(events),
            "per_wall_minute": (
                (state.puts + state.gets + state.patches)
                * 60
                / max(0.001, time.monotonic() - started)
            ),
        },
        "http_handler_ms": stats(state.latencies_ms),
        "patch_events": state.patch_events,
        "queue_idle": api._worker.wait_idle(5),
        "scope": "real UNOAPI queue + localhost HTTP mock; independent real-time clocks",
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
    ap.add_argument("--shot-offset", type=float, default=0.0)
    ap.add_argument("--poll-interval", type=float, default=5.0)
    ap.add_argument("--main-threshold", type=float, default=1.25)
    ap.add_argument("--shot-threshold", type=float, default=1.25)
    args = ap.parse_args()
    if not 0 <= args.shot_offset <= 10:
        ap.error("--shot-offset must be between 0 and 10 seconds")
    results = [
        run(
            rate,
            direct,
            args.period_seconds,
            args.shot_offset,
            args.poll_interval,
            args.main_threshold,
            args.shot_threshold,
        )
        for rate in args.rates
        for direct in (False, True)
    ]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
