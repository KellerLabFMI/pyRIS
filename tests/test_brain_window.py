"""The window Brain areas: points on the image, what the recordings get, the first day, and the same regions in the data viewer."""

import json
import os
import time

import numpy as np
import pytest

from pyris.engine.engine import Engine
from pyris.engine.brainmap import Placement

from test_brainmap import ALL, _map, photo, vessels
from test_saved_channels import _cfg


@pytest.fixture
def window(tmp_path, private_settings):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets

    from labstyle import apply_plot_style, apply_style
    from pyris.gui.main_window import MainWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()
    lines = np.ones((528, 456))
    lines[100:301, [128, 228, 328]] = 0
    lines[[100, 300], 128:329] = 0
    _map(private_settings, lines)
    rows = [f"r{i},{(i % 9 - 4) * 0.5},{i // 9 * 0.5},0.3,square\n" for i in range(90)]
    (private_settings / "pyris" / "brain-map" / "regions_grid.csv").write_text("name,ml_mm,ap_mm,size_mm,shape\n" + "".join(rows), encoding="utf-8")
    cfg = _cfg(tmp_path, "separate")
    cfg.update(test_mouse_folder=str(tmp_path / "mice"))
    w = MainWindow(Engine(cfg))
    w._live_region = lambda: (list(ALL), 4)  # that of the images of _shows; a recording has the one of cfg
    w.show()

    def until(done, timeout_s=15):
        end = time.time() + timeout_s
        while not done():
            assert time.time() < end
            app.processEvents()
            time.sleep(0.003)
    w.until = until
    until(lambda: w.engine.state == "idle")
    yield w
    if w.brain_window is not None:
        w.brain_window.close()
    w.engine.shutdown()
    w._may_close = True
    w.close()


def _shows(w, shot):
    """As if this image had come from the camera."""
    w._last_frames[0] = shot.image
    b = w.brain_window
    w.until(lambda: b.shot is not None and b.shot.image is shot.image)


def _on(w, k):
    return w._brain_overlays[k].regions.isVisible()


def test_the_regions_go_with_the_recording_and_into_the_data_viewer(window):
    w = window
    w._show_brain()
    b, e = w.brain_window, w.engine
    assert not b.use.isEnabled() and not b.mark_btn.isEnabled()
    assert not b._no_map
    w.mouse.id.setText("AB_261224_001")
    _shows(w, photo(vessels(0), binning=4))
    b.mark_btn.click()
    b.sides.setCurrentIndex(1)
    b._put(512 + 900j, 512 + 480j)
    b._show()
    w.until(b.use.isEnabled)
    assert not _on(w, 0)  # nothing is on the images, or saved, before it is used
    assert e.brain.record() is None
    b.use.click()
    assert b.placement() == e.brain.placement == Placement(512 + 900j, 512 + 480j, "bregma", True) and _on(w, 0) and _on(w, 1)
    assert "AB_261224_001" in b.used.text()
    assert e.cfg["brain"]["mirrored"] is True  # for the next time

    w.mouse.id.setText("AB_261224_002")
    w.until(lambda: "not the subject" in b.used.text())
    assert not _on(w, 0)
    w.mouse.id.setText("AB_261224_001")
    assert _on(w, 0)

    e.start_recording(duration_s=1.5)
    w.until(lambda: e.state == "recording")
    w.until(lambda: not b.use.isEnabled() and not b.mark_btn.isEnabled() and not b.points[0].movable)
    w.until(lambda: e.state == "idle")
    bases = e.last_result["files"]
    about = e.recordings[-1]
    assert len(bases) == 2 and not about["problems"]
    from pyris.engine.config import resolve_path
    files = [resolve_path(e.cfg, e.cfg["records_folder"]) / "0" / f"{base}_brain.json" for base in bases]
    w.until(lambda: all(f.exists() for f in files))
    saved = json.loads(files[0].read_text(encoding="utf-8"))
    assert saved["mouse"] == "AB_261224_001" and saved["channel"] == "ch525" and len(saved["regions"]) == 14
    v1 = next(r for r in saved["regions"] if r["name"] == "rightV1")
    assert (v1["x"], v1["y"]) == (pytest.approx(512 - 291), pytest.approx(900 - 4))  # mirrored

    from pyris.engine.playback import Recording
    p = w.playback
    p._opened(Recording.from_file(resolve_path(e.cfg, e.cfg["save_folder"]) / f"{bases[0]}_ch525.wid", records=files[0].parents[1]))
    assert p.brain_btn.isVisibleTo(p)
    p.brain_btn.click()
    x, y, wide, high = p._rec.movies[0].sensor_region()
    there = {r["name"]: r for r in saved["regions"] if x < r["x"] < x + wide and y < r["y"] < y + high}
    got = {r.name: r for r in p.regions}
    assert there and set(there) <= set(got) and len(got) < 14 and "outside" in p.hint.text()
    for name, r in there.items():
        assert (got[name].x, got[name].y) == (pytest.approx(r["x"] - x), pytest.approx(r["y"] - y))
    p.brain_btn.click()
    assert len(p.regions) == len(got)  # not twice

    w.until(b.remove.isEnabled)
    b.remove.click()
    assert e.brain.record() is None and not _on(w, 0)


