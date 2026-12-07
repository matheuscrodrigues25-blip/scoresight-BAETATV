from types import SimpleNamespace

from uno_basketball_sync import BasketballSync, Command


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
    assert Command("SetScoreTeam1", "25") in commands
    sync.update(state(), FRESH, 24)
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
    assert Command("ResetShotClockReduced") in pair(
        sync, state(clock_running=True), 14
    )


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
