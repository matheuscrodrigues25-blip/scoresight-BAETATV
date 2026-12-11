from types import SimpleNamespace

from uno_basketball_sync import (
    BasketballSync,
    CallBudget,
    ClockEstimate,
    CountdownMotion,
    DirectClockSample,
    direct_clock_patch,
    uno_content,
    Command,
    period_clock_plan,
    stopped_clock_plan,
)


def state(**kwargs):
    values = dict(
        period=1,
        clock_running=False,
        home=25,
        away=32,
        home_fouls=2,
        away_fouls=3,
    )
    values.update(kwargs)
    return SimpleNamespace(**values)


FRESH = {
    "period",
    "clock",
    "shot_clock",
    "home_score",
    "away_score",
    "home_fouls",
    "away_fouls",
}


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


def pair(sync, value=None, shot=24, fresh=FRESH):
    value = state() if value is None else value
    return sync.update(value, fresh, shot) + sync.update(value, fresh, shot)


def setup_running():
    clock = Clock()
    sync = BasketballSync(clock)
    pair(sync)
    pair(sync)
    clock.now += 0.5
    assert Command("StartGameClock") in pair(sync, state(clock_running=True), 23)
    return sync, clock


def test_initial_and_no_repeated_ticks():
    sync = BasketballSync()
    assert not sync.update(state(), FRESH, 24)
    commands = sync.update(state(), FRESH, 24)
    assert Command("SetPeriod", "q1") in commands
    commands = sync.update(state(), FRESH, 24)
    assert Command("SetScoreTeam1", "25") in commands
    assert not sync.update(state(), FRESH, 24)


def test_reject_invalid_fouls_and_missing_fields():
    sync = BasketballSync()
    for _ in range(3):
        commands = sync.update(state(home_fouls=580), FRESH, 99)
        assert all(c.name != "SetFoulsTeam1" for c in commands)
    assert not sync.update(state(home=99), set(), None)


def test_clock_and_reset():
    sync, clock = setup_running()
    # Simulate each tick instead of a long gap without OCR.
    for shot in range(22, 9, -1):
        clock.now += 1
        pair(sync, state(clock_running=True), shot)
    clock.now += 0.2
    commands = pair(sync, state(clock_running=True), 14)
    assert Command("ResetShotClockReduced") in commands
    assert Command("StartGameClock") not in commands
    assert Command("ResetShotClockFull") in pair(sync, state(clock_running=True), 24)


def test_period_overtime():
    sync = BasketballSync()
    sync.update(state(period=5), FRESH, 24)
    assert Command("SetPeriod", "ot1") in sync.update(state(period=5), FRESH, 24)


def test_natural_countdown_and_downward_reset():
    sync, clock = setup_running()
    for shot in range(22, 13, -1):
        clock.now += 1
        assert Command("ResetShotClockReduced") not in pair(
            sync, state(clock_running=True), shot
        )
    pair(sync, state(clock_running=True), 24)
    clock.now += 0.4
    assert Command("ResetShotClockReduced") in pair(sync, state(clock_running=True), 14)


def test_score_digit_loss_and_manual_correction():
    clock = Clock()
    sync = BasketballSync(clock)
    pair(sync)
    pair(sync)
    assert not pair(sync, state(away=3))
    clock.now = 1
    assert not pair(sync, state(away=32))
    assert not pair(sync, state(away=3))
    clock.now = 4.1
    assert Command("SetScoreTeam2", "3") in pair(sync, state(away=3))


def test_independent_shot_stop_start():
    sync, clock = setup_running()
    clock.now += 1
    pair(sync, state(clock_running=True), 22)
    clock.now += 1.9
    assert Command("StopShotClock") in pair(sync, state(clock_running=True), 22)
    clock.now += 1
    assert Command("StartShotClock") in pair(sync, state(clock_running=True), 21)


def test_missing_clock_freezes_after_timeout():
    sync, clock = setup_running()
    clock.now += 3.1
    commands = pair(sync, state(clock_running=True), None, {"period"})
    assert Command("StopGameClock") in commands
    assert Command("StartGameClock") not in commands
    assert Command("StartGameClock") in pair(sync, state(clock_running=True), 22)


def test_budget_rolling_minute_and_day():
    clock = Clock()
    budget = CallBudget(clock)
    for _ in range(45):
        assert budget.delay() == 0
        budget.record()
    assert budget.delay() == 60
    clock.now = 59.5
    assert budget.delay() == 0.5
    clock.now = 60
    assert budget.delay() == 0
    assert budget.delay(day_limit=45) == 86340
    clock.now = 86400
    assert budget.delay(day_limit=45) == 0


def test_lower_server_quota():
    clock = Clock()
    budget = CallBudget(clock)
    for _ in range(4):
        budget.record()
        clock.now += 1
    assert budget.delay(minute_limit=2) == 58