def test_the_first_day_is_saved_and_found_again(window, monkeypatch):
    from pyris.gui import brain_window
    from pyris.gui.twophoton import mouse_field
    w = window
    w._show_brain()
    b, e, animal = w.brain_window, w.engine, vessels(0)
    monkeypatch.setattr(mouse_field.OwnerDialog, "exec", lambda self: self.DialogCode.Accepted)
    monkeypatch.setattr(mouse_field.OwnerDialog, "chosen", lambda self: "axxxb")

    def done():
        w.until(lambda: b._work is None)
    _shows(w, photo(animal, binning=4))
    assert not b.align_btn.isEnabled()  # no mouse
    w.mouse.id.setText("AB_261224_001")
    w.until(b.align_btn.isEnabled)
    b.align_btn.click()
    done()
    assert "no first day" in b.status.text() and e.brain.placement is None
    b.sides.setCurrentIndex(0)
    b.mark_btn.click()
    b._put(512 + 900j, 512 + 480j)
    w.until(b.save_btn.isEnabled)
    b.save_btn.click()
    done()
    assert "Saved" in b.status.text() and e.brain.applies

    # the same day again: only if the user says so
    asked = []
    monkeypatch.setattr(brain_window, "go_on", lambda *a: asked.append(a) or False)
    b.save_btn.click()
    done()
    assert len(asked) == 1 and "Not saved" in b.status.text()
    b.remove.click()

    # another day, another position
    a, shift = np.exp(1j * np.radians(8)), 60 - 40j
    _shows(w, photo(animal, a, shift, seed=7, binning=4))
    b.align_btn.click()
    done()
    middle = 512 + 512j
    assert e.brain.fit is not None, b.status.text()
    assert e.brain.placement.lam == pytest.approx(a * (512 + 900j - middle) + middle + shift, abs=2)
    assert b.placement() == e.brain.placement and _on(w, 0)

    # another animal under this ID: nothing changes
    before = e.brain.placement
    _shows(w, photo(vessels(4), seed=9, binning=4))
    b.align_btn.click()
    done()
    assert "was not found" in b.status.text() and e.brain.placement == before


def test_a_grid_of_regions_has_no_names_and_few_curves(window):
    w = window
    w._show_brain()
    b = w.brain_window
    _shows(w, photo(vessels(0), binning=4))
    b.sides.setCurrentIndex(0)
    b.mark_btn.click()
    assert len(b.overlay.names) == 14
    b.set.setCurrentText("grid")
    assert not b.overlay.names and not b.size_cell.isVisibleTo(b) and len(w.engine.brain.sensor_regions()) == 0
    b.use.setEnabled(True)
    b.use.click()
    assert len(w.engine.brain.sensor_regions()) == 90
