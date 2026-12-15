"""No live UNO URL: exercise the sender using deterministic HTTP responses."""

import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests

import uno_output
from output_worker import OutputError, RetryLater, SendSkipped
from uno_basketball_sync import (
    ClockEstimate,
    DirectClockSample,
    Command,
    period_clock_plan,
    stopped_clock_plan,
)


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr(uno_output, "fetch_data", lambda file, key, default: default)
    monkeypatch.setattr(uno_output, "subscribe_to_data", lambda *args: None)
    monkeypatch.setattr(uno_output, "unsubscribe_from_data", lambda *args: None)
    uno = uno_output.UNOAPI("https://example.invalid/api", {})
    uno.set_basketball(True)
    uno.start()
    uno._session = Mock()
    uno._session.put.return_value = response()
    yield uno
    uno.close()


def response(status=200, result="ok"):
    result_mock = Mock()
    result_mock.status_code = status
    result_mock.headers = {}
    result_mock.text = result
    result_mock.json.return_value = {"result": result}
    return result_mock


def payload(api, key, name, period=1, value=None, age=0):
    stamp = time.monotonic() - age
    api._clock_revision[key] = stamp
    item = {"command": name, "_revision": stamp, "_period": period}
    if value is not None:
        item["value"] = value
    return item


def names(api):
    return [call.kwargs["json"]["command"] for call in api._session.put.call_args_list]


def test_period_ack_barrier_and_wire_payload(api):
    score = payload(api, "SetScoreTeam1", "SetScoreTeam1", value="25")
    with pytest.raises(SendSkipped):
        api._send_payload("SetScoreTeam1", score)
    api._session.put.assert_not_called()
    period = payload(api, "SetPeriod", "SetPeriod", value="q1")
    api._send_payload("SetPeriod", period)
    api._send_payload("SetScoreTeam1", score)
    assert api._period_ack == 1
    assert names(api) == ["SetPeriod", "SetScoreTeam1"]
    assert api._session.put.call_args.kwargs["json"] == {
        "command": "SetScoreTeam1",
        "value": "25",
    }


def test_expired_and_superseded_clock_commands(api):
    api._period_ack = 1
    old = payload(api, "game-clock", "StartGameClock", age=4)
    with pytest.raises(SendSkipped):
        api._send_payload("game-clock", old)
    assert api._clock_recovery.is_set()
    stop = payload(api, "game-clock", "StopGameClock", age=8)
    with pytest.raises(SendSkipped):
        api._send_payload("game-clock", old)
    api._send_payload("game-clock", stop)
    assert names(api) == ["StopGameClock"]


def correction(api):
    api._period_ack = 1
    api.basketball_clock_correction = True
    api._source_running = False
    api._source_seen = time.monotonic()
    api._source_clock = 455
    api._source_shot = 17
    item = payload(api, "clock-correction", "StopGameClock")
    item["_steps"] = stopped_clock_plan(455, 10, 17)
    item["_target_seconds"] = 455
    item["_target_shot"] = 17
    return item


def test_correction_resumes_at_failed_http_step(api):
    item = correction(api)
    api._session.put.side_effect = [response(), response(429)]
    with pytest.raises(RetryLater):
        api._send_payload("clock-correction", item)
    assert item["_cursor"] == 1
    api._session.put.side_effect = None
    api._send_payload("clock-correction", item)
    assert names(api) == [
        "StopGameClock",
        "SetClockMinutes",
        "SetClockMinutes",
        "SetClockSeconds",
        "ResetGameClock",
        "SetShotClockSeconds",
        "ResetShotClock",
    ]
    assert api._estimate.seconds == 455
    assert api._shot_estimate.seconds == 17


def test_abort_correction_if_play_resumes(api):
    item = correction(api)

    def resumed(*args, **kwargs):
        api._source_running = True
        return response()

    api._session.put.side_effect = resumed
    with pytest.raises(SendSkipped):
        api._send_payload("clock-correction", item)
    assert names(api) == ["StopGameClock"]


