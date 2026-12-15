import pytest

from wingsuit.speed import Pacer, SpeedMode, UsageExhausted, UsageMeter


class FakeClock:
    def __init__(self):
        self.t = 100.0
        self.slept = []

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.slept.append(s)
        self.t += s


def test_fastest_is_300_clicks_per_minute():
    assert SpeedMode.FASTEST.profile.max_actions_per_minute == pytest.approx(300)
    assert SpeedMode.DEFAULT.profile.min_interval > SpeedMode.FAST.profile.min_interval > SpeedMode.FASTEST.profile.min_interval


@pytest.mark.parametrize("mode", list(SpeedMode))
def test_pacer_enforces_rate(mode):
    clk = FakeClock()
    p = Pacer(mode, clock=clk, sleep=clk.sleep)
    for _ in range(31):
        p.wait()
    assert p.actions_per_minute() == pytest.approx(mode.profile.max_actions_per_minute)


def test_pacer_does_not_sleep_when_actions_are_already_slow():
    clk = FakeClock()
    p = Pacer(SpeedMode.FASTEST, clock=clk, sleep=clk.sleep)
    p.wait()
    clk.t += 5
    assert p.wait() == 0.0


def test_speed_parse():
    assert SpeedMode.parse("Fastest") is SpeedMode.FASTEST
    assert SpeedMode.parse(SpeedMode.FAST) is SpeedMode.FAST
    with pytest.raises(ValueError):
        SpeedMode.parse("ludicrous")


def test_usage_matches_published_allowances():
    assert UsageMeter("pro100").weekly_hours() == pytest.approx(5)
    assert UsageMeter("pro200").weekly_hours() == pytest.approx(10)
    assert UsageMeter("pro500").weekly_hours() == pytest.approx(25)
    assert UsageMeter("pro500").weekly_hours(SpeedMode.FASTEST) == pytest.approx(2.7)


def test_usage_charging_and_exhaustion():
    m = UsageMeter("pro100")
    m.charge(3600, SpeedMode.DEFAULT)
    assert m.remaining_hours() == pytest.approx(4)
    with pytest.raises(UsageExhausted):
        m.charge(3600, SpeedMode.FASTEST)
    assert m.remaining_hours() == 0
    with pytest.raises(ValueError):
        UsageMeter("free")
