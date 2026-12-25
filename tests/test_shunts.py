"""Which electrodes are connected with each other (rhd2000.shunts), with computed networks: electrodes, tissue, the ground, wires beside each other."""

import numpy as np
import pytest

from pyris.drivers.rhd2000 import OWN_F, SCALES, SINE_V, shunts
from pyris.engine.ephys.device import GROUND

W = 2 * np.pi * 1000
PROBE = np.array([4.1, 2.6, 3.2, 5.3, 4.2, 3.3, 3.2, 3.9, 5.0, 3.6, 5.8, 4.1, 4.4, 2.9, 4.5, 3.7]) * 1e5 * np.exp(-1.1j)
EEG = np.array([5.0, 3.0, 8.0, 6.0, 12.0]) * 1e3 * np.exp(-0.5j)
OPEN = np.full(11, np.inf)  # inputs of the headstage without an electrode


def found(electrodes, ground=5e3, reference=None, between=(), wires=2e-12):
    """electrodes, ground: Ohm. reference: of an electrode of its own; None: one wire is both, reference and ground. between: (electrode, another one, Ohm).
    wires: farad between neighbours."""
    n = len(electrodes)
    tissue, ref = n, n + 1
    y = np.zeros((n + 2, n + 2), complex)
    ways = [(k, tissue, 1 / z) for k, z in enumerate(electrodes)] + [(a, b, 1 / ohm) for a, b, ohm in between]
    ways += [(k, k + 1, 1j * W * wires) for k in range(n - 1)] + ([] if reference is None else [(ref, tissue, 1 / reference)])
    for a, b, siemens in ways:
        y[[a, b], [a, b]] += siemens
        y[[a, b], [b, a]] -= siemens
    y[np.arange(n), np.arange(n)] += 1j * W * OWN_F
    y[tissue, tissue] += 1 / ground
    y[ref, ref] += 1.0 if reference is None else 1j * W * 400e-12
    volts = np.linalg.inv(y)[:, :n]
    volts = volts[:n] - volts[ref]
    noise = np.random.default_rng(1).normal(0, 1, (len(SCALES), n, n, 2)) @ [1, 1j]
    return shunts(np.array([1e6 * volts * W * SINE_V * farad for _, farad in SCALES]) + noise, 1000, list(range(n)))


def pairs(*args, **kwargs):
    return {pair[:2] for pair in found(*args, **kwargs)}


@pytest.mark.parametrize("reference", [None, 2e4])
@pytest.mark.parametrize("electrodes, ground", [(PROBE, 5e3), (np.concatenate([PROBE, OPEN]), 5e3), (EEG, 5e3), (np.concatenate([EEG, OPEN]), 5e3), (EEG, 2e4),
                                               (OPEN, 1e9)])
def test_only_electrodes_that_are_connected_are_named(electrodes, ground, reference):
    """Not those that share the tissue, a poor ground, or the wires to the headstage."""
    assert pairs(electrodes, ground, reference) == set()
    assert pairs(electrodes, ground, reference, wires=5e-12) == set()
    if electrodes is not OPEN:
        ohm = abs(electrodes[:5]).min() / 10
        assert pairs(electrodes, ground, reference, between=[(1, 3, ohm)]) == {(1, 3)}
        if ground < 2e4:
            assert pairs(electrodes, ground, reference, between=[(1, 2, ohm), (2, 4, ohm)]) == {(1, 2), (2, 4), (1, 4)}


def test_how_much_of_the_voltage_is_at_both():
    """Half of it, when the way to the other electrode has as much impedance as that one. With less it is a shunt."""
    [(a, b, share)] = found(PROBE, between=[(6, 7, 100.0)])
    assert (a, b) == (6, 7) and share == pytest.approx(1, abs=0.01)
    [(_, _, share)] = found(PROBE, between=[(6, 7, 1e5)])
    assert 0.7 < share < 0.9
    assert found(PROBE, between=[(6, 7, 2e6)]) == []


@pytest.mark.parametrize("ohm", [0.1, 20.0])
def test_an_electrode_at_the_ground(ohm):
    electrodes = PROBE.copy()
    electrodes[4] = ohm
    assert found(electrodes, ground=1.0) == [(4, GROUND, 1.0)]


def test_without_a_ground_all_are_the_same():
    """One wire is both, reference and ground, and it has no contact: the current of one electrode is seen at all of them."""
    assert len(pairs(EEG, ground=1e9)) == 10


@pytest.mark.parametrize("n", [2, 5])
def test_all_electrodes_are_connected(n):
    """Then none is left that shows the voltage of the tissue."""
    assert len(pairs(EEG[:n], between=[(k, k + 1, 50.0) for k in range(n - 1)])) == n * (n - 1) / 2


def test_an_input_that_leaks_to_its_neighbour():
    assert pairs(np.concatenate([[np.inf], PROBE]), between=[(0, 1, 1e6)]) == {(0, 1)}