def test_new_period_is_acknowledged_only_after_regulation_reset(api):
    item = payload(api, "SetPeriod", "SetPeriod", period=2, value="q2")
    item["_steps"] = (Command("SetPeriod", "q2"),) + period_clock_plan(10)
    item["_target_seconds"] = 600
    api._session.put.side_effect = [response(), response(429)]
    with pytest.raises(RetryLater):
        api._send_payload("SetPeriod", item)
    assert api._period_ack is None
    api._session.put.side_effect = None
    api._send_payload("SetPeriod", item)
    assert api._period_ack == 2
    assert api._estimate.seconds == 600


def test_budget_counts_actual_attempts(api):
    api._period_ack = 1
    for _ in range(45):
        api._budget.record()
    item = payload(api, "SetScoreTeam1", "SetScoreTeam1", value="25")
    with pytest.raises(RetryLater):
        api._send_payload("SetScoreTeam1", item)
    api._session.put.assert_not_called()


def test_dry_run_never_touches_network(api):
    api.set_basketball_dry_run(True)
    api._send_payload("SetPeriod", payload(api, "SetPeriod", "SetPeriod", value="q1"))
    api._send_payload("clock-correction", correction(api))
    assert api._estimate.seconds == 455
    assert not api._budget.minute
    api._session.put.assert_not_called()


def test_expired_response_is_not_success(api):
    api._period_ack = 1
    api._session.put.return_value = response(result="expired")
    item = payload(api, "game-clock", "StartGameClock")
    with pytest.raises(OutputError, match="expired"):
        api._send_payload("game-clock", item)
    assert api._estimate.started is None


def test_token_is_not_leaked_on_connection_failure(api):
    api._period_ack = 1
    api._session.put.side_effect = requests.ConnectionError("secret-token")
    item = payload(api, "SetScoreTeam1", "SetScoreTeam1", value="25")
    with pytest.raises(requests.ConnectionError) as exc:
        api._send_payload("SetScoreTeam1", item)
    assert "secret-token" not in str(exc.value)


def test_original_mapping_is_preserved(api):
    api.set_basketball(False)
    item = api.payload_for("SetGoalsHome", "3")
    api._send_payload("SetGoalsHome", item)
    assert api._session.put.call_args.kwargs["json"] == item


def test_watchdog_freezes_when_frames_disappear(api, monkeypatch):
    submit = Mock()
    monkeypatch.setattr(api._worker, "submit", submit)
    api._basketball.running = True
    api._basketball.period = 1
    api._source_seen = time.monotonic() - 4
    api.check_basketball_source(time.monotonic())
    assert submit.call_args.args[0] == "game-clock"
    assert submit.call_args.args[1]["command"] == "StopGameClock"
    assert api._basketball.running is False


def test_ocr_fanout_queues_period_before_fields(api, monkeypatch):
    submit = Mock()
    monkeypatch.setattr(api._worker, "submit", submit)
    roles = {"period": "Period", "clock": "Time", "home_score": "Home Score"}
    state = SimpleNamespace(
        sport="basketball",
        roles=roles,
        period=1,
        clock_running=False,
        home=25,
        away=None,
        home_fouls=None,
        away_fouls=None,
    )
    good = uno_output.TextDetectionTargetWithResult.ResultState.Success
    readings = [
        SimpleNamespace(name=name, result=value, result_state=good)
        for name, value in (("Period", "1"), ("Time", "10:00"), ("Home Score", "25"))
    ]
    times = [0.0]
    api._basketball.clock = lambda: times[0]
    for i in range(25):
        times[0] = i / 10
        api.update_basketball(state, readings, readings)
    commands = [call.args[1]["command"] for call in submit.call_args_list]
    assert commands[0] == "SetPeriod"
    assert "SetScoreTeam1" in commands
    assert "StopGameClock" in commands