def test_correction_sequence_and_zero():
    assert stopped_clock_plan(455, 10, 17) == (
        Command("StopGameClock"),
        Command("SetClockMinutes", "7"),
        Command("SetClockSeconds", "35"),
        Command("ResetGameClock"),
        Command("SetShotClockSeconds", "17"),
        Command("ResetShotClock"),
    )
    assert stopped_clock_plan(0, 10) == ()
    assert stopped_clock_plan(601, 10) == ()
    assert stopped_clock_plan(float("nan"), 10) == ()
    assert stopped_clock_plan(299.5, 5)[1:3] == (
        Command("SetClockMinutes", "5"),
        Command("SetClockSeconds", "0"),
    )
    assert period_clock_plan(10) == (
        Command("SetClockMinutes", "10"),
        Command("SetClockSeconds", "0"),
        Command("ResetGameClock"),
    )


def test_estimate_acknowledged_run_stop():
    estimate = ClockEstimate(455).start(5)
    assert estimate.value(10) == 450
    assert estimate.start(9) == estimate
    estimate = estimate.stop(12)
    assert estimate.value(100) == 448
    assert estimate.start(100).value(101) == 447
    assert ClockEstimate().start(100).value(101) is None


def test_four_quarters_simulated():
    clock = Clock()
    sync = BasketballSync(clock)
    commands = []
    for period in range(1, 5):
        game = state(period=period, home=(period - 1) * 8, away=(period - 1) * 6)
        commands.extend(pair(sync, game))
        commands.extend(pair(sync, game))
        clock.now += 1
        game.clock_running = True
        commands.extend(pair(sync, game, 23))
        for shot in range(22, 0, -1):
            clock.now += 1
            if shot in (20, 10):
                game.home += 3
                game.away += 2
            commands.extend(pair(sync, game, shot))
        game.clock_running = False
        commands.extend(pair(sync, game, 0))
        clock.now += 1
        commands.extend(pair(sync, game, 24))
    assert [c.value for c in commands if c.name == "SetPeriod"] == [
        "q1",
        "q2",
        "q3",
        "q4",
    ]
    assert sum(c.name == "StartGameClock" for c in commands) == 4
    assert sum(c.name == "StopGameClock" for c in commands) == 8
    assert all(c.name != "SetMatchTime" for c in commands)
    assert len(commands) < 100


def test_raw_countdown_ignores_false_game_engine_stop_and_shot_grace():
    clock = Clock()
    sync = BasketballSync(clock)
    commands = []

    def frame(at, main, shot):
        clock.now = at
        result = sync.update(state(clock_running=False), FRESH, shot, main_seconds=main)
        commands.extend(result)
        return result

    for i in range(41):
        frame(i / 10, 600, 24)
    for i in range(1, 151):
        at = 4 + i / 10
        tick = i // 10
        frame(at, 600 - tick, 24 - tick)
    assert commands.count(Command("StartGameClock")) == 1
    assert commands.count(Command("StopGameClock")) == 1
    assert Command("StopShotClock") not in commands
    assert Command("ResetShotClockReduced") not in commands
    for i in range(1, 21):
        frame(19 + i / 10, 585, 9)
    assert commands.count(Command("StopGameClock")) == 2
    assert sync.running is False


def test_first_tick_confirmation_rejects_single_frame_and_large_jump():
    motion = CountdownMotion()
    motion.observe(600, 0)
    for i in range(1, 20):
        motion.observe(600, i / 10)
    assert motion.running is False
    assert motion.observe(599, 2.0) is False
    assert motion.observe(600, 2.1) is False
    assert motion.observe(59, 2.2) is False
    assert motion.observe(600, 2.3) is False
    assert motion.observe(599, 2.4) is False
    assert motion.observe(599, 2.5) is True
    assert motion.observe(598, 3.4) is True


def test_reanchor_after_manual_jump_then_follow_countdown():
    motion = CountdownMotion()
    motion.observe(600, 0)
    for i in range(1, 20):
        motion.observe(600, i / 10)
    assert motion.observe(570, 2) is False
    assert motion.observe(570, 2.1) is False
    assert motion.value == 570
    assert motion.observe(569, 3) is False
    assert motion.observe(569, 3.1) is True


def test_fractional_countdown_stops_without_whole_second_wait():
    motion = CountdownMotion()
    motion.observe(9.8, 0)
    motion.observe(9.7, 0.1)
    assert motion.observe(9.6, 0.2) is True
    assert motion.observe(9.5, 0.3) is True
    assert motion.observe(9.5, 0.4) is True
    assert motion.observe(9.5, 0.5) is True
    assert motion.observe(9.5, 0.6) is True
    assert motion.observe(9.5, 0.7) is False


