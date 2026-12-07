"""Opt-in UNO basketball event translator. No network or Qt dependencies."""

import math
import time
from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True)
class Command:
    name: str
    value: str | None = None


class BasketballSync:
    """Translate validated snapshots into discrete commands, not clock ticks.

    Configure the regulation period lengths in UNO before starting. Arbitrary
    main-clock corrections require a manual operation: the API's setters alter
    the configured period duration, not just the live clock.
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
        self.last_clock_seen = None
        self.last_shot_seen = None

    def recover(self):
        """Reassert run/stop state from fresh OCR without rearming the period."""
        self.running = None
        self.shot = self.shot_changed = self.shot_running = None
        self.candidates.pop("running", None)
        self.candidates.pop("shot", None)

    def stable(self, key, value, delay=0.0):
        now = self.clock()
        previous, count, since = self.candidates.get(key, (None, 0, now))
        if previous != value:
            count, since = 0, now
        self.candidates[key] = (value, count + 1, since)
        return count >= 1 and now - since >= delay

    def update(self, state, fresh, shot_seconds):
        now = self.clock()
        commands = []
        for key in tuple(self.candidates):
            role = {"running": "clock", "shot": "shot_clock"}.get(key, key)
            if role not in fresh:
                self.candidates.pop(key, None)

        # Missing clock OCR is not equivalent to a stopped scoreboard. Freeze
        # our inferred state until fresh readings return; stop the overlay on
        # prolonged loss (if OCR cycles are still arriving).
        if "clock" in fresh:
            if self.last_clock_seen is not None and now - self.last_clock_seen > 3:
                self.recover()
            self.last_clock_seen = now
        elif (
            self.running is True
            and self.last_clock_seen is not None
            and now - self.last_clock_seen > 3
        ):
            commands.append(Command("StopGameClock"))
            self.running = self.shot_running = False

        if "period" in fresh and state.period is not None:
            period = state.period
            if 1 <= period <= 14 and self.stable("period", period):
                if period != self.period:
                    self.period = period
                    self.recover()
                    self.sent.clear()
                    label = f"q{period}" if period <= 4 else f"ot{period - 4}"
                    commands.append(Command("SetPeriod", label))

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
            if self.last_shot_seen is not None and now - self.last_shot_seen > 3:
                self.shot = self.shot_changed = self.shot_running = None
                self.candidates.pop("shot", None)
            self.last_shot_seen = now
            shot = math.ceil(shot_seconds)
            if self.stable("shot", shot):
                old = self.shot
                if old is None or shot != old:
                    elapsed = now - (
                        self.shot_changed if self.shot_changed is not None else now
                    )
                    self.shot = shot
                    self.shot_changed = now
                    # A reset to 14 may also be a downward jump, e.g. 22 -> 14.
                    # Natural countdown through 14 must not trigger a reset.
                    reset = old is None or shot > old or old - shot > elapsed + 2
                    if shot in (14, 24) and reset:
                        commands.append(
                            Command(
                                "ResetShotClockFull"
                                if shot == 24
                                else "ResetShotClockReduced"
                            )
                        )
                        self.shot_running = self.running
                    elif (
                        old is not None
                        and 0 < old - shot <= elapsed + 2
                        and self.running
                    ):
                        if not self.shot_running:
                            commands.append(Command("StartShotClock"))
                            self.shot_running = True
                if (
                    self.running
                    and self.shot_running
                    and (shot == 0 or now - self.shot_changed > 1.8)
                ):
                    commands.append(Command("StopShotClock"))
                    self.shot_running = False
        else:
            self.candidates.pop("shot", None)

        for role, value, command, maximum in (
            ("home_score", state.home, "SetScoreTeam1", 999),
            ("away_score", state.away, "SetScoreTeam2", 999),
            ("home_fouls", state.home_fouls, "SetFoulsTeam1", 99),
            ("away_fouls", state.away_fouls, "SetFoulsTeam2", 99),
        ):
            if (
                self.period is None
                or role not in fresh
                or value is None
                or not 0 <= value <= maximum
            ):
                self.candidates.pop(role, None)
                continue
            old = self.sent.get(role)
            if old == value:
                self.candidates.pop(role, None)
                continue
            # Keep ordinary baskets/fouls responsive, but require sustained
            # evidence for corrections or jumps (including OCR digit loss).
            jump = 3 if role.endswith("score") else 1
            delay = 3.0 if old is not None and not 0 <= value - old <= jump else 0.0
            if self.stable(role, value, delay):
                self.sent[role] = value
                commands.append(Command(command, str(value)))
        return commands


class CallBudget:
    """Rolling per-minute and per-day local budget; one sender thread owns it."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.minute = deque()
        self.day = deque()

    def delay(self, minute_limit=45, day_limit=10000):
        now = self.clock()
        for queue, window in ((self.minute, 60), (self.day, 86400)):
            while queue and now - queue[0] >= window:
                queue.popleft()
        waits = [0.0]
        for queue, window, limit in (
            (self.minute, 60, minute_limit),
            (self.day, 86400, day_limit),
        ):
            if len(queue) >= limit:
                waits.append(queue[len(queue) - limit] + window - now)
        return max(waits)

    def record(self):
        now = self.clock()
        self.minute.append(now)
        self.day.append(now)


@dataclass(frozen=True)
class ClockEstimate:
    """Local estimate only, anchored on acknowledged commands, not API readback."""

    seconds: float | None = None
    started: float | None = None

    def value(self, now):
        if self.seconds is None:
            return None
        elapsed = 0 if self.started is None else max(0, now - self.started)
        return max(0, self.seconds - elapsed)

    def start(self, now):
        return self if self.started is not None else ClockEstimate(self.seconds, now)

    def stop(self, now):
        return ClockEstimate(self.value(now))


def stopped_clock_plan(seconds, period_minutes, shot_seconds=None):
    """Documented setters + reset. Only execute while the physical clock stops.

    This changes the period duration in the UNO control app. The caller must
    restore the configured duration at the next genuine period transition.
    Zero is excluded: UNO interprets a zero duration as the default length.
    """
    if not math.isfinite(seconds) or not 0 < seconds <= period_minutes * 60:
        return ()
    seconds = math.ceil(seconds)
    minutes, remainder = divmod(seconds, 60)
    steps = [
        Command("StopGameClock"),
        Command("SetClockMinutes", str(minutes)),
        Command("SetClockSeconds", str(remainder)),
        Command("ResetGameClock"),
    ]
    if shot_seconds is not None and math.isfinite(shot_seconds):
        if 0 < shot_seconds <= 24:
            steps.extend(
                (
                    Command("SetShotClockSeconds", str(math.ceil(shot_seconds))),
                    Command("ResetShotClock"),
                )
            )
    return tuple(steps)


def period_clock_plan(minutes):
    return (
        Command("SetClockMinutes", str(minutes)),
        Command("SetClockSeconds", "0"),
        Command("ResetGameClock"),
    )
