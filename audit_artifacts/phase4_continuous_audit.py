#!/usr/bin/env python3
"""Virtual-time synchronization audit; not an OCR or HTTP benchmark.

The physical scoreboard and UNO command model run independently. Never copy
source clock values into the mock. A nonzero drift is a measured finding,
not a reason to overwrite the mock or declare production readiness.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from types import SimpleNamespace

try:
    import resource
except ImportError:  # Windows
    import psutil

    class _Usage:
        def __init__(self, user, system, max_rss):
            self.ru_utime = user
            self.ru_stime = system
            self.ru_maxrss = max_rss

    class _Resource:
        RUSAGE_SELF = None

        @staticmethod
        def getrusage(_):
            process = psutil.Process()
            times = process.cpu_times()
            return _Usage(times.user, times.system, process.memory_info().rss // 1024)

    resource = _Resource()

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from uno_basketball_sync import BasketballSync, Command  # noqa: E402

STEP = 0.25


@dataclass
class MockUNO:
    game_seconds: float = 600.0
    shot_seconds: float = 24.0
    period: int = 1
    running: bool = False
    shot_running: bool = False
    home: int = 0
    away: int = 0
    home_fouls: int = 0
    away_fouls: int = 0
    calls: int = 0

    def advance(self, seconds: float) -> None:
        if self.running:
            self.game_seconds = max(0.0, self.game_seconds - seconds)
        if self.shot_running:
            self.shot_seconds = max(0.0, self.shot_seconds - seconds)

    def apply(self, command: Command) -> None:
        self.calls += 1
        name = command.name
        if name == "SetPeriod":
            self.period = int(command.value.removeprefix("q"))
            self.game_seconds = 600.0
            self.shot_seconds = 24.0
            self.running = self.shot_running = False
        elif name == "StartGameClock":
            self.running = self.shot_running = True
        elif name == "StopGameClock":
            self.running = self.shot_running = False
        elif name == "StartShotClock":
            self.shot_running = True
        elif name == "StopShotClock":
            self.shot_running = False
        elif name == "ResetShotClockFull":
            self.shot_seconds = 24.0
            self.shot_running = self.running
        elif name == "ResetShotClockReduced":
            self.shot_seconds = 14.0
            self.shot_running = self.running
        elif name in (
            "SetScoreTeam1",
            "SetScoreTeam2",
            "SetFoulsTeam1",
            "SetFoulsTeam2",
        ):
            field = {
                "SetScoreTeam1": "home",
                "SetScoreTeam2": "away",
                "SetFoulsTeam1": "home_fouls",
                "SetFoulsTeam2": "away_fouls",
            }[name]
            setattr(self, field, int(command.value))
        else:
            raise ValueError(f"Unsupported mock command: {name}")


def clock_errors(uno, main, shot):
    return abs(uno.game_seconds - main), abs(uno.shot_seconds - shot)


def verify_negative_controls():
    # Inject offsets into independently initialized clocks. The oracle must
    # detect each offset, even when both clocks subsequently count down.
    for offset in (1, 2, 5, 10):
        uno = MockUNO(
            game_seconds=300.0 + offset,
            shot_seconds=10.0 + offset,
            running=True,
            shot_running=True,
        )
        assert clock_errors(uno, 300.0, 10.0) == (offset, offset)
        uno.advance(0.5)
        assert clock_errors(uno, 299.5, 9.5) == (offset, offset)
        uno.apply(Command("StopGameClock"))
        before = (uno.game_seconds, uno.shot_seconds)
        uno.advance(2.0)
        assert (uno.game_seconds, uno.shot_seconds) == before


def distribution(values):
    ordered = sorted(values)

    def percentile(p):
        return ordered[max(0, math.ceil(p * len(ordered)) - 1)]

    return {
        "mean": statistics.mean(ordered),
        "p50": statistics.median(ordered),
        "p95": percentile(0.95),
        "p99": percentile(0.99),
        "max": ordered[-1],
    }


def run(out: Path) -> dict:
    verify_negative_controls()
    now = 0.0
    sync = BasketballSync(lambda: now)
    uno = MockUNO()
    game_drift = []
    shot_drift = []
    latencies = []
    commands = []
    samples = []
    interruptions = 0
    signal_losses = 0
    signal_recoveries = 0
    resets = {14: 0, 24: 0}
    home = away = 0
    home_fouls = away_fouls = 0
    main = 600.0
    shot = 24.0
    period = 1
    lost = False
    score_mismatch_samples = 0
    start_cpu = resource.getrusage(resource.RUSAGE_SELF)
    started = time.perf_counter()

    def sample(running):
        nonlocal now, lost, signal_losses, signal_recoveries
        nonlocal score_mismatch_samples
        # Advance UNO only by its own running flags and virtual elapsed time.
        uno.advance(STEP)
        now += STEP
        fresh = {
            "period",
            "clock",
            "shot_clock",
            "home_score",
            "away_score",
            "home_fouls",
            "away_fouls",
        }
        # Four-second outages, repeated every 100 virtual seconds.
        missing = int(now / STEP) % 400 in range(200, 216)
        if missing:
            fresh.discard("clock")
            fresh.discard("shot_clock")
            signal_losses += 1
        elif lost:
            signal_recoveries += 1
        lost = missing
        state = SimpleNamespace(
            period=period,
            clock_running=running,
            home=home,
            away=away,
            home_fouls=home_fouls,
            away_fouls=away_fouls,
        )
        sample_started = time.perf_counter()
        produced = sync.update(
            state,
            fresh,
            float(math.ceil(shot)),
            main_seconds=float(math.ceil(main)),
        )
        for command in produced:
            uno.apply(command)
            commands.append({"virtual_time": now, "period": period, **asdict(command)})
        latencies.append((time.perf_counter() - sample_started) * 1000)
        game_error, shot_error = clock_errors(uno, main, shot)
        game_drift.append(game_error)
        shot_drift.append(shot_error)
        score_mismatch_samples += (uno.home, uno.away) != (home, away)
        samples.append(
            {
                "virtual_time": now,
                "period": period,
                "source_game": main,
                "source_shot": shot,
                "uno_game": uno.game_seconds,
                "uno_shot": uno.shot_seconds,
                "source_running": running,
                "uno_running": uno.running,
                "signal_missing": missing,
                "game_error": game_error,
                "shot_error": shot_error,
            }
        )

    for period in range(1, 5):
        main = 600.0
        shot = 24.0
        home_fouls = away_fouls = 0
        for _ in range(12):
            sample(False)
        for playing_tick in range(1, 2401):
            # Pause source time while virtual wall time and UNO continue.
            if playing_tick % 80 == 0:
                interruptions += 1
                for _ in range(12):
                    sample(False)
            main = max(0.0, main - STEP)
            shot = max(0.0, shot - STEP)
            if playing_tick % 48 == 0:
                target = 14 if (playing_tick // 48) % 2 else 24
                shot = float(target)
                resets[target] += 1
            if playing_tick % 100 == 0:
                event = playing_tick // 100
                if event % 2:
                    home += 1 + event % 3
                    home_fouls += 1
                else:
                    away += 1 + event % 3
                    away_fouls += 1
            sample(True)
        for _ in range(12):
            sample(False)

    elapsed = time.perf_counter() - started
    end_cpu = resource.getrusage(resource.RUSAGE_SELF)
    result = {
        "simulated_game_seconds": 2400,
        "virtual_wall_seconds": now,
        "periods": 4,
        "interruptions": interruptions,
        "signal_loss_samples": signal_losses,
        "signal_recoveries": signal_recoveries,
        "source_resets": resets,
        "source_final_score": [home, away],
        "uno": asdict(uno),
        "commands": len(commands),
        "score_mismatch_samples": score_mismatch_samples,
        "clock_drift_seconds": distribution(game_drift),
        "shot_drift_seconds": distribution(shot_drift),
        "game_samples_over_one_second": sum(x > 1 for x in game_drift),
        "shot_samples_over_one_second": sum(x > 1 for x in shot_drift),
        "sync_latency_ms": distribution(latencies),
        "wall_seconds": elapsed,
        "cpu_user_seconds": end_cpu.ru_utime - start_cpu.ru_utime,
        "cpu_system_seconds": end_cpu.ru_stime - start_cpu.ru_stime,
        "max_rss_kb": end_cpu.ru_maxrss,
        "negative_controls_seconds": [1, 2, 5, 10],
        "evidence": {
            "scope": "BasketballSync command model, virtual time only",
            "real_app": "not exercised by this runner",
            "http_transport": "not exercised; commands are not HTTP requests",
            "direct_get_patch": "not exercised",
            "baseline_naive_commands": "not measured",
            "production_readiness": "not established",
        },
    }
    out.mkdir(parents=True, exist_ok=True)
    for name, data in (
        ("continuous_metrics.json", result),
        ("commands.json", commands),
        ("clock_samples.json", samples),
    ):
        (out / name).write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    run(args.out)


if __name__ == "__main__":
    main()
