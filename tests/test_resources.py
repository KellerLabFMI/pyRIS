"""How busy the computer is, in the top bar (engine/resources.py, gui/resources_bar.py)."""

import multiprocessing as mp
import os
import struct
import sys
import time

import pytest

from pyris.engine import resources
from pyris.engine.resources import Process, Sample, Use

GB = 10**9


def sample(at, busy, processes, **more):
    return Sample(at, busy, 4, (8 * GB, 32 * GB), processes, **more)


def test_the_program_is_this_process_with_all_that_it_started():
    p = {1: Process(0, 5, 0, 0, 0), 2: Process(1, 6, 0, 0, 0), 3: Process(2, 7, 0, 0, 0), 4: Process(0, 1, 0, 0, 0),
         5: Process(1, 2, 0, 0, 0)}  # older than 1: its parent had the same number before
    assert set(resources.own_processes(p, 1)) == {1, 2, 3}
    assert resources.own_processes(p, 99) == {}


def test_shares_of_the_whole_computer():
    old = sample(10.0, 100.0, {1: Process(0, 0, 50.0, GB, GB)}, drives={"D:": (10.0, 5.0, 0, 0)})
    new = sample(12.0, 104.0, {1: Process(0, 0, 51.0, GB, GB), 2: Process(1, 11, 1.0, 2 * GB, 3 * GB),
                               9: Process(0, 0, 99.0, GB, GB)}, drives={"D:": (12.0, 5.5, 2000, 4000)})
    u = resources.between(old, new, 1)
    assert u.cpu == pytest.approx(0.5) and u.cpu_own == pytest.approx(0.25)  # 4 s and 2 s of 2 s on 4 cores
    assert u.ram_own == 6 * GB  # the images that both have count once
    assert u.processes == 2
    assert u.drives["D:"] == pytest.approx((0.75, 1000, 2000))


def test_list_of_processes_as_windows_gives_it():
    def entry(following, pid, parent):
        b = bytearray(256)
        struct.pack_into("<I", b, 0, following)
        struct.pack_into("<q", b, 8, 100)
        struct.pack_into("<qqq", b, 32, 30_000_000, 10_000_000, 20_000_000)
        struct.pack_into("<QQ", b, 80, pid, parent)
        struct.pack_into("<Q", b, 144, 150)
        return bytes(b)
    assert resources.parse_processes(entry(256, 0, 0) + entry(0, 8, 4)) == {8: Process(4, 3.0, 3.0, 100, 50)}


def _busy(ready, end):
    block = bytearray(os.urandom(1 << 20) * 200)  # noqa: F841
    ready.set()
    while not end.is_set():
        pass


def test_what_the_system_says_of_a_process_that_was_started():
    ctx = mp.get_context("spawn")
    ready, end = ctx.Event(), ctx.Event()
    alone = resources.between(resources.read(), resources.read(), os.getpid())
    p = ctx.Process(target=_busy, args=(ready, end), daemon=True)
    p.start()
    try:
        assert ready.wait(30)
        old = resources.read()
        time.sleep(1.5)
        new = resources.read()
    finally:
        end.set()
        p.join(10)
    u = resources.between(old, new, os.getpid())
    assert u.processes >= 2 and 150e6 < u.ram_own - alone.ram_own < 400e6
    assert 0.4 / u.cores < u.cpu_own <= u.cpu <= 1  # one core is busy
    assert 0 < u.ram[0] < u.ram[1]


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows has drives with letters")
def test_the_drive_is_asked_without_special_rights(tmp_path):
    drive = resources.drive_of(tmp_path)
    old = resources.read({drive})
    with open(tmp_path / "x", "wb") as f:
        f.write(os.urandom(50_000_000))
        f.flush()
        os.fsync(f.fileno())
    time.sleep(0.2)
    u = resources.between(old, resources.read({drive}), os.getpid())
    busy, _, written = u.drives[drive]
    assert 0 <= busy <= 1 and written > 10e6


def test_the_thread_ends_when_nobody_asks_and_starts_again(monkeypatch, tmp_path):
    monkeypatch.setattr(resources, "EVERY_S", 0.05)
    monkeypatch.setattr(resources, "UNASKED_S", 0.4)
    w = resources.Watcher()
    for _ in range(2):
        end = time.monotonic() + 20
        while w.use([tmp_path / "not" / "yet"]) is None and time.monotonic() < end:
            time.sleep(0.02)
        use, thread = w.use([tmp_path / "not" / "yet"]), w._thread
        assert use.free[str(tmp_path / "not" / "yet")][0] > 0
        thread.join(10)
        assert not thread.is_alive() and w._thread is None


def test_asking_does_not_wait_for_the_system(monkeypatch):
    monkeypatch.setattr(resources, "read", lambda drives=(): time.sleep(1.0) or sample(0, 0, {}))
    w = resources.Watcher()
    began = time.perf_counter()
    for _ in range(100):
        w.use(["x"])
    assert time.perf_counter() - began < 0.3


