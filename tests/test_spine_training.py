"""Images for the training of the spine network (tools/deepd3): which spines count, and made-up spines in real images."""

import os
import pickle
import sys
from pathlib import Path

import numpy as np
import pytest
from scipy import ndimage

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).parents[1] / "tools" / "deepd3"))
import implant
import simulate

from pyris.engine.twophoton import zstack

WIDE, STEP = np.array([3.7, 0.95, 0.95]) / simulate.FWHM, (2.0, 0.54, 0.27)


def test_only_a_spine_that_can_be_seen_counts():
    def seen(own, far, shaft=1.0, photons=1000):
        """own: light of the spine; far: µm from the middle of a shaft that runs along x."""
        rest = shaft * np.exp(-0.5 * ((far + simulate.AROUND[:, 0]) / WIDE[1]) ** 2)
        return simulate.clear(own, rest, rest[0] + own + 0.02, photons, WIDE, STEP, far - 0.3)
    assert seen(0.3, 1.4) == 1
    assert seen(0.3, 0.8) < 1 and seen(0.05, 0.6) == 0  # they only make the shaft a little wider
    assert seen(0.3, 1.4, photons=20) < 1 and seen(0.002, 1.4) == 0  # lost in the noise
    assert seen(1.0, 0.4) < 1  # rather a thick place of the shaft itself


@pytest.fixture
def folder(tmp_path):
    """A recording with one bright shaft that runs along the pixels, another dot beside it that the network for spines has marked, and noise."""
    rng = np.random.default_rng(0)
    y, x, z = np.mgrid[:9, :60, :120][1] * 0.54 + 0.27, np.mgrid[:9, :60, :120][2] * 0.27 + 0.135, np.mgrid[:9, :60, :120][0] * 2.0 + 1
    light = 60 * np.exp(-0.5 * (((y - 16) / 0.5) ** 2 + ((z - 9) / 1.7) ** 2))
    light += 40 * np.exp(-0.5 * (((y - 18) / 0.4) ** 2 + ((x - 16) / 0.4) ** 2 + ((z - 9) / 1.6) ** 2))
    raw = rng.poisson((light + 5) * 200 / 52).astype(np.float32) * 52 / 200 + 20
    (tmp_path / "one.stack").write_bytes(pickle.dumps(zstack.Stack(raw, np.arange(9) * 2.0, STEP)))
    dendrite, spine = np.zeros((2, 9, 240, 240), np.uint8)
    dendrite[3:6, 116:122] = 230
    spine[4, 131:136, 116:121] = 200
    np.savez(tmp_path / "one_a.npz", dendrite=dendrite, spine=0 * spine)
    np.savez(tmp_path / "one_b.npz", dendrite=0 * dendrite, spine=spine)
    return tmp_path


def test_spines_are_added_to_real_images_and_marked(folder, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["implant.py", *map(str, (folder / "out", folder, folder, "one", "--dendrites", "a", "--spines", "b", "--scenes", 30, "--processes", 1))])
    implant.main()
    images, plain, masks, rows = (np.load(folder / "out" / f"{n}.npy") for n in ("images", "plain", "masks", "spines"))
    clear = rows[rows[:, 9] == 1]
    assert len(clear) > 20 and images.shape == plain.shape == (30, 7, 128, 128) and images.min() == 0 and images.max() == 1
    away = np.ones(masks[:, :, 1].shape, bool)
    for q in rows:
        k, (y, x) = int(q[8]), (q[1:3] / implant.PX).astype(int)
        depth = int(np.clip(q[0] // 2, 0, 6))
        assert masks[k, depth, 1, y, x] == (1 if q[9] == 1 else 2)
        away[k, :, max(0, y - 14):y + 15, max(0, x - 14):x + 15] = False
    assert ((masks[:, :, 1] == 1) & away).sum() == 0
    assert (masks[:, :, 1] == 2).any() and (masks[:, :, 0] == 1).any() and not ((masks[:, :, 0] == 1) & (masks[:, :, 1] == 1)).any()
    calm = [ndimage.gaussian_filter(v.astype(float) * s[:, None, None, None], (0, 0, 2, 2)) for v, s in ((images, 1 / np.median(images.astype(float), (1, 2, 3))), (plain, 1 / np.median(plain.astype(float), (1, 2, 3))))]
    more = [calm[0][int(q[8]), int(q[0] // 2), int(q[1] / implant.PX), int(q[2] / implant.PX)] - calm[1][int(q[8]), int(q[0] // 2), int(q[1] / implant.PX), int(q[2] / implant.PX)] for q in clear]
    assert np.mean(np.array(more) > 0.05) > 0.9  # there is light where it says that a spine is


def test_what_is_there_on_several_days_is_a_spine(folder, monkeypatch):
    """The real dot beside the shaft is known to be a spine, and another place to be none. Nothing is added here."""
    np.save(folder / "one_days.npy", np.array([(4, 133, 118, 1, 0.8, 0.9), (4, 105, 60, 0, 0.6, 0.0)]))
    r = implant.Recording(folder, folder, "one", "a", "b", days=True)
    assert len(r.real) == 1 and not r.doubt[4, 105, 60] and r.doubt[4, 133, 118]
    monkeypatch.setattr(implant, "shafts", lambda rng, r, corner: [])
    rng, shown = np.random.default_rng(0), 0
    for _ in range(20):
        image, plain, masks, rows = implant.scene(rng, r, (3.7, 0.95), 200 / 52)
        assert not rows and np.array_equal(image, plain)
        yes = np.argwhere(masks[:, 1] == 1)
        if len(yes):
            shown += 1
            assert np.ptp(yes[:, 1]) <= 5 and np.ptp(yes[:, 2]) <= 5 and np.ptp(yes[:, 0]) == 0  # one spine, in the one depth that shows it
            assert image[tuple(np.round(yes.mean(0)).astype(int))] > 0.3
    assert shown >= 10


def test_the_simulated_masks_say_what_nobody_can_tell():
    images, masks, rows = simulate.scene(5, STEP, (2.8, 4.5, 0.6, 1.05), (300, 2000))
    assert images.shape == (7, 128, 128) and masks.shape == (7, 2, 128, 128) and set(np.unique(masks)) <= {0, 1, 2}
    z = (np.arange(7) + 0.5) * 2
    for q in rows:
        y, x = (np.array(q[1:3]) / simulate.PX).astype(int)
        if q[9] == 1 and 0 <= min(y, x) and max(y, x) < 128 and np.abs(z - q[0]).min() < 1:
            assert masks[np.abs(z - q[0]).argmin(), 1, y, x] == 1
    assert sum(q[9] == 0 for q in rows) > sum(q[9] == 1 for q in rows)