def test_real_worker_orders_period_and_score(api):
    period = payload(api, "SetPeriod", "SetPeriod", value="q1")
    score = payload(api, "SetScoreTeam1", "SetScoreTeam1", value="25")
    api._worker.submit("SetPeriod", period)
    api._worker.submit("SetScoreTeam1", score)
    assert api._worker.wait_idle(timeout=3)
    assert names(api) == ["SetPeriod", "SetScoreTeam1"]


def test_real_worker_retries_only_failed_plan_step(api):
    item = correction(api)
    api._session.put.side_effect = [response(), response(429)] + [response()] * 5
    api._worker.submit("clock-correction", item)
    assert api._worker.wait_idle(timeout=3)
    assert names(api) == [
        "StopGameClock",
        "SetClockMinutes",
        "SetClockMinutes",
        "SetClockSeconds",
        "ResetGameClock",
        "SetShotClockSeconds",
        "ResetShotClock",
    ]


def test_real_worker_coalesces_clock_while_period_in_flight(api):
    import threading

    entered = threading.Event()
    release = threading.Event()

    def put(*args, **kwargs):
        if kwargs["json"]["command"] == "SetPeriod":
            entered.set()
            assert release.wait(3)
        return response()

    api._session.put.side_effect = put
    api._worker.submit("SetPeriod", payload(api, "SetPeriod", "SetPeriod", value="q1"))
    try:
        assert entered.wait(3)
        api._worker.submit("game-clock", payload(api, "game-clock", "StartGameClock"))
        api._worker.submit("game-clock", payload(api, "game-clock", "StopGameClock"))
    finally:
        release.set()
    assert api._worker.wait_idle(timeout=3)
    assert names(api) == ["SetPeriod", "StopGameClock"]


def test_raw_clock_motion_bypasses_stale_game_state_and_filtered_value(
    api, monkeypatch
):
    submit = Mock()
    monkeypatch.setattr(api._worker, "submit", submit)
    state = SimpleNamespace(
        sport="basketball",
        roles={"period": "Period", "clock": "Time"},
        period=1,
        clock_running=False,
        home=None,
        away=None,
        home_fouls=None,
        away_fouls=None,
    )
    good = uno_output.TextDetectionTargetWithResult.ResultState.Success

    def readings(clock):
        return [
            SimpleNamespace(name="Period", result="1", result_state=good),
            SimpleNamespace(name="Time", result=clock, result_state=good),
        ]

    times = [0.0]
    api._basketball.clock = lambda: times[0]
    filtered = readings("10:00")
    for i in range(31):
        times[0] = i / 10
        api.update_basketball(state, filtered, filtered)
    for i in range(1, 31):
        times[0] = 3 + i / 10
        raw = readings(f"09:{60 - i // 10:02d}") if i >= 10 else filtered
        api.update_basketball(state, filtered, raw)
    commands = [call.args[1]["command"] for call in submit.call_args_list]
    assert commands.count("StartGameClock") == 1
    assert commands.count("StopGameClock") == 1
    assert api._source_running is True
    assert api._source_clock == 597


def test_real_worker_prioritizes_clock_over_pending_score(api):
    import threading

    entered = threading.Event()
    release = threading.Event()

    def put(*args, **kwargs):
        if kwargs["json"]["command"] == "SetPeriod":
            entered.set()
            assert release.wait(3)
        return response()

    api._session.put.side_effect = put
    api._worker.submit("SetPeriod", payload(api, "SetPeriod", "SetPeriod", value="q1"))
    try:
        assert entered.wait(3)
        api._worker.submit(
            "SetScoreTeam1", payload(api, "SetScoreTeam1", "SetScoreTeam1", value="25")
        )
        api._worker.submit("game-clock", payload(api, "game-clock", "StartGameClock"))
        api._worker.submit(
            "shot-reset", payload(api, "shot-reset", "ResetShotClockFull")
        )
    finally:
        release.set()
    assert api._worker.wait_idle(timeout=3)
    assert names(api) == [
        "SetPeriod",
        "StartGameClock",
        "ResetShotClockFull",
        "SetScoreTeam1",
    ]


