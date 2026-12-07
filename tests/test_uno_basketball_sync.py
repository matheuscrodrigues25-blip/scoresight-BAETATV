from types import SimpleNamespace

from uno_basketball_sync import BasketballSync, Command


def state(**kwargs):
    values = dict(
        period=1, clock_running=False, home=25, away=32,
        home_fouls=2, away_fouls=3,
    )
    values.update(kwargs)
    return SimpleNamespace(**values)


FRESH = {"period", "clock", "shot_clock", "home_score", "away_score",
         "home_fouls", "away_fouls"}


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
    sync = BasketballSync()
    for _ in range(4):
        sync.update(state(), FRESH, 24)
    sync.update(state(clock_running=True), FRESH, 23)
    commands = sync.update(state(clock_running=True), FRESH, 23)
    assert Command("StartGameClock") in commands
    for _ in range(2):
        sync.update(state(clock_running=True), FRESH, 10)
    sync.update(state(clock_running=True), FRESH, 14)
    commands = sync.update(state(clock_running=True), FRESH, 14)
    assert Command("ResetShotClockReduced") in commands
    assert Command("StartGameClock") not in commands
    sync.update(state(clock_running=True), FRESH, 24)
    commands = sync.update(state(clock_running=True), FRESH, 24)
    assert Command("ResetShotClockFull") in commands


def test_period_overtime():
    sync = BasketballSync()
    sync.update(state(period=5), FRESH, 24)
    assert Command("SetPeriod", "ot1") in sync.update(
        state(period=5), FRESH, 24
    )
