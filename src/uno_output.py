"""overlays.uno output: sends the new values of mapped fields to a UNO control
app's API.

update_uno() is called on the GUI thread. It only queues the commands; a
background OutputWorker sends them (latest value per command wins) through one
HTTPS session with timeouts, so a slow or unreachable UNO never blocks the UI.

overlays.uno counts every call against the plan's limits (the Free plan: about
10,000 a day and 100 a minute; the sources disagree, so they are read from the
X-Singular-Ratelimit-* response headers when present). Only fields with a
command are sent, the calls are spaced out to stay under the per-minute limit
the headers announce, and on HTTP 429 (Too Many Requests) the latest value of
each field is kept and sent once the limit resets, instead of being dropped.
"""

import datetime
import json
import math
import os
import threading
import time
from collections.abc import Container, Mapping
from dataclasses import dataclass

import requests

from output_worker import (
    HTTP_TIMEOUT,
    MAX_RETRY_AFTER,
    OutputWorker,
    OutputError,
    RetryLater,
    SendSkipped,
    check_http_response,
)
from uno_basketball_sync import (
    BasketballSync,
    CallBudget,
    ClockEstimate,
    Command,
    DirectClockSample,
    direct_clock_patch,
    uno_content,
    period_clock_plan,
    stopped_clock_plan,
)
from text_detection_target import TextDetectionTargetWithResult
from sc_logging import logger
from storage import subscribe_to_data, fetch_data, unsubscribe_from_data

BURST_CALLS_HEADER = "X-Singular-Ratelimit-Burst-Calls"
DAILY_CALLS_HEADER = "X-Singular-Ratelimit-Daily-Calls"
# the window of the "burst" limit (the plans give it as calls per minute)
BURST_WINDOW_S = 60.0
# the daily calls left that make the status warn, as a share of the limit
LOW_DAILY_SHARE = 0.1


@dataclass(frozen=True)
class RateWindow:
    """One of overlays.uno's rate limits, as a response header reported it."""

    limit: int | None = None
    remaining: int | None = None
    reset_at: float | None = None  # time.time() when the window starts over

    def reset_in(self, now: float | None = None) -> float | None:
        if self.reset_at is None:
            return None
        now = time.time() if now is None else now
        return max(0.0, self.reset_at - now)


@dataclass(frozen=True)
class UnoQuota:
    """overlays.uno's limits, from the latest response that reported them."""

    burst: RateWindow | None = None
    daily: RateWindow | None = None

    @property
    def daily_low(self) -> bool:
        """Few daily calls are left (or none)."""
        daily = self.daily
        if daily is None or daily.remaining is None:
            return False
        if daily.limit:
            return daily.remaining <= daily.limit * LOW_DAILY_SHARE
        return daily.remaining <= 0


def _number(value) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def _reset_time(value, now: float) -> float | None:
    """A reset given as epoch seconds or milliseconds, seconds from now, or an
    ISO 8601 date, as epoch seconds."""
    number = _number(value)
    if number is not None:
        if number > 1e12:  # epoch milliseconds
            return number / 1000.0
        if number > 1e9:  # epoch seconds
            return number
        return now + max(0.0, number)  # seconds from now
    if isinstance(value, str):
        try:
            when = datetime.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=datetime.timezone.utc)
        return when.timestamp()
    return None


def parse_rate_window(value, now: float | None = None) -> RateWindow | None:
    """An X-Singular-Ratelimit-* header (a JSON object such as
    {"limit": 100, "remaining": 97, "reset": 1728600000}), or None if it can't
    be read. The exact format isn't documented: common key names are
    accepted, and "remaining" is computed from a used count if needed."""
    if value is None:
        return None
    try:
        data = json.loads(value) if isinstance(value, str) else value
    except ValueError:
        return None
    if not isinstance(data, Mapping):
        return None
    fields = {
        str(key).lower().replace("_", "").replace("-", ""): v for key, v in data.items()
    }

    def first(*names):
        for name in names:
            if name in fields:
                return fields[name]
        return None

    now = time.time() if now is None else now
    limit = _number(first("limit", "max", "quota", "total"))
    remaining = _number(first("remaining", "left", "available"))
    used = _number(first("used", "current", "count", "calls"))
    if remaining is None and limit is not None and used is not None:
        remaining = max(0.0, limit - used)
    reset_value = first(
        "reset", "resetat", "resettime", "resetsat", "resetin", "resetafter"
    )
    reset_at = None if reset_value is None else _reset_time(reset_value, now)
    if limit is None and remaining is None and reset_at is None:
        return None
    return RateWindow(
        limit=None if limit is None else int(limit),
        remaining=None if remaining is None else int(remaining),
        reset_at=reset_at,
    )