def test_an_error_leaves_no_old_values(monkeypatch):
    def fails(drives=()):
        raise OSError("no")
    monkeypatch.setattr(resources, "read", fails)
    w = resources.Watcher()
    w.use()
    time.sleep(0.2)
    assert w.use() is None and w._thread.is_alive()


@pytest.fixture
def app():
    from PySide6 import QtWidgets

    from labstyle import apply_style
    a = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(a)
    return a


USE = Use(0.23, 0.08, 16, (13 * GB, 32 * GB), 2 * GB, 4, {"D:": (0.35, 0, 412e6)}, {})


def _shown(use, *folders):
    """{name: [value, with ! before it if it is red]}"""
    from pyris.gui.resources_bar import GAP, cells
    return {n: ["!" * red + v.replace(GAP, "") for v, red, _ in of_one] for n, of_one in cells(use, folders).items()}


def test_pyris_in_the_open_and_the_whole_computer_in_brackets(app):
    from dataclasses import replace
    use = replace(USE, free={"D:\\rec": (812 * GB, 2000 * GB)})
    assert _shown(use, "D:\\rec") == {"CPU": ["8 % (23 %)"], "RAM": ["6 % (41 %)"], "Disk write": ["412 MB/s"], "Disk free": ["812 GB"]}
    assert _shown(None) == {"CPU": ["–"], "RAM": ["–"]}
    got = _shown(use, "\\\\server\\gone")  # nobody knows how much is written there
    assert got["Disk write"] == ["–"] and got["Disk free"] == ["!gone –"]


def test_several_drives(app):
    from dataclasses import replace

    from pyris.gui.resources_bar import cells
    spaces = {"D:\\a": (812 * GB, 2000 * GB), "d:\\other": (812 * GB, 2000 * GB), "E:\\b": (300 * GB, 2000 * GB), "F:\\c": (1200 * GB, 2000 * GB),
              "G:\\d": (5 * GB, 100 * GB), "\\\\server\\movies\\x": (6 * GB, 20 * GB)}
    use = replace(USE, free=spaces, drives={"D:": (0.35, 0, 412e6), "E:": (0.95, 0, 1234e6), "F:": (0, 0, 0), "G:": (0, 0, 7e6)})
    folders = list(spaces)
    assert _shown(use, *folders[:2])["Disk free"] == ["812 GB"]  # two folders on one drive have the same space
    got = _shown(use, *folders[:5])
    assert got["Disk free"] == ["812 GB", "300 GB", "1,200 GB", "!G: 5 GB"]  # its name only when it is red
    assert got["Disk write"] == ["412 MB/s", "!E: 1,234 MB/s", "0 MB/s", "7 MB/s"]
    assert _shown(use, *folders)["Disk free"] == ["812 GB", "300 GB", "!G: 5 GB", "6 GB"]  # the fullest four
    tips = [tip for *_, tip in cells(use, folders[:5])["Disk free"]]
    assert tips[0] == "Disk D: 812 of 2,000 GB free, 59 % full\nRecordings go to D:\\a\nRecordings go to d:\\other"


def test_red_from_90_percent_on(app):
    from dataclasses import replace

    def red(use, *folders):
        return {n for n, of_one in _shown(use, *folders).items() if any(v.startswith("!") for v in of_one)}
    assert red(USE) == set()
    assert red(replace(USE, cpu=0.895)) == {"CPU"} and red(replace(USE, cpu=0.89)) == set()
    assert red(replace(USE, ram=(90, 100))) == {"RAM"}
    assert red(replace(USE, free={"X:\\a": (100, 1000)}), "X:\\a") == {"Disk free"} and red(replace(USE, free={"X:\\a": (110, 1000)}), "X:\\a") == set()


def test_each_number_has_its_place_and_its_tooltip(app, monkeypatch):
    from dataclasses import replace

    from pyris.gui import resources_bar
    monkeypatch.setattr(resources_bar.WATCHER, "use", lambda folders=(): None)
    bar = resources_bar.ResourcesBar(lambda: [])
    bar._timer.stop()
    spaces = {f"{d}:\\a": (free * GB, 1000 * GB) for d, free in zip("DEFG", (500, 600, 700, 50))}
    bar.resize(2000, 40)
    bar.show()
    for n in (4, 3, 1):
        bar.show_use(replace(USE, free=spaces), list(spaces)[:n])
        app.processEvents()
        assert [v.isVisible() for v in bar.values["Disk free"]] == [i < n for i in range(4)]
        if n == 4:
            for a, b in zip(bar.values["Disk free"], bar.values["Disk write"]):  # of the same drive, one above the other
                assert a.y() < b.y() and a.geometry().right() == b.geometry().right()
            assert len({v.y() for v in bar.values["Disk free"]}) == 1 and len({v.x() for v in bar.values["Disk free"]}) == 4
            assert bar.values["Disk free"][3].toolTip().startswith("Disk G: 50 of 1,000 GB free, 95 % full")
            assert "span" in bar.values["Disk free"][3].text() and "Disk F:" in bar.toolTip()
    bar.close()
    bar.deleteLater()