def test_independent_shot_correction_does_not_reset_game_clock(api, monkeypatch):
    submit = Mock()
    monkeypatch.setattr(api._worker, "submit", submit)
    now = time.monotonic()
    api._basketball.period = api._period_ack = 1
    api.basketball_clock_correction = True
    api._source_running = False
    api._source_seen = now
    api._stopped_since = now - 2
    api._source_clock = 455
    api._source_shot = 17
    api._estimate = ClockEstimate(455)
    api._shot_estimate = ClockEstimate(15)
    api._maybe_correct_clock(now, 17)
    key, plan = submit.call_args.args
    assert key == "clock-correction"
    assert plan["_steps"] == (
        Command("SetShotClockSeconds", "17"),
        Command("ResetShotClock"),
    )
    api._send_clock_plan(key, plan)
    assert names(api) == ["SetShotClockSeconds", "ResetShotClock"]
    assert api._estimate.seconds == 455
    assert api._shot_estimate.seconds == 17


def test_server_503_is_retryable(api):
    api._period_ack = 1
    api._session.put.return_value = response(503)
    item = payload(api, "game-clock", "StartGameClock")
    with pytest.raises(RetryLater) as exc:
        api._send_payload("game-clock", item)
    assert exc.value.status_code == 503
    assert api._estimate.started is None


def test_clock_sync_uses_pre_smoothing_value_but_respects_manual_hold(api, monkeypatch):
    submit = Mock()
    monkeypatch.setattr(api._worker, "submit", submit)
    state = SimpleNamespace(
        sport="basketball",
        roles={"period": "Period", "clock": "Time"},
        period=1,
        clock_running=False,
        home=None,
        away=None,
        home_fouls=None,
        away_fouls=None,
    )
    good = uno_output.TextDetectionTargetWithResult.ResultState.Success
    period = SimpleNamespace(name="Period", result="1", result_state=good)
    times = [0.0]
    api._basketball.clock = lambda: times[0]

    def frame(at, unsmoothed, held=False, stale=False):
        times[0] = at
        source = SimpleNamespace(
            name="Time",
            result="10:00",
            result_state=good,
            extras={"unsmoothed_text": unsmoothed},
            capture_at=time.monotonic() - (2 if stale else 0),
        )
        raw = [period, source]
        followed = (
            [period, SimpleNamespace(name="Time", result="10:00", result_state=good)]
            if held
            else raw
        )
        api.update_basketball(state, followed, raw, clock_readings=followed)

    for i in range(31):
        frame(i / 10, "10:00")
    frame(3.1, "09:59", held=True)
    frame(3.2, "09:59", held=True)
    frame(3.3, "09:59", stale=True)
    frame(3.4, "09:59", stale=True)
    assert api._basketball.running is False
    frame(3.5, "09:59")
    frame(3.6, "09:59")
    assert api._basketball.running is True
    assert api._source_clock == 599
    commands = [call.args[1]["command"] for call in submit.call_args_list]
    assert commands.count("StartGameClock") == 1


def direct_setup(api):
    api.set_endpoint("https://app.overlays.uno/apiv2/controlapps/test/api")
    api.set_basketball_direct_clock(True)
    api._basketball.period = api._period_ack = 4
    now = time.monotonic()
    utc = round(time.time() * 1000)
    api._direct_samples = (
        DirectClockSample(452, True, now),
        DirectClockSample(17, True, now),
    )
    api._clock_revision["direct-clock-sync"] = now
    content = {
        "GameState": "q4",
        "ClockSource": "clock",
        "MatchTimeMinutes": 10,
        "MatchTimeSeconds": 0,
        "QuarterDuration": 600,
        "ShotTimeSeconds": 24,
        "MatchTime": {"UTC": utc, "isRunning": True, "value": 145000},
        "ShotTime": {"UTC": utc, "isRunning": True, "value": 4000},
    }
    read = response()
    read.json.return_value = [{"subCompositionName": "Content", "payload": content}]
    api._session.get.return_value = read
    api._session.patch.return_value = response()
    return {"_revision": now, "_period": 4}