class UNOAPI:
    def __init__(
        self,
        endpoint,
        field_mapping,
        *,
        basketball_direct_poll_interval=5.0,
        basketball_main_correction_threshold=1.25,
        basketball_shot_correction_threshold=1.25,
    ):
        """Create an UNO client.

        The optional basketball tuning values are intentionally keyword-only.
        Defaults preserve the historic production behavior.
        """
        if basketball_direct_poll_interval <= 0:
            raise ValueError("direct poll interval must be positive")
        if basketball_main_correction_threshold <= 0:
            raise ValueError("main correction threshold must be positive")
        if basketball_shot_correction_threshold <= 0:
            raise ValueError("shot correction threshold must be positive")
        self.endpoint = endpoint
        self.field_mapping = field_mapping
        self.basketball_direct_poll_interval = float(basketball_direct_poll_interval)
        self.basketball_main_correction_threshold = float(
            basketball_main_correction_threshold
        )
        self.basketball_shot_correction_threshold = float(
            basketball_shot_correction_threshold
        )
        self.running = False
        self.basketball = False
        self.basketball_dry_run = False
        self.basketball_clock_correction = False
        self.basketball_direct_clock = False
        self._direct_samples = (None, None)
        self._direct_last_poll = None
        self._basketball = BasketballSync()
        self._clock_revision = {}
        self._clock_recovery = threading.Event()
        self._budget = CallBudget()
        self._period_ack = None
        self._estimate = ClockEstimate()
        self._shot_estimate = ClockEstimate()
        self._source_shot = None
        self._source_clock = None
        self._source_running = None
        self._source_seen = None
        self._stopped_since = None
        self._last_correction = None
        self._last_api_latency = None
        self.update_same = fetch_data("scoresight.json", "uno_send_same", False)
        subscribe_to_data("scoresight.json", "uno_send_same", self.set_update_same)
        self.essentials = fetch_data("scoresight.json", "uno_essentials", False)
        subscribe_to_data("scoresight.json", "uno_essentials", self.set_essentials)
        self.uno_essentials_id = fetch_data("scoresight.json", "uno_essentials_id", "")
        subscribe_to_data(
            "scoresight.json", "uno_essentials_id", self.set_uno_essentials_id
        )
        self._session = requests.Session()  # used only by the worker thread
        # the limits the last response reported; written by the worker thread
        self._quota = UnoQuota()
        self._quota_lock = threading.Lock()
        self._worker = OutputWorker(
            "UNO",
            self._send_payload,
            retry_on=(requests.ConnectionError, requests.Timeout),
            priority=self._send_priority,
        )

    def _send_priority(self, key):
        if not self.basketball:
            return 0
        return {
            "SetPeriod": 0,
            "game-clock": 1,
            "shot-reset": 2,
            "shot-clock": 3,
            "clock-correction": 4,
            "direct-clock-sync": 6,
        }.get(key, 5)

    def set_basketball(self, enabled):
        enabled = bool(enabled)
        if enabled == self.basketball:
            return
        self.reset_basketball()
        self.basketball = enabled
        self._set_quota(self.quota())

    def reset_basketball(self):
        self._worker.clear()
        self._basketball.reset()
        self._clock_revision.clear()
        self._period_ack = None
        self._clock_recovery.clear()
        self._estimate = ClockEstimate()
        self._shot_estimate = ClockEstimate()
        self._source_shot = None
        self._source_clock = self._source_running = self._source_seen = None
        self._stopped_since = self._last_correction = None
        self._direct_samples = (None, None)
        self._direct_last_poll = None

    def set_basketball_direct_clock(self, enabled):
        self.basketball_direct_clock = bool(enabled)
        self._clock_revision.pop("direct-clock-sync", None)
        self._direct_last_poll = None
        self._direct_samples = (None, None)
        if enabled:
            self.set_basketball_clock_correction(False)

    def set_basketball_clock_correction(self, enabled):
        self.basketball_clock_correction = (
            bool(enabled) and not self.basketball_direct_clock
        )
        self._clock_revision.pop("clock-correction", None)
        self._last_correction = None

    def set_basketball_dry_run(self, enabled):
        if self.basketball_dry_run != bool(enabled):
            self.reset_basketball()
            self.basketball_dry_run = bool(enabled)
            self._worker.reset_status()

    def update_basketball(self, state, detection, raw, clock_readings=None):
        """Use the game's validated values, only when the OCR is still fresh."""
        if not self.running or self.essentials or state.sport != "basketball":
            return
        from game_state import parse_clock, parse_count

        if self._clock_recovery.is_set():
            self._clock_recovery.clear()
            self._basketball.recover()
            for key in ("game-clock", "shot-clock", "shot-reset"):
                self._clock_revision.pop(key, None)

        good = (
            TextDetectionTargetWithResult.ResultState.Success,
            TextDetectionTargetWithResult.ResultState.SameNoChange,
        )
        raw_names = {r.name for r in raw if r.result_state in good}
        readings = {
            r.name: r.result
            for r in detection
            if r.result_state in good and r.name in raw_names and r.result is not None
        }
        fresh = {role for role, name in state.roles.items() if name in readings}
        # The general game engine holds implausible readings for several
        # seconds. For clock motion use fresh OCR directly, with the dedicated
        # countdown validator; scores and periods retain the original filters.
        originals = {r.name: r for r in raw}
        now = time.monotonic()
        raw_values = {}
        for r in raw if clock_readings is None else clock_readings:
            if (
                r.result_state not in good
                or r.name not in raw_names
                or r.result is None
            ):
                continue
            original = originals[r.name]
            captured = getattr(original, "capture_at", None)
            if captured is not None and now - captured > 1.0:
                continue
            # Held values are different objects. Respect an operator's manual
            # hold instead of bypassing it via the original OCR's metadata.
            extras = (getattr(r, "extras", None) or {}) if r is original else {}
            raw_values[r.name] = extras.get("unsmoothed_text", r.result)
        for role, value in (
            ("home_score", state.home),
            ("away_score", state.away),
        ):
            name = state.roles.get(role)
            observed = raw_values.get(name)
            if observed is None or parse_count(str(observed)) != value:
                fresh.discard(role)
        seconds = None
        shot_seconds = None
        for role, maximum in (("clock", 1200), ("shot_clock", 24)):
            fresh.discard(role)
            value = raw_values.get(state.roles.get(role))
            number = parse_clock(str(value)) if value is not None else None
            if (
                number is None
                or not math.isfinite(number)
                or not 0 <= number <= maximum
            ):
                continue
            fresh.add(role)
            if role == "clock":
                seconds = number
            else:
                shot_seconds = number
        previous_period = self._basketball.period
        commands = self._basketball.update(
            state, fresh, shot_seconds, main_seconds=seconds
        )
        motion = self._basketball.main_motion
        if (
            seconds is None
            or motion.candidate is not None
            or motion.start_candidate is not None
            or motion.value is None
        ):
            self._source_running = None
            self._stopped_since = None
        else:
            rounded = math.ceil(motion.value)
            if (
                rounded != self._source_clock
                or self._source_running is not False
                or motion.running is not False
            ):
                self._stopped_since = now
            self._source_clock = rounded
            self._source_running = motion.running
            self._source_seen = now
        shot_motion = self._basketball.shot_motion
        self._source_shot = (
            math.ceil(shot_motion.value)
            if shot_seconds is not None
            and shot_motion.value is not None
            and shot_motion.candidate is None
            and shot_motion.start_candidate is None
            else None
        )
        for command in commands:
            if command.name == "SetPeriod":
                self._worker.clear()
                self._clock_revision.clear()
                self._period_ack = None
                self._estimate = ClockEstimate()
                self._shot_estimate = ClockEstimate()
                self._last_correction = None
            name = command.name
            if name in ("StartGameClock", "StopGameClock"):
                self._clock_revision.pop("shot-clock", None)
                if name == "StartGameClock":
                    self._clock_revision.pop("clock-correction", None)
                key = "game-clock"
            elif name in ("StartShotClock", "StopShotClock"):
                key = "shot-clock"
            elif name in ("ResetShotClockFull", "ResetShotClockReduced"):
                key = "shot-reset"
            else:
                key = name
            payload = {"command": name}
            if command.value is not None:
                payload["value"] = command.value
            stamp = time.monotonic()
            self._clock_revision[key] = stamp
            payload["_revision"] = stamp
            payload["_period"] = self._basketball.period
            if (
                name == "SetPeriod"
                and self.basketball_clock_correction
                and previous_period is not None
            ):
                minutes = 10 if self._basketball.period <= 4 else 5
                payload["_steps"] = (command,) + period_clock_plan(minutes)
                payload["_target_seconds"] = minutes * 60
            self._worker.submit(key, payload)
        if self.basketball_direct_clock:
            self._direct_samples = (
                self._direct_sample(
                    motion, seconds, state.roles.get("clock"), originals, now
                ),
                self._direct_sample(
                    shot_motion,
                    shot_seconds,
                    state.roles.get("shot_clock"),
                    originals,
                    now,
                ),
            )
            self._maybe_direct_clock(now)
        else:
            self._maybe_correct_clock(now, self._source_shot)

    @staticmethod
    def _direct_sample(motion, seconds, name, originals, now):
        if (
            seconds is None
            or motion.value != seconds
            or not isinstance(motion.running, bool)
            or motion.candidate is not None
            or motion.start_candidate is not None
        ):
            return None
        captured = getattr(originals.get(name), "capture_at", None)
        return DirectClockSample(
            seconds, motion.running, now if captured is None else captured
        )

    def _maybe_direct_clock(self, now):
        period = self._basketball.period
        main, _ = self._direct_samples
        if (
            not self.basketball_direct_clock
            or period is None
            or self._period_ack != period
            or main is None
            or main.remaining_ms(now) is None
            or (
                self._direct_last_poll is not None
                and now - self._direct_last_poll < self.basketball_direct_poll_interval
            )
        ):
            return
        self._direct_last_poll = now
        self._clock_revision["direct-clock-sync"] = now
        self._worker.submit(
            "direct-clock-sync",
            {"_revision": now, "_period": period},
        )

    def _direct_current(self, payload, endpoint):
        stamp = payload["_revision"]
        return (
            self.running
            and self.basketball
            and self.basketball_direct_clock
            and not self.basketball_dry_run
            and self.endpoint == endpoint
            and self._period_ack == payload["_period"] == self._basketball.period
            and self._clock_revision.get("direct-clock-sync") == stamp
            and time.monotonic() - stamp <= 2
            and all(
                # Equal timestamps can represent distinct events on Windows.
                # Optional corrections must yield to ambiguous transitions.
                self._clock_revision.get(key, float("-inf")) < stamp
                for key in ("game-clock", "shot-clock", "shot-reset", "SetPeriod")
            )
            and not any(
                key in self._worker.pending()
                for key in ("game-clock", "shot-clock", "shot-reset", "SetPeriod")
            )
        )

    def _direct_request(self, method, url, endpoint, **kwargs):
        # Count reads AND writes conservatively. Leave eight burst calls
        # available for essential clock/score commands; never queue a stale
        # optional correction behind a rate-limit wait.
        quota = self.quota()
        limit = min(quota.burst.limit or 45, 45) if quota.burst else 45
        daily = min(quota.daily.limit or 10000, 10000) if quota.daily else 10000
        if (
            self._budget.delay(max(1, limit - 8), max(1, daily - 100)) > 0
            or self._reset_delay()
            or (
                quota.burst
                and quota.burst.remaining is not None
                and quota.burst.remaining <= 8
            )
            or (
                quota.daily
                and quota.daily.remaining is not None
                and quota.daily.remaining <= 100
            )
        ):
            raise SendSkipped()
        self._budget.record()
        try:
            response = method(url, timeout=(0.5, 0.8), allow_redirects=False, **kwargs)
        except (requests.ConnectionError, requests.Timeout):
            # No retry of an optional poll; the next fresh OCR can schedule
            # another. Avoid holding up the existing start/stop commands.
            raise OutputError("UNO direct clock connection failed") from None
        self.check_rate_limits(response.headers, endpoint)
        if response.status_code == 429 or response.status_code >= 500:
            from output_worker import retry_after_seconds

            raise RetryLater(
                f"UNO direct clock HTTP {response.status_code}",
                delay=retry_after_seconds(response.headers.get("Retry-After")),
                status_code=response.status_code,
            )
        if not 200 <= response.status_code < 300:
            raise OutputError(
                f"UNO direct clock HTTP {response.status_code}",
                status_code=response.status_code,
            )
        return response

    def _send_direct_clock(self, payload):
        endpoint = self.endpoint
        if self.basketball_dry_run:
            logger.info("UNO direct clock dry run: no GET or PATCH sent")
            return
        if not self._direct_current(payload, endpoint):
            raise SendSkipped()
        # Only the documented control-app endpoint; do not redirect credentials.
        from urllib.parse import urlsplit

        parsed = urlsplit(endpoint)
        official_endpoint = (
            parsed.scheme == "https"
            and parsed.netloc == "app.overlays.uno"
            and parsed.path.startswith("/apiv2/controlapps/")
        )
        local_mock = (
            os.environ.get("SCORESIGHT_ALLOW_UNO_HTTP_MOCK") == "1"
            and parsed.scheme == "http"
            and parsed.hostname in {"127.0.0.1", "localhost"}
        )
        if (
            not (official_endpoint or local_mock)
            or not parsed.path.rstrip("/").endswith("/api")
            or parsed.query
            or parsed.fragment
        ):
            raise OutputError("UNO direct clock requires a control-app API endpoint")
        url = endpoint.rstrip("/")[:-4] + "/control"
        response = self._direct_request(self._session.get, url, endpoint)
        try:
            content = uno_content(response.json(), payload["_period"])
        except (ValueError, TypeError, KeyError):
            raise OutputError(
                "UNO direct clock: incompatible control response"
            ) from None
        if not self._direct_current(payload, endpoint):
            raise SendSkipped()
        main, shot = self._direct_samples
        now = time.monotonic()
        utc = round(time.time() * 1000)
        fields = direct_clock_patch(content, main, shot, now, utc)
        if not fields:
            return
        if not self._direct_current(payload, endpoint):
            raise SendSkipped()
        self._direct_request(
            self._session.patch,
            url,
            endpoint,
            json=[{"subCompositionName": "Content", "payload": fields}],
        )
        logger.info("UNO direct clock: corrected %s", ", ".join(fields))

    def _maybe_correct_clock(self, now, shot_seconds):
        period = self._basketball.period
        if (
            not self.basketball_clock_correction
            or period is None
            or self._period_ack != period
            or self._source_running is not False
            or self._stopped_since is None
            or now - self._stopped_since < 1.8
            or (self._last_correction is not None and now - self._last_correction < 8)
        ):
            return
        estimated = self._estimate.value(now)
        shot_estimated = self._shot_estimate.value(now)
        seconds = self._source_clock
        if seconds is None or seconds <= 0:
            return
        main_drift = (
            estimated is None
            or abs(estimated - seconds) > self.basketball_main_correction_threshold
        )
        shot_drift = (
            shot_seconds is not None
            and 0 < shot_seconds <= 24
            and (
                shot_estimated is None
                or abs(shot_estimated - shot_seconds)
                > self.basketball_shot_correction_threshold
            )
        )
        if main_drift:
            steps = stopped_clock_plan(
                seconds,
                10 if period <= 4 else 5,
                shot_seconds if shot_drift else None,
            )
        elif shot_drift:
            steps = (
                Command("SetShotClockSeconds", str(shot_seconds)),
                Command("ResetShotClock"),
            )
        else:
            return
        if not steps:
            return
        self._last_correction = now
        self._clock_revision["clock-correction"] = now
        self._worker.submit(
            "clock-correction",
            {
                "command": steps[0].name,
                "_steps": steps,
                "_revision": now,
                "_period": period,
                "_target_seconds": seconds,
                "_target_shot": shot_seconds if shot_drift else None,
            },
        )

    def check_basketball_source(self, now):
        """Called by the GUI status timer even if the video stops producing frames."""
        if (
            self.basketball
            and self.running
            and self._basketball.running is True
            and self._source_seen is not None
            and now - self._source_seen > 3
        ):
            self._source_running = None
            self._direct_samples = (None, None)
            self._clock_revision.pop("direct-clock-sync", None)
            self._basketball.running = self._basketball.shot_running = False
            for key in ("shot-clock", "shot-reset", "clock-correction"):
                self._clock_revision.pop(key, None)
            self._clock_revision["game-clock"] = now
            self._worker.submit(
                "game-clock",
                {
                    "command": "StopGameClock",
                    "_revision": now,
                    "_period": self._basketball.period,
                },
            )

    def set_update_same(self, update_same):
        self.update_same = update_same

    def set_essentials(self, essentials):
        self.essentials = essentials
        if essentials and self.basketball:
            self.set_basketball(False)

    def set_uno_essentials_id(self, uno_essentials_id):
        self.uno_essentials_id = uno_essentials_id

    def set_field_mapping(self, field_mapping):
        logger.debug(f"Setting UNO field mapping: {field_mapping}")
        self.field_mapping = field_mapping

    def set_endpoint(self, endpoint):
        """Send to another API URL from now on. The field mapping and the running
        state are kept; commands not sent yet go to the new URL."""
        if endpoint == self.endpoint:
            return
        if self.basketball:
            self.reset_basketball()
        self.endpoint = endpoint
        # the status (and the errors logged) are about the new URL, which may
        # be another account with other limits
        self._set_quota(UnoQuota())
        self._worker.reset_status()

    def update_uno(
        self,
        detection: list[TextDetectionTargetWithResult],
        resend_unchanged: Container[str] = (),
    ):
        """Queue the new values of the mapped fields. Never blocks.
        The boxes named in resend_unchanged also send an unchanged value (as
        "Also resend unchanged values" does for every box), e.g. after the outputs were paused."""
        if not self.running:
            return

        if self.basketball:
            return

        if not self.field_mapping:
            logger.debug("Field mapping is not set")
            return

        for target in detection:
            send = target.result_state == (
                TextDetectionTargetWithResult.ResultState.Success
            ) or (
                target.result_state
                == TextDetectionTargetWithResult.ResultState.SameNoChange
                and (self.update_same or target.name in resend_unchanged)
            )
            if send and target.name in self.field_mapping:
                uno_command = self.field_mapping[target.name]
                if uno_command:
                    self.send_uno_command(uno_command, target.result)

    def payload_for(self, command, value) -> dict:
        if not self.essentials:
            return {"command": command, "value": value}
        return {
            "command": "SetOverlayContentField",
            "value": value,
            "fieldId": command,
            "id": self.uno_essentials_id,
        }

    def send_uno_command(self, command, value):
        """Queue command with value for sending in the background."""
        self._worker.submit(command, self.payload_for(command, value))

    def _send_payload(self, command, payload) -> None:
        # runs on the worker thread
        if command == "direct-clock-sync":
            self._send_direct_clock(payload)
            return
        if "_steps" in payload:
            self._send_clock_plan(command, payload)
            return
        endpoint = self.endpoint
        smart = "_revision" in payload
        revision = payload.get("_revision")
        period = payload.get("_period")
        group = payload.get("_group", False)
        target = payload.get("_target_seconds")
        shot_target = payload.get("_target_shot")
        if smart:
            if self._clock_revision.get(command) != revision:
                raise SendSkipped()
            if command != "SetPeriod" and (
                period is None or self._period_ack != period
            ):
                raise SendSkipped()
            if (
                payload["command"]
                in (
                    "StartGameClock",
                    "StartShotClock",
                    "ResetShotClockFull",
                    "ResetShotClockReduced",
                )
                and time.monotonic() - revision > 3
            ):
                self._clock_recovery.set()
                raise SendSkipped()
            if self.basketball_dry_run:
                logger.info(
                    "UNO basketball dry run: %s %s",
                    payload["command"],
                    payload.get("value", ""),
                )
                self._ack_basketball(
                    command,
                    payload["command"],
                    period,
                    revision,
                    group,
                    target,
                    shot_target=shot_target,
                )
                return
            quota = self.quota()
            limit = min(quota.burst.limit or 45, 45) if quota.burst else 45
            daily = min(quota.daily.limit or 10000, 10000) if quota.daily else 10000
            delay = max(self._budget.delay(limit, daily), self._reset_delay() or 0)
            if delay > 0:
                raise RetryLater("UNO local request budget", delay=delay)
            self._budget.record()
            payload = {k: v for k, v in payload.items() if not k.startswith("_")}
        requested_at = time.monotonic()
        try:
            response = self._session.put(endpoint, json=payload, timeout=HTTP_TIMEOUT)
        except (requests.ConnectionError, requests.Timeout):
            if smart:
                raise requests.ConnectionError("UNO connection failed") from None
            raise
        received_at = time.monotonic()
        if smart:
            self._last_api_latency = received_at - requested_at
        headers = getattr(response, "headers", None) or {}
        self.check_rate_limits(headers, endpoint)
        try:
            if smart and not 200 <= response.status_code < 300:
                if response.status_code == 429:
                    from output_worker import retry_after_seconds

                    raise RetryLater(
                        "UNO HTTP 429",
                        delay=retry_after_seconds(headers.get("Retry-After")),
                    )
                if response.status_code >= 500:
                    raise RetryLater(
                        f"UNO {payload['command']} HTTP {response.status_code}",
                        delay=0.5,
                        status_code=response.status_code,
                    )
                raise OutputError(
                    f"UNO {payload['command']} returned HTTP {response.status_code}",
                    status_code=response.status_code,
                )
            check_http_response(response, f"UNO {command}")
        except RetryLater as e:
            # keep the value (the worker does) and send it when the limit resets
            delay = e.delay
            if delay is None:
                delay = self._reset_delay()
            raise RetryLater(str(e), delay=delay, status_code=e.status_code) from None
        if smart and payload["command"] in ("StartGameClock", "StartShotClock"):
            try:
                body = response.json()
            except ValueError:
                body = response.text
            if "expired" in str(body).lower():
                raise OutputError("UNO clock expired; adjust its time manually")
        if smart:
            self._ack_basketball(
                command,
                payload["command"],
                period,
                revision,
                group,
                target,
                acknowledged_at=(requested_at + received_at) / 2,
                shot_target=shot_target,
            )
            logger.debug(
                "UNO basketball: %s confirmed; HTTP %.0f ms; queue + HTTP %.0f ms",
                payload["command"],
                (received_at - requested_at) * 1000,
                (received_at - revision) * 1000,
            )
        else:
            logger.debug("Successfully sent %s to UNO API", command)

    def _ack_basketball(
        self,
        key,
        name,
        period,
        revision,
        group,
        target,
        acknowledged_at=None,
        shot_target=None,
    ):
        if self._clock_revision.get(key) != revision:
            return
        now = time.monotonic() if acknowledged_at is None else acknowledged_at
        if name == "SetPeriod":
            self._estimate = ClockEstimate()
            self._shot_estimate = ClockEstimate()
            if not group:
                self._period_ack = period
        elif name == "ResetGameClock" and target is not None:
            self._estimate = ClockEstimate(target)
            self._shot_estimate = self._shot_estimate.stop(now)
        elif name == "StartGameClock":
            if self._estimate.started is None:
                self._shot_estimate = self._shot_estimate.start(now)
            self._estimate = self._estimate.start(now)
        elif name == "StartShotClock":
            self._estimate = self._estimate.start(now)
            self._shot_estimate = self._shot_estimate.start(now)
        elif name == "StopGameClock":
            self._estimate = self._estimate.stop(now)
            self._shot_estimate = self._shot_estimate.stop(now)
        elif name == "StopShotClock":
            self._shot_estimate = self._shot_estimate.stop(now)
        elif name in ("ResetShotClockFull", "ResetShotClockReduced", "ResetShotClock"):
            seconds = {
                "ResetShotClockFull": 24,
                "ResetShotClockReduced": 14,
                "ResetShotClock": shot_target,
            }[name]
            self._shot_estimate = ClockEstimate(seconds)
            if self._estimate.started is not None:
                self._shot_estimate = self._shot_estimate.start(now)

    def _send_clock_plan(self, key, payload):
        """One worker owns the ordered plan; retries resume at the failed step."""
        revision = payload["_revision"]
        period = payload["_period"]
        steps = payload["_steps"]
        while payload.get("_cursor", 0) < len(steps):
            if self._clock_revision.get(key) != revision:
                raise SendSkipped()
            if key == "clock-correction" and (
                not self.basketball_clock_correction
                or self._source_running is not False
                or self._source_seen is None
                or time.monotonic() - self._source_seen > 3
                or self._source_clock != payload["_target_seconds"]
                or (
                    payload.get("_target_shot") is not None
                    and self._source_shot != payload["_target_shot"]
                )
            ):
                raise SendSkipped()
            step = steps[payload.get("_cursor", 0)]
            item = {
                "command": step.name,
                "_revision": revision,
                "_period": period,
                "_group": True,
                "_target_seconds": payload["_target_seconds"],
                "_target_shot": payload.get("_target_shot"),
            }
            if step.value is not None:
                item["value"] = step.value
            self._send_payload(key, item)
            payload["_cursor"] = payload.get("_cursor", 0) + 1
        if key == "SetPeriod" and self._clock_revision.get(key) == revision:
            self._period_ack = period

    def check_rate_limits(self, headers, endpoint=None):
        """Remember the limits the response reports, and space out the calls
        to stay under the per-minute limit. endpoint: the URL the response
        came from (if the URL changed since, its limits no longer apply)."""
        now = time.time()
        burst = parse_rate_window(headers.get(BURST_CALLS_HEADER), now)
        daily = parse_rate_window(headers.get(DAILY_CALLS_HEADER), now)
        if burst is None and daily is None:
            return
        logger.debug("UNO rate limits: burst %s, daily %s", burst, daily)
        with self._quota_lock:
            if endpoint is not None and endpoint != self.endpoint:
                return  # an answer from the URL there was before
            self._set_quota_locked(
                UnoQuota(
                    burst=burst or self._quota.burst, daily=daily or self._quota.daily
                )
            )

    def _set_quota(self, quota: UnoQuota) -> None:
        with self._quota_lock:
            self._set_quota_locked(quota)

    def _set_quota_locked(self, quota: UnoQuota) -> None:
        self._quota = quota
        burst = quota.burst
        limit = burst.limit if burst is not None else None
        if self.basketball:
            self._worker.min_interval = 0.15
        else:
            self._worker.min_interval = BURST_WINDOW_S / limit if limit else 0.0

    def _reset_delay(self) -> float | None:
        """Seconds until a used-up limit starts over, from the last headers."""
        now = time.time()
        quota = self.quota()
        waits = [
            window.reset_in(now)
            for window in (quota.burst, quota.daily)
            if window is not None
            and window.remaining is not None
            and window.remaining <= 0
            and window.reset_at is not None
        ]
        if not waits:
            return None
        return min(max(waits), MAX_RETRY_AFTER)

    def quota(self) -> UnoQuota:
        """The limits the last response reported (thread-safe)."""
        with self._quota_lock:
            return self._quota

    def start(self):
        if self.basketball:
            self.reset_basketball()
        self.running = True

    def stop(self):
        self.running = False
        self.reset_basketball()
        self._worker.reset_status()

    def status(self):
        """The sending's WorkerStatus (see output_worker)."""
        return self._worker.status()

    def close(self):
        """Stop sending and unsubscribe from settings changes."""
        self.stop()
        unsubscribe_from_data("scoresight.json", "uno_send_same", self.set_update_same)
        unsubscribe_from_data("scoresight.json", "uno_essentials", self.set_essentials)
        unsubscribe_from_data(
            "scoresight.json", "uno_essentials_id", self.set_uno_essentials_id
        )
        self._worker.stop()