def test_nothing_moves_when_the_first_numbers_come(app, monkeypatch):
    from pyris.gui import resources_bar
    monkeypatch.setattr(resources_bar.WATCHER, "use", lambda folders=(): None)
    bar = resources_bar.ResourcesBar(lambda: [])
    bar._timer.stop()
    bar.show()
    assert not any(p.isVisible() for p in bar.parts.values())
    bar.show_use(USE, ["rec"])
    assert bar.sizeHint().height() == bar.minimumHeight()  # it had this height before
    bar.close()
    bar.deleteLater()


def test_what_has_no_room_is_left_out_whole(app, monkeypatch):
    from pyris.gui import resources_bar
    monkeypatch.setattr(resources_bar.WATCHER, "use", lambda folders=(): None)
    bar = resources_bar.ResourcesBar(lambda: [])
    bar._timer.stop()
    bar.show()
    bar.show_use(USE, ["rec"])
    seen = []
    for width in (bar.sizeHint().width(), bar.sizeHint().width() - 1, 1):
        bar.resize(width, 30)
        app.processEvents()
        seen.append([n[0] for n, p in bar.parts.items() if p.isVisible()])
    assert seen == [["CPU", "Disk free"], ["CPU"], []]
    bar.close()
    bar.deleteLater()


@pytest.mark.parametrize("rig", ["rig1-wf-2c", "rig2-2p", "rig4-2p-aux vrcontrol", "rig4-2p-aux vr", "rig4-2p-aux", "rig1-wf-optostim photometry", "rig4-ephys", "rig2-wf-1c eeg",
                                 "rig1-wf-1c-4x", "rig1-wf-1c-4x vrcontrol"])
def test_every_kind_of_window_has_it_once(app, rig, monkeypatch, tmp_path):
    from pyris import rigs
    from pyris.engine.config import load_config
    from pyris.gui.resources_bar import ResourcesBar
    known = rigs.rigs()[rig]
    if known.units:
        from pyris.gui import units_window
        load = units_window.load_config

        def own(path):
            cfg = load(path)
            if "save_folder" in cfg:
                cfg["save_folder"] = str(tmp_path / "data")
            if "vr_controller_file" in cfg:
                cfg["vr_controller_file"] = str(tmp_path / path.parent.name / "vr_controller.json")
            for key in ("stimulus_file", "vr_stimulus_file"):
                if cfg.get(key):
                    cfg[key] = str(tmp_path / path.parent.name / "vr_stimulus.json")
            cfg.update(_path=str(tmp_path / path.parent.name / "rig.yaml"),
                       records_folder=str(tmp_path / "records"), test_stack_id_folder=str(tmp_path / "ids"), lost_frames_folder=str(tmp_path / "lost"))
            return cfg
        monkeypatch.setattr(units_window, "load_config", own)
        monkeypatch.setattr(units_window.profiles, "last_used", lambda path: "")
        monkeypatch.setattr(units_window.profiles, "remember", lambda *a: None)
        w = units_window.window_class(known.engine)(known, True)
        timers, engines = [w.timer, *(x.timer for x in w.wins.values())], [x.engine for x in w.wins.values()]
    else:
        cfg = load_config(known.path)
        cfg.update(_simulate=True, _path=str(tmp_path / "rig.yaml"), records_folder=str(tmp_path / "records"),
                   test_stack_id_folder=str(tmp_path / "ids"), lost_frames_folder=str(tmp_path / "lost"), min_free_disk_gb=0)
        if "save_folder" in cfg:
            cfg["save_folder"] = str(tmp_path / "data")
        engine = rigs.load_class(known.engine)(cfg)
        w = rigs.load_class(known.engine, window=True)(engine)
        timers, engines = [w.timer], [engine]
    try:
        w.show()
        end = time.monotonic() + 30
        while time.monotonic() < end and "%" not in w.resources.values["CPU"][0].text():
            app.processEvents()
            time.sleep(0.01)
        assert [b for b in w.findChildren(ResourcesBar) if b.isVisible()] == [w.resources]
        assert "%" in w.resources.values["CPU"][0].text() and w.resources.toolTip().startswith("The part of pyRIS")
        assert (("Disk free", "Disk write") in w.resources._wanted) == (not rig.endswith((" vrcontrol", " vr")))
    finally:
        for t in timers:
            t.stop()
        for x in getattr(w, "wins", {}).values():
            x.ended = True
        for x in getattr(w, "guests", ()):  # its page ePhys has an engine of its own
            x.timer.stop()
            x.ended = True
            x.engine.shutdown()
        w.ended = w._closing = w._closed_all = True
        w.close()
        for e in engines:
            e.shutdown()
