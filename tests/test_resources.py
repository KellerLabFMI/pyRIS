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
    return Sample(at, busy, 4, (8 * GB, 32 * GB), (GB, 10 * GB), (12 * GB, 42 * GB), processes, **more)


def test_the_program_is_this_process_with_all_that_it_started():
    p = {1: Process(0, 5, 0, 0, 0, 0), 2: Process(1, 6, 0, 0, 0, 0), 3: Process(2, 7, 0, 0, 0, 0), 4: Process(0, 1, 0, 0, 0, 0),
         5: Process(1, 2, 0, 0, 0, 0)}  # older than 1: its parent had the same number before
    assert set(resources.own_processes(p, 1)) == {1, 2, 3}
    assert resources.own_processes(p, 99) == {}


def test_shares_of_the_whole_computer():
    old = sample(10.0, 100.0, {1: Process(0, 0, 50.0, GB, GB, 0)}, drives={"D:": (10.0, 5.0, 0, 0)})
    new = sample(12.0, 104.0, {1: Process(0, 0, 51.0, GB, GB, 2 * GB), 2: Process(1, 11, 1.0, 2 * GB, 3 * GB, GB),
                               9: Process(0, 0, 99.0, GB, GB, GB)}, drives={"D:": (12.0, 5.5, 2000, 4000)})
    u = resources.between(old, new, 1)
    assert u.cpu == pytest.approx(0.5) and u.cpu_own == pytest.approx(0.25)  # 4 s and 2 s of 2 s on 4 cores
    assert u.ram_own == 6 * GB  # the images that both have count once
    assert u.committed_own == 3 * GB and u.processes == 2
    assert u.drives["D:"] == pytest.approx((0.75, 1000, 2000))


def test_list_of_processes_as_windows_gives_it():
    def entry(following, pid, parent):
        b = bytearray(256)
        struct.pack_into("<I", b, 0, following)
        struct.pack_into("<q", b, 8, 100)
        struct.pack_into("<qqq", b, 32, 30_000_000, 10_000_000, 20_000_000)
        struct.pack_into("<QQ", b, 80, pid, parent)
        struct.pack_into("<Q", b, 144, 150)
        struct.pack_into("<Q", b, 184, 400)
        return bytes(b)
    assert resources.parse_processes(entry(256, 0, 0) + entry(0, 8, 4)) == {8: Process(4, 3.0, 3.0, 100, 50, 400)}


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
    assert 0 < u.ram[0] < u.ram[1] and u.committed_own < u.committed[0]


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


USE = Use(0.23, 0.08, 16, (13 * GB, 32 * GB), 2 * GB, (GB, 10 * GB), (12 * GB, 42 * GB), 3 * GB, 4, {"D:": (0.35, 0, 412e6)}, {})


def test_pyris_in_the_open_and_the_whole_computer_in_brackets(app):
    from dataclasses import replace

    from pyris.gui.resources_bar import GAP, words

    def shown(use, *folders):
        return {n: v.replace(GAP, "") for n, v, _ in words(use, folders)}
    use = replace(USE, free={"D:\\rec": (812 * GB, 2000 * GB)})
    assert shown(use, "D:\\rec") == {"CPU": "8 % (23 %)", "RAM": "6 % (41 %)", "Swap": "(10 %)", "Disk write": "412 MB/s", "Disk free": "812 GB"}
    assert [v for _, v, _ in words(None, [])] == ["–"] * 3
    got = shown(use, "\\\\server\\gone")  # nobody knows how much is written there
    assert got["Disk write"] == "–" and "–" in got["Disk free"]