def test_direct_readback_and_patch_both_clocks(api):
    item = direct_setup(api)
    api._send_payload("direct-clock-sync", item)
    api._session.get.assert_called_once()
    api._session.patch.assert_called_once()
    assert api._session.get.call_args.args[0].endswith("/control")
    fields = api._session.patch.call_args.kwargs["json"][0]["payload"]
    assert set(fields) == {"MatchTime", "ShotTime"}
    assert fields["MatchTime"]["isRunning"] is True
    assert abs(fields["MatchTime"]["value"] - 148000) < 1000
    assert abs(fields["ShotTime"]["value"] - 7000) < 1000
    assert len(api._budget.minute) == 2
    api._session.put.assert_not_called()


@pytest.mark.parametrize("key", ["game-clock", "shot-clock", "shot-reset", "SetPeriod"])
@pytest.mark.parametrize("offset", [0.0, 0.001])
def test_direct_clock_aborts_on_new_transition_during_get(api, key, offset):
    item = direct_setup(api)

    def get(*args, **kwargs):
        # Model both distinct events sharing one clock tick and a later tick.
        api._clock_revision[key] = item["_revision"] + offset
        return api._session.get.return_value

    api._session.get.side_effect = get
    with pytest.raises(SendSkipped):
        api._send_payload("direct-clock-sync", item)
    api._session.get.assert_called_once()
    api._session.patch.assert_not_called()


def test_direct_clock_allows_an_older_acknowledged_transition(api):
    item = direct_setup(api)
    api._clock_revision["game-clock"] = item["_revision"] - 0.001
    api._send_payload("direct-clock-sync", item)
    api._session.patch.assert_called_once()


def test_direct_clock_dry_run_and_reserved_budget(api):
    item = direct_setup(api)
    api.basketball_dry_run = True
    api._send_payload("direct-clock-sync", item)
    api._session.get.assert_not_called()
    api._session.patch.assert_not_called()
    api.basketball_dry_run = False
    for _ in range(37):
        api._budget.record()
    with pytest.raises(SendSkipped):
        api._send_payload("direct-clock-sync", item)
    api._session.get.assert_not_called()


def test_direct_clock_never_uses_experimental_duration_setters(api):
    api.set_basketball_clock_correction(True)
    api.set_basketball_direct_clock(True)
    assert not api.basketball_clock_correction
    api.set_basketball_clock_correction(True)
    assert not api.basketball_clock_correction


def test_uno_tuning_defaults_preserve_legacy_values():
    api = uno_output.UNOAPI("https://example.invalid/api", {})
    assert api.basketball_direct_poll_interval == 5.0
    assert api.basketball_main_correction_threshold == 1.25
    assert api.basketball_shot_correction_threshold == 1.25
    api.close()


def test_uno_tuning_values_are_keyword_only_and_validated():
    api = uno_output.UNOAPI(
        "https://example.invalid/api",
        {},
        basketball_direct_poll_interval=2,
        basketball_main_correction_threshold=1,
        basketball_shot_correction_threshold=0.75,
    )
    assert api.basketball_direct_poll_interval == 2.0
    assert api.basketball_main_correction_threshold == 1.0
    assert api.basketball_shot_correction_threshold == 0.75
    api.close()
    with pytest.raises(ValueError):
        uno_output.UNOAPI(
            "https://example.invalid/api", {}, basketball_direct_poll_interval=0
        )
