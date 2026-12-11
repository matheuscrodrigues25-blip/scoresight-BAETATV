"""Opt-in UNO basketball event translator. No network or Qt dependencies."""

import math
import time
from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True)
class Command:
    name: str
    value: str | None = None


class CountdownMotion:
    """Infer countdown motion from fresh numeric OCR, not the game engine.

    A plausible downward tick starts after confirmation. A jump needs a second
    consistent reading to re-anchor; it does not itself prove motion.
    Silence is handled by the caller's watchdog, not as a stationary reading.
    """

    STOP_AFTER = 1.35
    LOSS_AFTER = 3.0

    def __init__(self):
        self.reset()

    def reset(self):
        self.value = self.changed_at = self.seen_at = None
        self.running = None
        self.candidate = None
        self.interval = None
        self.start_candidate = None
        self.start_candidate_at = None
        self.fractional = False

    def stop_after(self):
        minimum = 0.35 if self.fractional else self.STOP_AFTER
        return max(minimum, 2.5 * (self.interval or 0))

    def observe(self, seconds, now):
        if seconds is None or not math.isfinite(seconds) or seconds < 0:
            return None
        if self.seen_at is not None and now - self.seen_at > self.LOSS_AFTER:
            self.reset()
        interval = 0.0
        if self.seen_at is not None:
            interval = now - self.seen_at
            if interval > 0:
                self.interval = (
                    interval
                    if self.interval is None
                    else 0.8 * self.interval + 0.2 * interval
                )
        self.seen_at = now
        if self.value is None:
            self.value, self.changed_at = seconds, now
            self.fractional = seconds % 1 != 0
            self.running = False if seconds == 0 else None
            return self.running
        elapsed = now - self.changed_at
        delta = self.value - seconds
        if 0 < delta <= 1.1 + interval * 1.5:
            # Confirm an initial tick on a second OCR frame. While already
            # running, a plausible tick is enough to keep the clock running.
            if not self.running:
                # Two readings must support the same tick or a plausible
                # continuation. A different OCR error is not confirmation.
                prior = self.start_candidate
                at = self.start_candidate_at
                if (
                    prior is None
                    or at is None
                    or seconds > prior
                    or prior - seconds > 1.1 + (now - at) * 1.5
                ):
                    self.start_candidate = seconds
                    self.start_candidate_at = now
                    return self.running
            # A single zero can be a missing digit (e.g. 10 -> 0).
            # Confirm zero before stopping a running clock as well.
            if seconds == 0 and self.running and self.start_candidate != 0:
                self.start_candidate = 0
                self.start_candidate_at = now
                return self.running
            self.value, self.changed_at = seconds, now
            self.fractional = self.fractional or seconds % 1 != 0
            self.candidate = self.start_candidate = None
            self.start_candidate_at = None
            self.running = seconds > 0
        elif delta == 0:
            self.candidate = self.start_candidate = None
            self.start_candidate_at = None
            if seconds == 0 or elapsed >= self.stop_after():
                self.running = False
        else:
            # A reset/manual edit or isolated OCR error: never start on the
            # jump itself. A subsequent consistent reading re-anchors.
            candidate = self.candidate
            self.start_candidate = None
            self.start_candidate_at = None
            self.candidate = (seconds, now)
            if candidate is not None:
                prior, at = candidate
                if 0 <= prior - seconds <= 1.1 + (now - at) * 1.5:
                    self.value, self.changed_at = seconds, now
                    self.fractional = seconds % 1 != 0
                    self.candidate = None
                    self.running = prior > seconds and seconds > 0
            # A single unconfirmed outlier cannot change the run/stop state.
        return self.running


