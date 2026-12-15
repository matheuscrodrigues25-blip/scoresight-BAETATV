#!/usr/bin/env python3
"""Exercise the UNO output transport against a local stateful HTTP server."""

from __future__ import annotations

import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys

import requests

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

import uno_output  # noqa: E402
from output_worker import OutputError, RetryLater  # noqa: E402
from uno_basketball_sync import DirectClockSample  # noqa: E402


class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.data = {"period": "q1", "period_duration": 600, "game": 600, "shot": 24}
        self.calls = []
        self.failures = {2: 429, 3: 500, 4: 503}
        now = int(time.time() * 1000)
        self.anchors = {
            name: {"UTC": now, "isRunning": True, "value": 0}
            for name in ("MatchTime", "ShotTime")
        }
        self.control_reads = 0
        self.control_writes = []


def make_handler(state):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            return

        def _reply(self, status, payload):
            raw = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            with state.lock:
                if self.path.endswith("/control"):
                    state.control_reads += 1
                    self._reply(
                        200,
                        [
                            {
                                "subCompositionName": "Content",
                                "payload": {
                                    "GameState": state.data["period"],
                                    "ClockSource": "clock",
                                    "MatchTimeMinutes": 10,
                                    "MatchTimeSeconds": 0,
                                    "QuarterDuration": state.data["period_duration"],
                                    "ShotTimeSeconds": 24,
                                    "MatchTime": state.anchors["MatchTime"].copy(),
                                    "ShotTime": state.anchors["ShotTime"].copy(),
                                },
                            }
                        ],
                    )
                else:
                    self._reply(200, state.data.copy())

        def do_PATCH(self):
            length = int(self.headers.get("Content-Length", 0))
            patch = json.loads(self.rfile.read(length) or b"{}")
            if isinstance(patch, list):
                patch = patch[0].get("payload", {})
            with state.lock:
                if self.path.endswith("/control"):
                    if not patch or not set(patch) <= set(state.anchors):
                        self._reply(409, {"error": "only live clock anchors allowed"})
                        return
                    state.control_writes.append(patch)
                    state.anchors.update(patch)
                    self._reply(200, {"result": "ok"})
                    return
                if "period_duration" in patch and patch["period_duration"] != 600:
                    self._reply(409, {"error": "period duration is immutable"})
                    return
                state.data.update(patch)
                self._reply(200, state.data.copy())

        def do_PUT(self):
            length = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(length) or b"{}")
            with state.lock:
                state.calls.append(payload)
                status = state.failures.get(len(state.calls), 200)
                if status != 200:
                    self._reply(status, {"error": status})
                    return
                command = payload.get("command")
                if command == "SetPeriod":
                    state.data["period"] = payload.get("value", "q1")
                elif command == "SetClockMinutes":
                    state.data["game"] = int(payload.get("value", 0)) * 60
                elif command == "SetClockSeconds":
                    state.data["game"] = int(payload.get("value", 0))
                self._reply(200, {"result": "ok"})

    return Handler


