"""Spectra from FPbase (without the network) and the legend whose names can be clicked."""

import json
import os
import time

import numpy as np
import pytest

from pyris.engine import fpbase
from pyris.engine import optics as om
from pyris.engine.config import load_config


def _spectrum(number, category, subtype, owner, name, slug, url=""):
    return {"id": str(number), "category": category, "subtype": subtype,
            "owner": {"id": str(owner), "name": name, "slug": slug, "url": url}}


LIST = [_spectrum(1, "P", "EX", 916, "GCaMP6f", "gcamp6f_in-presence-of-ca2", "gcamp6f"),
        _spectrum(2, "P", "EM", 916, "GCaMP6f", "gcamp6f_in-presence-of-ca2", "gcamp6f"),
        _spectrum(3, "P", "2P", 916, "GCaMP6f", "gcamp6f_in-presence-of-ca2", "gcamp6f"),
        _spectrum(4, "P", "AB", 93, "EGFP", "egfp_default", "egfp"),
        _spectrum(5, "D", "AB", 93, "Chrimson", "chrimson-default"),
        _spectrum(6, "D", "EM", 94, "Emission only", "emission-only-default"),
        _spectrum(7, "F", "BP", 95, "EGFP filter", "egfp-filter")]


@pytest.fixture
def site(monkeypatch):
    asked = []

    def ask(query, timeout_s=20):
        asked.append(query)
        if "spectra" in query:
            return {"spectra": LIST}
        data = [[nm, float(np.exp(-0.5 * ((nm - 497) / 12) ** 2))] for nm in range(400, 600)]
        two = [[nm, 40 * float(np.exp(-0.5 * ((nm - 940) / 40) ** 2))] for nm in range(800, 1100)]  # in GM
        return {k: {"data": two if k == "ex2p" else data} for k in ("ex", "em", "ex2p") if f"{k}: spectrum" in query}
    monkeypatch.setattr(fpbase, "_ask", ask)
    return asked


def test_fpbase_list_search_and_download(site, tmp_path, monkeypatch):
    file = tmp_path / "list.json"
    entries, note = fpbase.index(file)
    assert [(e.name, e.state, e.ex, e.em) for e in entries] == [
        ("Chrimson", "", 5, None), ("EGFP", "", 4, None), ("GCaMP6f", "in presence of ca2", 1, 2)] and not note
    assert fpbase.index(file)[0] == entries and len(site) == 1  # the kept list
    (hit,) = fpbase.search(entries, "gcamp ca2")
    assert hit.label == "GCaMP6f (in presence of ca2, FPbase)" and hit.page.endswith("/protein/gcamp6f/")
    assert fpbase.search(entries, "") == []
    d = om.dye_from_csv(fpbase.download(hit, tmp_path), hit.label)
    assert abs(d.ex_peak - 497) <= 1 and d.em is not None and d.ex.max() == 1
    assert d.ex2p.max() == 1 and abs(d.ex2p_peak - 940) <= 1
    chrimson = om.dye_from_csv(fpbase.download(entries[0], tmp_path), "x")
    assert chrimson.em is None and chrimson.ex2p is None
    rows = json.loads(file.read_text())  # a list kept by an earlier version, which did not ask for two-photon spectra
    file.write_text(json.dumps([{k: v for k, v in r.items() if k != "ex2p"} for r in rows]))
    assert fpbase.index(file)[0] == entries and fpbase.index(file)[0] == entries

    def down(*_a, **_k):
        raise ConnectionError("FPbase cannot be reached: no network")
    monkeypatch.setattr(fpbase, "_ask", down)
    os.utime(file, (time.time() - 40 * 86400,) * 2)
    old, note = fpbase.index(file)
    assert old == entries and "40 days ago" in note
    with pytest.raises(ConnectionError):
        fpbase.index(tmp_path / "other.json")


def test_answers_that_cannot_be_read(monkeypatch, tmp_path):
    monkeypatch.setattr(fpbase, "_ask", lambda q, timeout_s=20: {"ex": {"data": [["a", None]]}})
    with pytest.raises(ValueError, match="no usable excitation"):
        fpbase.download(fpbase.Entry(1, "P", "X", "", "", 1, None), tmp_path)
    assert not list(tmp_path.glob("*.csv"))