class BasketballSync:
    """Translate validated snapshots into discrete commands, not clock ticks.

    Configure the regulation period lengths in UNO before starting. Arbitrary
    main-clock corrections require a manual operation: the API's setters alter
    the configured period duration, not just the live clock.
    """

    SCORE_SETTLE = 0.8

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
        self.main_motion = CountdownMotion()
        self.shot_motion = CountdownMotion()
        self.shot_started_at = None

    def recover(self):
        """Reassert run/stop state from fresh OCR without rearming the period."""
        self.running = None
        self.shot = self.shot_changed = self.shot_running = None
        self.shot_started_at = None
        self.main_motion.reset()
        self.shot_motion.reset()
        self.candidates.pop("running", None)
        self.candidates.pop("shot", None)

    def stable(self, key, value, delay=0.0):
        now = self.clock()
        previous, count, since = self.candidates.get(key, (None, 0, now))
        if previous != value:
            count, since = 0, now
        self.candidates[key] = (value, count + 1, since)
        return count >= 1 and now - since >= delay

    def update(self, state, fresh, shot_seconds, *, main_seconds=None):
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
            if not 1 <= period <= 14:
                self.candidates.pop("period", None)
            elif self.stable("period", period):
                if period != self.period:
                    self.period = period
                    self.recover()
                    self.sent.clear()
                    label = f"q{period}" if period <= 4 else f"ot{period - 4}"
                    commands.append(Command("SetPeriod", label))

        if "clock" in fresh and self.period is not None:
            # Legacy/test callers without numeric readings retain the game
            # state fallback. The live integration always supplies a number.
            if main_seconds is None:
                running = bool(state.clock_running)
                confirmed = self.stable("running", running)
            else:
                running = self.main_motion.observe(main_seconds, now)
                confirmed = running is not None
            if confirmed and running != self.running:
                self.running = running
                self.shot_running = running
                self.shot_started_at = now if running else None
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
                self.shot_started_at = None
                self.shot_motion.reset()
                self.candidates.pop("shot", None)
            self.last_shot_seen = now
            shot = math.ceil(shot_seconds)
            self.shot_motion.observe(shot_seconds, now)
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
                        self.shot_started_at = now if self.running else None
                    elif (
                        old is not None
                        and 0 < old - shot <= elapsed + 2
                        and self.running
                    ):
                        if not self.shot_running:
                            commands.append(Command("StartShotClock"))
                            self.shot_running = True
                            self.shot_started_at = now
                # A main-clock start also starts the UNO shot clock. Do not
                # use the elapsed time it spent stationary before that start.
                # Fractional OCR motion also keeps the clock alive.
                changed = max(
                    self.shot_changed if self.shot_changed is not None else now,
                    self.shot_started_at if self.shot_started_at is not None else 0,
                    self.shot_motion.changed_at
                    if self.shot_motion.changed_at is not None
                    else 0,
                )
                # A distinct shot countdown can resume while game time runs.
                if (
                    self.running
                    and not self.shot_running
                    and self.shot_motion.running is True
                    and self.shot_motion.candidate is None
                    and self.shot_motion.changed_at == now
                ):
                    commands.append(Command("StartShotClock"))
                    self.shot_running = True
                    self.shot_started_at = now
                stop_after = (
                    1.8 if main_seconds is None else self.shot_motion.stop_after()
                )
                if (
                    self.running
                    and self.shot_running
                    and (shot == 0 or now - changed > stop_after)
                ):
                    commands.append(Command("StopShotClock"))
                    self.shot_running = False
        else:
            self.candidates.pop("shot", None)
            if (
                self.running
                and self.shot_running
                and self.last_shot_seen is not None
                and now - self.last_shot_seen > 3
            ):
                commands.append(Command("StopShotClock"))
                self.shot_running = False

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
            # Physical scoreboards can count 40 -> 41 -> 42 -> 43 for
            # one basket. Hold +1/+2 until quiet, but release a confirmed
            # +3 immediately. Never combine the two teams or bypass the
            # existing correction guard.
            if old is not None and role.endswith("score") and 0 < value - old < 3:
                delay = self.SCORE_SETTLE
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


@dataclass(frozen=True)
class DirectClockSample:
    """Accepted physical countdown reading, with local monotonic capture time."""

    seconds: float
    running: bool
    captured: float

    def remaining_ms(self, now):
        age = now - self.captured
        if not 0 <= age <= 1.0 or not math.isfinite(self.seconds):
            return None
        if self.seconds < 0:
            return None
        return max(0, round(1000 * (self.seconds - (age if self.running else 0))))


def _integer(value):
    if isinstance(value, bool):
        raise ValueError("not a number")
    number = float(value)
    if not math.isfinite(number) or not number.is_integer():
        raise ValueError("not an integer")
    return int(number)


def uno_content(document, period):
    """Read the exact content composition; never guess a target."""
    if isinstance(document, dict):
        document = document.get("value")
    if not isinstance(document, list):
        raise ValueError("invalid UNO control response")
    matches = [
        item
        for item in document
        if isinstance(item, dict) and item.get("subCompositionName") == "Content"
    ]
    if len(matches) != 1:
        raise ValueError("UNO Content composition missing or ambiguous")
    content = matches[0].get("payload")
    if not isinstance(content, dict):
        raise ValueError("invalid UNO Content")
    label = f"q{period}" if period <= 4 else f"ot{period - 4}"
    if content.get("GameState") != label or content.get("ClockSource") != "clock":
        raise ValueError("UNO period or clock mode does not match")
    return content


def direct_clock_patch(content, main, shot, now, utc_ms):
    """Compare actual UNO anchors with fresh physical readings.

    value is elapsed milliseconds, NOT remaining time. Never modify the
    reset targets. Run/stop transitions remain the normal UNO commands;
    do not fight an operator or a pending transition with a direct write.
    """
    if main is None or main.remaining_ms(now) is None:
        return {}
    result = {}
    for key, sample, threshold in (
        ("MatchTime", main, 2000),
        ("ShotTime", shot, 1500),
    ):
        if sample is None:
            continue
        target = sample.remaining_ms(now)
        if target is None or (
            key == "ShotTime" and sample.running and not main.running
        ):
            continue
        try:
            if key == "MatchTime":
                minutes = _integer(content["MatchTimeMinutes"])
                seconds = _integer(content["MatchTimeSeconds"])
                if not 0 <= minutes <= 20 or not 0 <= seconds < 60:
                    continue
                base = (minutes * 60 + seconds) * 1000
            else:
                base = _integer(content["ShotTimeSeconds"]) * 1000
            clock = content[key]
            elapsed = _integer(clock["value"])
            anchor = _integer(clock["UTC"])
            running = clock["isRunning"]
            if not isinstance(running, bool) or running != sample.running:
                continue
            if not 0 < base <= (1200000 if key == "MatchTime" else 24000):
                continue
            if not 0 <= elapsed <= base or not 0 <= target <= base:
                continue
            if running:
                if not 0 < anchor <= utc_ms + 1000:
                    continue
                elapsed += max(0, utc_ms - anchor)
            remote = max(0, base - elapsed)
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if abs(remote - target) >= threshold:
            result[key] = {
                "UTC": utc_ms,
                "isRunning": running,
                "value": base - target,
            }
    return result