def main():
    state = State()
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    original_fetch = uno_output.fetch_data
    original_subscribe = uno_output.subscribe_to_data
    uno_output.fetch_data = lambda *_args: False
    uno_output.subscribe_to_data = lambda *_args: None
    api = uno_output.UNOAPI(f"http://127.0.0.1:{server.server_port}/api", {})
    try:
        os.environ["SCORESIGHT_ALLOW_UNO_HTTP_MOCK"] = "1"
        api.set_basketball(True)
        api.start()
        api._send_payload("SetPeriod", {"command": "SetPeriod", "value": "q1"})
        retries = 0
        for command, value in (
            ("SetScoreTeam1", "3"),
            ("SetScoreTeam2", "1"),
            ("SetFoulsTeam1", "1"),
            ("SetFoulsTeam2", "1"),
        ):
            payload = {"command": command, "value": value}
            for _attempt in range(5):
                try:
                    api._send_payload(command, payload)
                    break
                except (OutputError, RetryLater):
                    retries += 1
            else:
                raise AssertionError(f"transport did not recover for {command}")
        get = requests.get(f"http://127.0.0.1:{server.server_port}/api", timeout=2)
        patch = requests.patch(
            f"http://127.0.0.1:{server.server_port}/api",
            json={"game": 455, "shot": 14},
            timeout=2,
        )
        rejected = requests.patch(
            f"http://127.0.0.1:{server.server_port}/api",
            json={"period_duration": 500},
            timeout=2,
        )
        api.set_basketball_direct_clock(True)
        api._basketball.period = api._period_ack = 1

        def correct(main, shot, *, running=True, age=0):
            stamp = time.monotonic()
            api._direct_samples = (
                DirectClockSample(main, running, stamp - age),
                DirectClockSample(shot, running, stamp - age),
            )
            api._clock_revision["direct-clock-sync"] = stamp
            api._send_payload("direct-clock-sync", {"_revision": stamp, "_period": 1})

        def remaining(name, base):
            with state.lock:
                anchor = state.anchors[name].copy()
            elapsed = anchor["value"]
            if anchor["isRunning"]:
                elapsed += max(0, int(time.time() * 1000) - anchor["UTC"])
            return max(0, base - elapsed) / 1000

        correct(455, 14)
        assert len(state.control_writes) == 1
        assert set(state.control_writes[0]) == {"MatchTime", "ShotTime"}
        assert abs(remaining("MatchTime", 600000) - 455) < 1
        assert abs(remaining("ShotTime", 24000) - 14) < 1

        # A repeated fresh reading must not send a redundant correction.
        correct(remaining("MatchTime", 600000), remaining("ShotTime", 24000))
        assert len(state.control_writes) == 1

        # A new discrepancy must actually be corrected against persisted state.
        correct(450, 10)
        assert len(state.control_writes) == 2
        assert abs(remaining("MatchTime", 600000) - 450) < 1
        assert abs(remaining("ShotTime", 24000) - 10) < 1
        assert state.data["period_duration"] == 600

        # Repeated corrections and already synchronized reads must not
        # accumulate drift, modify reset targets, or emit redundant writes.
        for index in range(5):
            main = 440 - index * 10
            shot = 18 if index % 2 == 0 else 8
            before = len(state.control_writes)
            correct(main, shot)
            assert len(state.control_writes) == before + 1
            assert abs(remaining("MatchTime", 600000) - main) < 1
            assert abs(remaining("ShotTime", 24000) - shot) < 1
            correct(remaining("MatchTime", 600000), remaining("ShotTime", 24000))
            assert len(state.control_writes) == before + 1
            assert state.data["period_duration"] == 600

        # Reject stale input and a conflicting running/stopped state.
        before = len(state.control_writes)
        correct(100, 2, age=2)
        correct(100, 2, running=False)
        assert len(state.control_writes) == before
        assert state.data["period_duration"] == 600

        result = {
            "transport": "real requests.Session via UNOAPI",
            "put_calls": len(state.calls),
            "http_calls": len(state.calls)
            + state.control_reads
            + len(state.control_writes)
            + 3,
            "retry_events": retries,
            "get_status": get.status_code,
            "patch_status": patch.status_code,
            "duration_change_status": rejected.status_code,
            "period_duration": patch.json()["period_duration"],
            "direct_clock_path": True,
            "control_gets": state.control_reads,
            "control_patches": len(state.control_writes),
            "redundant_patch_avoided": True,
            "persistent_readback_verified": True,
            "repeated_correction_rounds": 7,
            "stale_and_conflicting_samples_rejected": True,
            "no_real_uno_api": True,
        }
        print(json.dumps(result, indent=2))
        assert result["get_status"] == result["patch_status"] == 200
        assert result["duration_change_status"] == 409
        assert result["period_duration"] == 600
        assert retries == 3
    finally:
        api.close()
        uno_output.fetch_data = original_fetch
        uno_output.subscribe_to_data = original_subscribe
        os.environ.pop("SCORESIGHT_ALLOW_UNO_HTTP_MOCK", None)
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