def test_several_drives(app):
    from dataclasses import replace

    from pyris.gui.resources_bar import GAP, words
    d, e, f, g, n = (("D:\\a", (812 * GB, 2000 * GB)), ("E:\\b", (300 * GB, 2000 * GB)), ("F:\\c", (1200 * GB, 2000 * GB)),
                     ("G:\\d", (45 * GB, 100 * GB)), ("\\\\server\\movies\\x", (5 * GB, 20 * GB)))

    def rows(*folders, of="Disk free"):
        use = replace(USE, free=dict(folders), drives={"D:": (0.35, 0, 412e6), "E:": (0.95, 0, 1234e6), "F:": (0, 0, 0), "G:": (0, 0, 7e6)})
        return {n: v for n, v, _ in words(use, [f for f, _ in folders])}[of].replace(GAP, "_").split("<br>")
    assert rows(d) == rows(d, ("d:\\other", d[1])) == ["812 GB"]  # two folders on one drive have the same space
    assert rows(d, e) == ["D: 812 GB", "E: 300 GB"]
    assert rows(d, e, f) == ["D: 812 GB__F: 1,200 GB", "E: 300 GB"]
    assert rows(d, e, f, g) == ["D: 812 GB__F: 1,200 GB", "E: 300 GB__G: ___45 GB"]
    assert rows(d, e, f, g, n) == ["D: 812 GB__G:____ 45 GB", "E: 300 GB__movies _5 GB"]  # the fullest four
    first, second = rows(d, e, f, g, n, of="Disk write")
    assert first == "D: __412 MB/s__G:____ ___7 MB/s" and "span" in second  # E: is busy nearly all the time
    assert "E: 1,234 MB/s" in second and second.endswith("__movies ________–")


def test_red_from_90_percent_on(app):
    from dataclasses import replace

    from pyris.gui.resources_bar import words

    def red(use):
        return {n for n, v, _ in words(use, []) if "span" in v}
    assert red(USE) == set()
    assert red(replace(USE, cpu=0.895)) == {"CPU"} and red(replace(USE, cpu=0.89)) == set()
    assert red(replace(USE, ram=(90, 100))) == {"RAM"} and red(replace(USE, swap=(9, 10))) == {"Swap"}
    spaces = {"D:\\a": (100, 1000), "E:\\a": (110, 1000)}
    first, second = words(replace(USE, free=spaces), spaces)[-1][1].split("<br>")
    assert "span" in first and "span" not in second
    assert "span" in words(USE, ["X:\\gone"])[-1][1]  # nothing can be saved there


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
        seen.append([n for n, p in bar.parts.items() if p.isVisible()])
    assert seen == [["CPU", "RAM", "Swap", "Disk write", "Disk free"], ["CPU", "RAM", "Swap", "Disk write"], []]
    bar.close()
    bar.deleteLater()


@pytest.mark.parametrize("rig", ["rig1-wf-2c", "rig2-2p", "rig4-vrcontrol", "rig4-aux", "rig1-wf-1c-4x"])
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
            cfg.update(_path=str(tmp_path / path.parent.name / "rig.yaml"), save_folder=str(tmp_path / "data"),
                       records_folder=str(tmp_path / "records"), test_stack_id_folder=str(tmp_path / "ids"), lost_frames_folder=str(tmp_path / "lost"))
            return cfg
        monkeypatch.setattr(units_window, "load_config", own)
        monkeypatch.setattr(units_window.profiles, "last_used", lambda path: "")
        monkeypatch.setattr(units_window.profiles, "remember", lambda *a: None)
        w = units_window.UnitsWindow(known, True)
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
        while time.monotonic() < end and w.resources.values["CPU"].text() == "–":
            app.processEvents()
            time.sleep(0.01)
        assert [b for b in w.findChildren(ResourcesBar) if b.isVisible()] == [w.resources]
        assert "%" in w.resources.values["CPU"].text() and w.resources.toolTip().startswith("The part of pyRIS")
        assert ("Disk free" in w.resources._wanted) == (rig != "rig4-vrcontrol")
    finally:
        for t in timers:
            t.stop()
        for x in getattr(w, "wins", {}).values():
            x.ended = True
        w.ended = w._closing = w._closed_all = True
        w.close()
        for e in engines:
            e.shutdown()
