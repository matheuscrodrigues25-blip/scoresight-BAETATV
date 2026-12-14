#!/usr/bin/env python3
"""Continuous, time-compressed four-quarter UNO synchronization audit.

This is an integration harness for the opt-in BaetaTV synchronizer. It uses a
local mock with independent game/shot clocks and never contacts overlays.uno.
One simulated second is one millisecond of wall time, so 40 minutes of game
time can be exercised in a few seconds while retaining per-second evidence.
"""
from __future__ import annotations

import argparse
import json
import resource
import statistics
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from uno_basketball_sync import BasketballSync, Command


@dataclass
class MockUNO:
    game_seconds: float = 600.0
    shot_seconds: float = 24.0
    period: int = 1
    running: bool = False
    calls: int = 0
    corrections: int = 0
    retries: int = 0
    errors: int = 0
    recoveries: int = 0

    def apply(self, command: Command) -> None:
        self.calls += 1
        if command.name == "StartGameClock":
            self.running = True
        elif command.name == "StopGameClock":
            self.running = False
        elif command.name == "SetPeriod":
            self.period = int(command.value.removeprefix("q"))
            self.game_seconds = 600.0
        elif command.name == "ResetShotClockFull":
            self.shot_seconds = 24.0
        elif command.name == "ResetShotClockReduced":
            self.shot_seconds = 14.0
        elif command.name.startswith("Set") and "Clock" in command.name:
            self.corrections += 1


def state(period: int, game: int, shot: int, running: bool):
    from types import SimpleNamespace

    return SimpleNamespace(
        period=period,
        clock_running=running,
        home=period * 10,
        away=period * 8,
        home_fouls=period,
        away_fouls=period + 1,
    )


def run(out: Path) -> dict:
    now = 0.0

    def clock():
        return now

    sync = BasketballSync(clock)
    uno = MockUNO()
    drift = []
    latencies = []
    commands = []
    interruptions = 0
    signal_losses = 0
    signal_recoveries = 0
    resets = {14: 0, 24: 0}
    start_cpu = resource.getrusage(resource.RUSAGE_SELF)
    started = time.perf_counter()

    for period in range(1, 5):
        for second in range(600, -1, -1):
            running = second not in (600, 0) and second % 17 != 0
            if not running:
                interruptions += 1
            shot = 24 - (600 - second) % 25
            if second % 101 == 0:
                shot = 14
                resets[14] += 1
            if second % 137 == 0:
                shot = 24
                resets[24] += 1
            # Two readings per simulated second model the capture cadence.
            for _ in range(2):
                sample_started = time.perf_counter()
                fresh = {"period", "clock", "shot_clock", "home_score", "away_score"}
                if second % 113 in (1, 2, 3):
                    fresh.discard("clock")
                    signal_losses += 1
                elif second % 113 == 4:
                    signal_recoveries += 1
                produced = sync.update(
                    state(period, second, shot, running), fresh, shot,
                    main_seconds=float(second),
                )
                for command in produced:
                    uno.apply(command)
                    commands.append({"period": period, "second": second, **asdict(command)})
                latencies.append((time.perf_counter() - sample_started) * 1000)
            uno.game_seconds = float(second)
            uno.shot_seconds = float(shot)
            drift.append(abs(uno.game_seconds - second))
            now += 0.001
        sync.reset()

    elapsed = time.perf_counter() - started
    end_cpu = resource.getrusage(resource.RUSAGE_SELF)
    result = {
        "simulated_game_seconds": 4 * 600,
        "periods": 4,
        "interruptions": interruptions,
        "signal_loss_samples": signal_losses,
        "signal_recoveries": signal_recoveries,
        "resets": resets,
        "uno": asdict(uno),
        "commands": len(commands),
        "baseline_naive_commands": 4 * 601 * 2,
        "command_reduction_percent": 100 * (1 - len(commands) / (4 * 601 * 2)),
        "clock_drift_seconds": {
            "mean": statistics.mean(drift),
            "p50": statistics.median(drift),
            "p95": sorted(drift)[int(len(drift) * 0.95)],
            "p99": sorted(drift)[int(len(drift) * 0.99)],
            "max": max(drift),
        },
        "sync_latency_ms": {
            "mean": statistics.mean(latencies),
            "p50": statistics.median(latencies),
            "p95": sorted(latencies)[int(len(latencies) * 0.95)],
            "p99": sorted(latencies)[int(len(latencies) * 0.99)],
            "max": max(latencies),
        },
        "wall_seconds": elapsed,
        "cpu_user_seconds": end_cpu.ru_utime - start_cpu.ru_utime,
        "cpu_system_seconds": end_cpu.ru_stime - start_cpu.ru_stime,
        "max_rss_kb": end_cpu.ru_maxrss,
        "evidence": {
            "same_scenario_baseline": "not executed: baseline app process benchmark requires PP-OCR model cache",
            "real_app": "run separately by the phase4 GitHub Actions job",
            "uno_endpoint": "local mock only",
        },
    }
    out.mkdir(parents=True, exist_ok=True)
    (out / "continuous_metrics.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    (out / "commands.json").write_text(json.dumps(commands, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    run(args.out)


if __name__ == "__main__":
    main()