@pytest.fixture
def tab(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets

    from labstyle import apply_plot_style, apply_style
    from pyris.gui import optics_tab
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()
    cfg = load_config()
    cfg["hardware"]["opto"] = True  # the laser line and the opsin are in the legend too
    cfg["optics_file"] = str(tmp_path / "optics.yaml")
    from pyris.engine import config
    whole = config.resolve_path

    def resolve(cfg, value):
        return tmp_path / value if str(value).startswith("config/spectra") else whole(cfg, value)
    monkeypatch.setattr(config, "resolve_path", resolve)
    monkeypatch.setattr(optics_tab, "resolve_path", resolve)

    class Engine:
        def shutters(self):
            return {}
    engine = Engine()
    engine.cfg = cfg
    t = optics_tab.OpticsTab(engine)
    t.resize(1500, 900)
    t.show()
    app.processEvents()
    yield t, app
    t.close()


def _click(plot, legend, name, app):
    """A real mouse click on the name in the legend."""
    from PySide6 import QtCore, QtTest
    app.processEvents()
    label = next(lab for _, lab in legend.items if lab.text == name)
    at = plot.mapFromScene(label.mapToScene(label.boundingRect().center()))
    QtTest.QTest.mouseClick(plot.viewport(), QtCore.Qt.MouseButton.LeftButton, pos=at)
    app.processEvents()


def _shown(plot):
    return {i.name() for i in plot.getPlotItem().listDataItems() if i.isVisible()}


def test_click_on_the_legend_hides_and_shows_a_curve(tab):
    t, app = tab
    name = "ch525 detection"
    assert name in _shown(t.plot)
    before = _shown(t.plot)
    _click(t.plot, t.legend, name, app)
    assert _shown(t.plot) == before - {name}
    t.refresh()  # another setting was changed: it stays hidden, and its name stays in the legend
    assert _shown(t.plot) == before - {name} and name in [lab.text for _, lab in t.legend.items]
    _click(t.plot, t.legend, name, app)
    assert _shown(t.plot) == before
    laser = next(lab.text for _, lab in t.legend.items if lab.text.startswith("laser"))
    line = t.legend._also[laser][1]
    _click(t.plot, t.legend, laser, app)
    assert not line.isVisible()

    x = t.explorer
    t.show_view(2)
    key = "dye:EGFP"
    x.show_key(key)
    _click(x.plot, x.legend, "EGFP ex", app)
    assert "EGFP em" in _shown(x.plot) and "EGFP ex" not in _shown(x.plot)
    x._find(key).setCheckState(0, x._find(key).checkState(0).Unchecked)
    x.show_key(key)
    assert {"EGFP em", "EGFP ex"} <= _shown(x.plot)


def test_spectra_from_fpbase_are_added_and_kept(tab, site):
    t, app = tab
    t.explorer.search.setText("gcamp6f")
    t.explorer.fpbase_wanted.emit("gcamp6f")
    d = t._fpbase

    def until(done):
        end = time.time() + 10
        while not done():
            assert time.time() < end, d.status.text()
            app.processEvents()
            time.sleep(0.01)
    until(lambda: d._hits and not d._busy)
    assert d.list.topLevelItemCount() == 1 and d.add_btn.isEnabled()
    d.add_btn.click()
    name = "GCaMP6f (in presence of ca2, FPbase)"
    until(lambda: "was added" in d.status.text())
    assert {f"{name} ex", f"{name} em"} <= _shown(t.explorer.plot)
    box = t.dye_boxes["ch525"]
    box.setCurrentText(name)
    assert f"{name} emission" in _shown(t.plot)
    again = om.all_dyes(t.cfg, om.load_optics(t.cfg))[name]  # after the next start, without the network
    assert "fpbase.org/protein/gcamp6f" in again.source
    # an opsin goes to the opsins, and the assessment uses it
    d.text.setText("chrimson")
    d.add_btn.click()
    until(lambda: "Chrimson (FPbase) was added" in d.status.text())
    assert t.dye_boxes["ch525"].findText("Chrimson (FPbase)") < 0
    t.opsin_box.setCurrentText("Chrimson (FPbase)")
    assert om.evaluate(t.cfg, t.optics, t.channels())["opsin"].name == "Chrimson (FPbase)"
    assert "Chrimson (FPbase) activation" in _shown(t.plot)
    d.close()