def test_animated_three_point_basket_is_sent_once():
    clock = Clock()
    sync = BasketballSync(clock)
    pair(sync)
    pair(sync)
    commands = []
    for at, score in ((1.0, 26), (1.3, 27), (1.6, 28), (2.5, 28)):
        clock.now = at
        commands.extend(pair(sync, state(home=score)))
    assert [c for c in commands if c.name == "SetScoreTeam1"] == [
        Command("SetScoreTeam1", "28")
    ]


def test_single_and_double_points_settle_independently():
    clock = Clock()
    sync = BasketballSync(clock)
    pair(sync)
    pair(sync)
    clock.now = 1.0
    assert not pair(sync, state(home=26, away=34))
    clock.now = 1.5
    assert not pair(sync, state(home=26, away=34))
    clock.now = 1.9
    commands = pair(sync, state(home=26, away=34))
    assert Command("SetScoreTeam1", "26") in commands
    assert Command("SetScoreTeam2", "34") in commands


def test_score_candidate_disappears_on_reverted_reading():
    clock = Clock()
    sync = BasketballSync(clock)
    pair(sync)
    pair(sync)
    clock.now = 1.0
    assert not pair(sync, state(home=26))
    clock.now = 1.5
    assert not pair(sync, state(home=25))
    clock.now = 2.0
    assert not pair(sync, state(home=26))
    clock.now = 2.9
    assert Command("SetScoreTeam1", "26") in pair(sync, state(home=26))


def test_zero_needs_confirmation_when_running():
    motion = CountdownMotion()
    motion.observe(3, 0)
    motion.observe(2, 0.2)
    assert motion.observe(2, 0.3) is True
    assert motion.observe(1, 1.2) is True
    assert motion.observe(0, 2.2) is True
    assert motion.observe(1, 2.3) is True
    assert motion.observe(0, 2.4) is True
    assert motion.observe(0, 2.5) is False


def test_first_tick_confirmation_cannot_be_a_backward_error():
    motion = CountdownMotion()
    motion.observe(10.0, 0)
    for i in range(1, 16):
        motion.observe(10.0, i / 10)
    assert motion.running is False
    assert motion.observe(9.0, 1.6) is False
    assert motion.observe(9.5, 1.7) is False
    assert motion.observe(10.0, 1.8) is False


def direct_content():
    return {
        "GameState": "q4",
        "ClockSource": "clock",
        "MatchTimeMinutes": 10,
        "MatchTimeSeconds": 0,
        "QuarterDuration": 600,
        "ShotTimeSeconds": 24,
        "ShotTimeFullSeconds": 24,
        "ShotTimeShortSeconds": 14,
        "MatchTime": {"UTC": 100000, "isRunning": True, "value": 145000},
        "ShotTime": {"UTC": 100000, "isRunning": True, "value": 4000},
    }


def test_direct_clock_patch_preserves_bases_and_uses_elapsed_time():
    content = direct_content()
    fields = direct_clock_patch(
        content,
        DirectClockSample(452, True, 10),
        DirectClockSample(17, True, 10),
        10,
        100000,
    )
    assert fields == {
        "MatchTime": {"UTC": 100000, "isRunning": True, "value": 148000},
        "ShotTime": {"UTC": 100000, "isRunning": True, "value": 7000},
    }
    assert content["QuarterDuration"] == 600
    assert content["ShotTimeSeconds"] == 24


def test_direct_clock_ignores_small_drift_and_projects_running_anchor():
    assert not direct_clock_patch(
        direct_content(),
        DirectClockSample(454, True, 10),
        DirectClockSample(19, True, 10),
        10,
        101000,
    )


def test_direct_clock_ignores_stale_reading_and_different_run_state():
    content = direct_content()
    assert not direct_clock_patch(
        content, DirectClockSample(450, True, 8), None, 10, 100000
    )
    assert not direct_clock_patch(
        content, DirectClockSample(450, False, 10), None, 10, 100000
    )


def test_direct_clock_uses_current_attack_target_and_only_changes_attack():
    content = direct_content()
    content["ShotTimeSeconds"] = 14
    content["ShotTime"]["value"] = 1000
    fields = direct_clock_patch(
        content,
        DirectClockSample(455, True, 10),
        DirectClockSample(9, True, 10),
        10,
        100000,
    )
    assert fields == {
        "ShotTime": {"UTC": 100000, "isRunning": True, "value": 5000}
    }


def test_direct_clock_content_accepts_array_and_wrapped_response():
    import pytest

    content = direct_content()
    items = [{"subCompositionName": "Content", "payload": content}]
    assert uno_content(items, 4) == content
    assert uno_content({"value": items}, 4) == content
    with pytest.raises(ValueError):
        uno_content(items, 3)
    with pytest.raises(ValueError):
        uno_content(items * 2, 4)
