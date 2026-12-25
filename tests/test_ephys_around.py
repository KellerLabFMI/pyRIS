"""The mean of a signal and the spikes around an event: the sums themselves, and from the running engine."""

import numpy as np
import pytest
from test_electrodes import make, until  # noqa: F401

from pyris.engine.ephys.around import Around, Came


def test_the_mean_and_its_error():
    a = Around("E", "", 0.1, 0.2, 1000.0)
    a.came(Came("other", 500))
    a.came(Came("E", 500))
    assert a.next(799) is None and a.next(800) == 500 and a.next(5000) is None  # 0.2 s after it, and 0.1 s for what is told late
    rng, signals = np.random.default_rng(1), []
    for k in range(50):
        signals.append(rng.normal(size=300) + np.where(np.arange(300) >= 100, 5, 0))
        a.add(500, signals[-1], [])
    t, mean, error = a.mean()
    assert a.count == 50 and np.allclose(mean, np.mean(signals, axis=0)) and np.allclose(error, np.std(signals, axis=0, ddof=1) / 50 ** 0.5)
    assert t[0] == pytest.approx(-0.0995) and t[-1] == pytest.approx(0.1995)
    a.add(500, None, [])
    assert (a.count, a.missed) == (50, 1)


def test_long_stretches_are_drawn_with_fewer_points():
    a = Around("E", "", 1.0, 2.0, 30000.0)
    a.add(0, np.arange(90000.0), [])
    t, mean, error = a.mean()
    assert len(t) == 1000 and np.allclose(mean, (t + 1.0) * 30000 - 0.5) and not error.any()


def test_spikes_around_the_event():
    a = Around("E", "S", 1.0, 2.0, 1000.0)
    came = [Came("S", 100, 1), Came("S", 1025, 1), Came("S", 1030, 2), Came("E", 1000), Came("x", 1030, 1), Came("S", 2999, 1), Came("S", 3000, 1)]
    for _ in range(2):
        a.add(1000, np.zeros(3000), came)
    t, rates = a.rates()
    assert set(rates) == {1, 2} and len(t) == 60
    assert [round(float(x), 3) for x in t[rates[1] > 0]] == [-0.875, 0.025, 1.975] and rates[1].max() == pytest.approx(20.0)  # each time one in 50 ms
    assert t[rates[2] > 0] == pytest.approx([0.025])


def test_a_train_of_pulses_counts_once_and_a_spike_not_around_itself():
    a = Around("Pulses: DBS", "", 0.1, 0.5, 1000.0)
    for on, pause in ((0, float("inf")), (100, 100), (200, 100), (1200, 1000)):
        a.came(Came("Pulses: DBS", on, pause=pause))
    assert [a.next(9999), a.next(9999), a.next(9999)] == [0, 1200, None]
    a = Around("S", "S", 0.1, 0.1, 1000.0)
    a.add(500, np.zeros(200), [Came("S", 480, 1), Came("S", 500, 1)])
    assert a.rates()[1][1].sum() * 200 / 60 / 1000 == pytest.approx(1)


SYNC = {"name": "Sync", "kind": "crossing", "channel": "ADC1", "on": True, "direction": "rising", "threshold": 2.0, "unit": "signal", "stay_ms": 1.0,
        "timeout_ms": 100.0}


@pytest.mark.parametrize("process", [False, True])
def test_around_an_event_while_listening(make, process):  # noqa: F811
    """The sync pulse of the simulated electrodes is at ADC1 and goes up at random times."""
    e = make(process, started_by="here", event_detectors=[SYNC], lines={"sync": "Dev1/port0/line0"}, sync={"shortest_s": 0.05, "longest_s": 0.2})
    e.listen()
    assert e.around is None and e.events_to_look_at() == ["Sync"]
    until(lambda: sum(x["name"] == "Sync" for x in e.events) >= 3)
    e.look_around("Sync", "ADC1", "", 0.04, 0.04)
    until(lambda: e.around is not None and e.around.count >= 3)  # those before count, too
    t, mean, _ = e.around.mean()
    assert mean[t < -0.002].max() < 1 and mean[t > 0.002].min() > 3
    e.forget_around()
    until(lambda: e.around is not None and 1 <= e.around.count <= 3)
    first = e.around
    e.apply({"reference": "CH1, CH2"})
    until(lambda: e.around is not first and e.around.count)
    e.look_around("Sync", "CH1", "", 0.04, 0.04)
    until(lambda: e.around is not None and e.around.count >= 2)
    assert e.log[-1][1] != "ERROR"
