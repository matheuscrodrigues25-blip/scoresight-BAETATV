"""Opt-in UNO basketball event translator. No network or Qt dependencies."""

from dataclasses import dataclass
import math
import time


@dataclass(frozen=True)
class Command:
    name: str
    value: str | None = None


class BasketballSync:
    """Translate validated snapshots into discrete commands, not clock ticks.

    The initial/period clock must be synchronized manually in UNO: its API
    changes the configured period duration when setting an arbitrary time.
    """

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.reset()

    def reset(self):
        self.sent = {}
        self.candidates = {}
        self.period = None
        self.running = None
        self.shot = None
        self.shot_changed = None
        self.shot_running = None
        self.last_seen = None

    def stable(self, key, value):
        previous, count = self.candidates.get(key, (None, 0))
        count = count + 1 if previous == value else 1
        self.candidates[key] = (value, count)
        return count >= 2

    def update(self, state, fresh, shot_seconds):
        now = self.clock()
        commands = []
        if self.last_seen is not None and now - self.last_seen > 3:
            self.shot = self.shot_changed = self.shot_running = None
            self.candidates.clear()
            self.running = None
        if fresh:
            self.last_seen = now
        for key in tuple(self.candidates):
            role = {"running": "clock", "shot": "shot_clock"}.get(key, key)
            if role not in fresh:
                self.candidates.pop(key, None)

        if "period" in fresh and state.period is not None:
            period = state.period
            if 1 <= period <= 14 and self.stable("period", period):
                if period != self.period:
                    self.period = period
                    self.running = None
                    self.shot = self.shot_changed = self.shot_running = None
                    self.sent.clear()
                    label = f"q{period}" if period <= 4 else f"ot{period - 4}"
                    commands.append(Command("SetPeriod", label))
                    self.candidates.pop("running", None)
                    self.candidates.pop("shot", None)

        if "clock" in fresh and self.period is not None:
            running = bool(state.clock_running)
            if running != self.running and self.stable("running", running):
                self.running = running
                self.shot_running = running
                commands.append(
                    Command("StartGameClock" if running else "StopGameClock")
                )

        if (
            "shot_clock" in fresh
            and shot_seconds is not None
            and math.isfinite(shot_seconds)
            and 0 <= shot_seconds <= 24
            and self.period is not None
        ):
            shot = math.ceil(shot_seconds)
            if self.stable("shot", shot):
                old = self.shot
                if old is None or shot != old:
                    self.shot = shot
                    self.shot_changed = now
                    if shot in (14, 24) and (old is None or shot > old):
                        commands.append(
                            Command(
                                "ResetShotClockFull" if shot == 24
                                else "ResetShotClockReduced"
                            )
                        )
                    elif old is not None and 0 < old - shot <= 3 and self.running:
                        if not self.shot_running:
                            commands.append(Command("StartShotClock"))
                            self.shot_running = True
                if self.running and self.shot_running and (
                    shot == 0 or now - self.shot_changed > 1.8
                ):
                    commands.append(Command("StopShotClock"))
                    self.shot_running = False

        for role, value, command, maximum in (
            ("home_score", state.home, "SetScoreTeam1", 999),
            ("away_score", state.away, "SetScoreTeam2", 999),
            ("home_fouls", state.home_fouls, "SetFoulsTeam1", 5),
            ("away_fouls", state.away_fouls, "SetFoulsTeam2", 5),
        ):
            if role not in fresh or value is None or not 0 <= value <= maximum:
                continue
            if self.stable(role, value) and self.sent.get(role) != value:
                self.sent[role] = value
                commands.append(Command(command, str(value)))
        return commands
