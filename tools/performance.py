"""Is this version slower than another one? Measures both on this computer, in turns, and says what differs much.

    uv run --extra twophoton python tools/performance.py                        (against origin/master)
    uv run --extra twophoton python tools/performance.py --against 1a2b3c4      (any commit, branch or tag)
    uv run --extra twophoton python tools/performance.py --since                (measures the fixed older version SINCE too)

Everything is simulated: no device is opened, no setting of this pyRIS is changed. It takes a few minutes; let the computer do nothing
else meanwhile. A time is the shortest of several rounds, because other programs can only make it longer. What looks much slower is measured
again before it is reported.

Much slower: by more than a quarter, and by more than what is lost in the noise of a computer (`least` below). Exit code 1 then, 2 if
something could not be measured, else 0. GitHub does this for pull requests (.github/workflows/tests.yml); CLAUDE.md says what follows.

Many small losses in a row are never much slower than the version just before. They show against SINCE, which stays the same over many
merges. That is reported, but does not change the exit code. tools/speed_note.py keeps the results of all merges.

A measurement is a function `measure_...` that gives {name: value}. It is run with the code of both versions, so it should use what
seldom changes. What the other version does not have yet is shown as new. Results have the unit at the end of their name.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
MUCH = 1.25
LEAST = {"s": 0.15, "ms": 1.0, "MB": 25.0}  # smaller differences are noise
RESULT = "RESULT "
# The fixed version. A newer one hides what was lost until then, so only the user decides to move it (CLAUDE.md).
SINCE = "b33e8dc985d2d27a629237600c153510d83c015a"  # 27 December 2026, common run 26 (#610); before: e7ebe2e, of 24 December


# ------------------------------------------------------------------ what is measured, each in a process of its own
def _folders() -> dict:
    """Settings by which nothing is written outside the folder of this measurement, see run()."""
    folder = Path(tempfile.gettempdir())
    return dict(save_folder=str(folder), records_folder=str(folder / "records"), min_free_disk_gb=0, test_stack_id_folder=str(folder / "ids"),
                lost_frames_folder=str(folder / "lost"))


def _window(rig: str):
    """A setup as main.py opens it, with simulated devices. Gives (seconds until it is drawn, application, engine, window)."""
    began = time.perf_counter()
    from PySide6 import QtWidgets

    from labstyle import apply_plot_style, apply_style
    from pyris import rigs
    app = QtWidgets.QApplication(sys.argv[:1])
    apply_style(app)
    apply_plot_style()
    known = rigs.rigs()[rig]
    if known.units:
        from pyris.gui.units_window import UnitsWindow
        window = UnitsWindow(known, True)
        engines = [w.engine for w in window.wins.values()]
    else:
        from pyris.engine.config import load_config
        cfg = load_config(known.path)
        cfg.update(_simulate=True, **_folders())
        engines = [rigs.load_class(known.engine)(cfg)]
        window = rigs.load_class(known.engine, window=True)(engines[0])
    window.resize(1920, 1010)
    window.show()
    app.processEvents()
    app.processEvents()
    took = time.perf_counter() - began
    for e in engines:
        e.wait_ready()
    return took, app, engines, window


def _end(engines) -> None:
    for e in engines:
        e.shutdown()
    sys.stdout.flush()
    os._exit(0)  # a window that asks something must not hold this up


def _image(images, i: int, brighter: float):
    """The i-th image. It is unlike the 63 before it, as those of a camera are: all of them in turns, brighter by so much each time. The histogram
    is counted every 0.1 s and drawn while it changes. When the images were only repeated, it met the same one again and again if one took about 6.3 ms,
    was not drawn any more, and the same program was a third quicker than with any other speed (#485)."""
    turn = i // len(images) % (64 // len(images))
    return images[i % len(images)] + images[0].dtype.type(turn * brighter)


def _live(rig: str, images, show) -> dict:
    """Opening the window, then new images as quickly as they can be drawn."""
    took, app, engines, window = _window(rig)
    window.timer.stop()
    panels = [p for p in window.panels if p.isVisible()]
    brighter = images[0].std() / 40

    def update(i):
        image = _image(images, i, brighter)
        began = time.perf_counter()
        window._tick()
        for p in panels:
            show(p, image, i)
        app.processEvents()
        return (time.perf_counter() - began) * 1000
    for i in range(10):
        update(i)
    ms = sorted(update(i) for i in range(60))
    out = {f"open {rig}, s": took, f"live images {rig}, ms": ms[len(ms) // 2]}
    try:
        from pyris.engine.pace import memory_mb
        out[f"memory {rig}, MB"] = memory_mb()
    except ImportError:
        pass
    began = time.perf_counter()
    for page in window.PAGES:  # each for the first time: many are built only then
        window.show_page(page)
        app.processEvents()
    out[f"all pages {rig}, s"] = time.perf_counter() - began
    print(RESULT + json.dumps(out), flush=True)
    _end(engines)


def measure_widefield():
    import numpy as np
    rng = np.random.default_rng(0)
    images = [(rng.gamma(2, 2000, (2048, 2048)) + 300).astype(np.uint16) for _ in range(4)]
    _live("rig1-wf-2c", images, lambda p, image, i: p.show_frame(image, [0, 0, 2048, 2048], 1, {"frame": i, "saturated": 0}))


def measure_two_photon():
    import numpy as np
    rng = np.random.default_rng(0)
    images = [(rng.gamma(2, 200, (400, 750)) - 100).astype(np.int16) for _ in range(4)]
    _live("rig2-2p", images, lambda p, image, i: p.show_frame(image, [0, 0, 750, 400], 1, {"frame": i, "saturated": 0}))


def measure_start():
    """The whole program from its start on, by main.py, with a user who takes no time to choose. The other measurements open a window
    without the logo and the choice before it, and load everything first."""
    began, out = time.perf_counter(), {}

    def there(what):
        out.setdefault(f"start to {what}, s", time.perf_counter() - began)
    from PySide6 import QtWidgets

    from pyris.engine import config, pace, profiles
    from pyris.gui import iris

    def paint(film, event, by=iris.Iris.paintEvent):
        by(film, event)
        there("logo")

    def choose(dialog):
        dialog.show()
        QtWidgets.QApplication.processEvents()
        there("choice of user")
        dialog.accept()
        return QtWidgets.QDialog.DialogCode.Accepted

    def end(_steps):  # main.py calls it when the window has been drawn
        there("window")
        print(RESULT + json.dumps(out), flush=True)
        engines = [w.engine for w in QtWidgets.QApplication.topLevelWidgets() if hasattr(w, "engine")]
        for e in engines:
            e.wait_ready()
        _end(engines)
    load_config = config.load_config
    config.load_config = lambda path: load_config(path) | _folders()
    iris.Iris.paintEvent, QtWidgets.QDialog.exec, pace.Steps.end = paint, choose, end
    profiles.remember = lambda *_: None
    from pyris import main
    main.main(["--rig", "rig1-wf-2c", "--simulate"])
    raise SystemExit("The program has ended without a window.")


def measure_four_setups():
    took, _app, engines, _w = _window("rig1-wf-1c-4x")
    print(RESULT + json.dumps({"open rig1-wf-1c-4x, s": took}), flush=True)
    _end(engines)


def measure_behaviour():
    """The behaviour camera while it runs: its window, drawing an image with the points in it, and how long after its arrival the points are
    known. The network is the small example, so that this is what the program itself takes, not a network."""
    took, app, engines, window = _window("behaviour-camera")
    engine, window.DRAWN_S = engines[0], 0
    window.timer.stop()
    window._tick()  # it begins to listen
    drawn, seen, end = [], None, time.monotonic() + 60
    while len(drawn) < 90 and time.monotonic() < end:
        frame = engine.latest()
        if frame is None or frame.points is None or frame.count == seen:
            time.sleep(0.002)
            continue
        seen, began = frame.count, time.perf_counter()
        window._tick()
        app.processEvents()
        drawn.append((time.perf_counter() - began) * 1000)
    if len(drawn) < 90:
        raise SystemExit(f"The tracking does not follow: {engine.tracking_state()[1]}")
    delays = sorted(p[1] for p in list(engine._points)[-60:])
    from pyris.engine.pace import memory_mb
    print(RESULT + json.dumps({"open behaviour-camera, s": took, "live images behaviour-camera, ms": sorted(drawn[30:])[30],
                               "points of an image behaviour-camera, ms": delays[len(delays) // 2], "memory behaviour-camera, MB": memory_mb()}), flush=True)
    _end(engines)


def _signals(rig: str, start, has_data, pause: float = 0.01, what: str = "signals") -> None:
    """Opening a window with traces, and drawing them while the simulated devices send. has_data(engine, window): there is something to draw. pause: in s, so
    long that something new has come each time."""
    took, app, engines, window = _window(rig)
    engine, window.DRAWN_S = engines[0], 0
    window.timer.stop()
    end = time.monotonic() + 60

    def update():
        began = time.perf_counter()
        window._tick()
        app.processEvents()
        return (time.perf_counter() - began) * 1000
    while engine.state == "starting" and time.monotonic() < end:
        update()
        time.sleep(0.01)
    start(window)
    while not has_data(engine, window):
        if time.monotonic() > end:
            raise SystemExit(f"Nothing comes from the simulated devices: {engine.state}, {window.problem_text()}")
        update()
        time.sleep(0.01)
    ms = []
    for _ in range(90):
        time.sleep(pause)
        ms.append(update())
    from pyris.engine.pace import memory_mb
    print(RESULT + json.dumps({f"open {rig}, s": took, f"live {what} {rig}, ms": sorted(ms[30:])[30], f"memory {rig}, MB": memory_mb()}), flush=True)
    _end(engines)


def _listens(window) -> None:
    if window.engine.state == "idle":
        window._listen()


def measure_fiber():
    from pyris.engine.fiber.simulation import CENTRES
    from pyris.engine.fiber.traces import Roi

    def start(window):
        window.engine.set_fibers([Roi(f"f{i}", *CENTRES[i], 20, number=i + 1) for i in (0, 4)])
        window.fibers_panel.show_fibers()
        window.fibers_panel.changed.emit()
        window._live()
    _signals("rig8-fiber", start, lambda e, w: len(w.traces_page.numbers) > 30, pause=0.05)


def measure_miniscope():
    """No setup of the lab has one, so it is made as in the start window."""
    from pyris import rigs
    from pyris.engine import newrig
    rigs.RIG_FOLDER = Path(tempfile.gettempdir()) / "rigs"
    cfg = newrig.empty("miniscope")
    for kind, device in (("camera", "miniscope-v4-bno"), ("board", "no-board"), ("commutator", "open-ephys-commutator")):
        newrig.choose(cfg, kind, device)
    newrig.write(rigs.RIG_FOLDER / "miniscope" / "rig.yaml", cfg)
    _signals("miniscope", lambda w: w._live(), lambda e, w: e.state == "live" and e.latest_frame(0) is not None, pause=0.05, what="images")


def measure_electrodes():
    _signals("xdaq-lfp", _listens, lambda e, w: e.state == "live" and e.now.get("behind_ms") is not None)


def measure_patch_clamp():
    _signals("rig4-ephys", _listens, lambda e, w: e.state == "live" and e.now.get("behind_ms") is not None)


def measure_recorder():
    _signals("rig1-wf-2c-aux", _listens, lambda e, w: e.state in ("live", "recording") and len(e.latest(5)[0]) > 0)


def measure_windows():
    """The windows without a setup."""
    began = time.perf_counter()
    from PySide6 import QtWidgets

    from labstyle import apply_plot_style, apply_style
    app = QtWidgets.QApplication(sys.argv[:1])
    apply_style(app)
    apply_plot_style()
    from pyris.gui.viewer_window import ViewerWindow
    out, windows = {}, []

    def opened(name, make):
        nonlocal began
        windows.append(make())
        windows[-1].show()
        app.processEvents()
        app.processEvents()
        out[f"open {name}, s"], began = time.perf_counter() - began, time.perf_counter()
    opened("data viewer", ViewerWindow)
    from pyris.gui.quests.window import TrainWindow
    opened("Train models", TrainWindow)
    print(RESULT + json.dumps(out), flush=True)
    sys.stdout.flush()
    os._exit(0)


def _shortest(f, times: int) -> float:
    out = []
    for _ in range(times):
        began = time.perf_counter()
        f()
        out.append(time.perf_counter() - began)
    return min(out)


def measure_find_reference():
    import numpy as np
    from pyris.engine.twophoton.register import Picture, find
    rng = np.random.default_rng(0)
    tissue = np.repeat(np.repeat(rng.normal(size=(2, 60, 100)), 8, 1), 8, 2)
    roi = (0, 0, 750, 400)
    a, b = (tissue[:, y:y + 400, x:x + 750] * 100 + rng.normal(size=(2, 400, 750)) * 60 for y, x in ((40, 20), (33, 31)))
    ref = Picture.of(a, roi)
    m = find(ref, Picture.of(b, roi))
    assert np.abs(np.abs(m.shift) - (11, 7)).max() < 0.5, f"found at {m.shift}"
    return {"Find reference, one image, ms": _shortest(lambda: find(ref, Picture.of(b, roi)), 3) * 1000}


def measure_files():
    """Writing: what the process of a camera has to do per frame, into the cache of the system. Reading: Playback."""
    import numpy as np
    from pyris.engine.playback import Player, Region
    from pyris.engine.twophoton.binfile import BinWriter
    from pyris.engine.widfile import WidWriter
    folder, rng = Path(tempfile.gettempdir()), np.random.default_rng(0)
    frames = [rng.integers(0, 4000, (1024, 1024)).astype(np.uint16) for _ in range(4)]
    path = folder / "S1-T1_ch525.wid"

    def write(make, at, images, n):
        at.unlink(missing_ok=True)
        w = make(at)
        for i in range(n):
            w.write(images[i % 4])
        w.close(False) if make is WidWriter else w.close()
    out = {"write 100 frames .wid, ms": _shortest(lambda: write(WidWriter, path, frames, 100), 5) * 1000}
    lines = [f.view(np.int16)[:400, :750].copy() for f in frames]
    out["write 200 frames .bin, ms"] = _shortest(
        lambda: write(lambda at: BinWriter(at, (400, 750)), folder / "S2-T1_ch525.bin", lines, 200), 5) * 1000
    path.with_suffix(".wii").write_text("FrameRate=100\n", encoding="utf-8")

    player = Player()

    def until(done, pause=0.0005):
        end = time.perf_counter() + 60
        while not done():
            errors = player.take_errors()
            assert not errors and time.perf_counter() < end, errors or "Playback does not answer"
            time.sleep(pause)

    def show(n):
        for i in range(n):
            player.request(i)
            until(player.take_frames, 0)  # a pause lasts about as long as a frame takes, and would be what is measured
    try:
        player.open(str(path))
        until(player.take_frames)
        out["Playback, 20 frames, ms"] = _shortest(lambda: show(20), 10) * 1000
        rois = iter([Region(name, "circle", x, 300, radius=20) for name, x in zip("abcde", range(200, 700, 100))])

        def trace():
            roi = next(rois)  # a new one each time, because a trace is calculated once
            player.set_regions([roi])
            until(lambda: (t := player.trace(0, roi)) and t.complete)
        out["Playback, trace of a ROI, ms"] = _shortest(trace, 5) * 1000
    finally:
        player.shutdown()
    return out


# What has to be done again and again while a recording runs, faster than the data come. One function for each part of the program: what an older
# version cannot do yet then costs only its own values.
def measure_signal_files():
    import datetime

    import numpy as np
    from pyris.engine.auxrec.lvdfile import LvdWriter
    from pyris.engine.ephys import oefile
    folder, rng, out = Path(tempfile.gettempdir()), np.random.default_rng(0), {}
    # 10 s of 16 channels at 10 kHz, in blocks of 0.1 s
    block, number = rng.normal(size=(1000, 16)), iter(range(1000))

    def lvd():
        w = LvdWriter(folder / f"{next(number)}.lvd", 10000, 16, datetime.datetime(2026, 1, 1), 10)
        for _ in range(100):
            w.write(block)
        w.close()
    out["write 10 s .lvd, ms"] = _shortest(lvd, 5) * 1000
    # 10 s of 64 electrodes at 30 kHz, in blocks of 5 ms
    electrodes = rng.normal(0, 50, (150, 64)).astype(np.int16)
    names = [{"name": f"CH{k + 1}", "units": "uV", "per_bit": 0.195} for k in range(64)]

    def electrode_file():
        w = oefile.StreamWriter(folder / f"S1-T{next(number)}", "EEG", 30000, names, 0, "test", "Rhythm Data")
        for _ in range(2000):
            w.write(electrodes)
        w.close()
    out["write 10 s of 64 electrodes, ms"] = _shortest(electrode_file, 5) * 1000
    return out


def measure_board_output():
    from pyris.engine.config import load_config
    from pyris.engine.timing import AcqParams, Roi, SensorModel, solve
    from pyris.engine.waveforms import Generator, OutputLines
    cfg = load_config("does-not-exist.yaml")
    schedule = solve(AcqParams(mode="minimal_crosstalk", exposure_s=9e-3, roi=Roi(424, 470, 1200, 1108)), SensorModel())
    gen = Generator(schedule, OutputLines.from_config(cfg), None, park_v=cfg["galvo"]["park_v"])
    return {"output of the board for 10 s, ms": _shortest(lambda: [gen.chunk(k * 10000, 10000) for k in range(100)], 5) * 1000}


def measure_closed_loop():
    """A tetrode at 30 kHz with spikes, in blocks of 8 samples, as with an answer within 1 ms."""
    import numpy as np
    from pyris.engine.ephys import detectors
    signal = np.random.default_rng(0).normal(0, 10, (6 * 30000, 4))
    for at in range(300, len(signal) - 100, 600):
        signal[at:at + 12] -= 150 * np.hanning(12)[:, None]

    def loop(kind, columns):
        """The last 2 s: before, it learns what is usual."""
        detector, x, learned = detectors.make({"name": kind, "kind": kind, "on": True}, 30000.0), signal[:, :columns], 4 * 30000
        for a in range(0, learned, 8):
            detector.feed(x[a:a + 8], a)
        began = time.perf_counter()
        for a in range(learned, len(x), 8):
            detector.feed(x[a:a + 8], a)
        return time.perf_counter() - began
    return {f"closed loop, 2 s, {words}, ms": min(loop(kind, columns) for _ in range(3)) * 1000
            for kind, columns, words in (("spikes", 4, "spikes of a tetrode"), ("band", 1, "strength of a band"), ("phase", 1, "phase"))}


def measure_fiber_means():
    import numpy as np
    from pyris.engine.fiber.traces import Roi, roi_means
    frame = np.random.default_rng(0).integers(0, 4000, (1200, 1920)).astype(np.uint16)
    fibers = [Roi(str(k), 200 + 180 * (k % 8), 200 + 250 * (k // 8), 60, number=k + 1) for k in range(24)]
    roi_means(frame, fibers)
    return {"24 fibres in 100 frames, ms": _shortest(lambda: [roi_means(frame, fibers) for _ in range(100)], 5) * 1000}


def _moving() -> list:
    """Images of a place that moves."""
    import numpy as np
    tissue = np.repeat(np.repeat(np.random.default_rng(0).gamma(0.5, 100, (110, 110)), 6, 0), 6, 1).astype(np.uint16)
    return [tissue[y:y + 600, x:x + 600] for y, x in ((20, 20), (22, 17), (18, 23), (21, 21))]


def measure_register():
    from pyris.engine.registration import Reference
    images, reference = _moving(), Reference()
    for image in images * 10:
        reference.find({0: image})
    return {"Register, 20 images, ms": _shortest(lambda: [reference.find({0: image}) for image in images * 5], 5) * 1000}


def measure_background():
    from pyris.engine.miniscope.background import without
    images = _moving()
    return {"miniscope, background of 20 images, ms": _shortest(lambda: [without(image, 12.0) for image in images * 5], 5) * 1000}


# What the data viewer calculates, and what is done with the files after a recording
def measure_traces():
    import numpy as np
    from pyris.engine.responses import Window, of_trace
    from pyris.engine.spikes import estimate
    rng = np.random.default_rng(0)
    trace = np.convolve(rng.random(60000) < 0.01, np.exp(-np.arange(90) / 20))[:60000] * 200 + rng.normal(1000, 10, 60000)
    window = Window(2.0, 5.0, 2.0, 0.0, 1.0)
    return {"Estimate spikes, 60000 frames, ms": _shortest(lambda: estimate(trace, 30.0, 0.7), 3) * 1000,
            "mean response to 300 stimuli, 10 ROIs, ms": _shortest(
                lambda: [of_trace(trace, 30.0, np.arange(10, 1910, 6.33), window) for _ in range(10)], 5) * 1000}


def measure_cells():
    import numpy as np
    from pyris.engine.twophoton import cellactivity
    pieces = np.random.default_rng(0).normal(100, 10, (120, 200, 300)).astype(np.float32)
    for k in range(20):
        y, x = 20 + 40 * (k // 7), 20 + 40 * (k % 7)
        pieces[5 * k:5 * k + 8, y:y + 10, x:x + 10] += 60
    return {"cells by their activity, ms": _shortest(lambda: cellactivity.find(pieces, (1.0, 1.0), 12.0, likely=0.2), 3) * 1000}


def measure_z_series():
    import numpy as np
    from pyris.engine.twophoton import hologram, render, sharpen
    from scipy import ndimage
    rng, size = np.random.default_rng(0), (2.0, 0.5, 0.5)
    volume = np.zeros((40, 256, 256), np.float32)
    volume[tuple(rng.integers(0, n, 400) for n in volume.shape)] = 1000
    volume = ndimage.gaussian_filter(volume, (1.5, 2, 2)) + rng.random(volume.shape).astype(np.float32) * 0.2
    scene = render.make_scene(volume, size)
    return {"Hologram, one view, ms": _shortest(
                lambda: hologram.draw([scene], render.turned(20, 30), hologram.Look("through"), [(0, 255, 0)]), 5) * 1000,
            "Deconvolve, 5 rounds, ms": _shortest(lambda: sharpen.sharpen(volume, size, (4.0, 1.0, 1.0), rounds=5), 3) * 1000}


def _recording() -> Path:
    import numpy as np
    from pyris.engine.widfile import WidWriter, write_wii
    rng, folder = np.random.default_rng(0), Path(tempfile.gettempdir()) / "recording"
    folder.mkdir()
    w = WidWriter(folder / "S1-T350001_ch525.wid")
    for _ in range(100):
        w.write(rng.poisson(800, (512, 512)).astype(np.uint16))
    w.close()
    write_wii(folder / "S1-T350001_ch525.wii", 10.0, 10, [0, 0, 512, 512], (512, 512))
    return folder


def measure_compression():
    from pyris.engine import compression
    wid, number = _recording() / "S1-T350001_ch525.wid", iter(range(100))
    return {"compress 100 frames, ms": _shortest(lambda: compression.compress_wid(wid, wid.with_name(f"{next(number)}.h5")), 3) * 1000}


def measure_one_file():
    from pyris.engine import combine
    folder = _recording()
    return {"one file for a recording, ms": _shortest(
        lambda: combine.combine("S1-T350001", [folder], folder.parent, images=True, again=True, say=lambda *_: None), 3) * 1000}


MEASURE = {n.removeprefix("measure_"): f for n, f in list(globals().items()) if n.startswith("measure_")}


# ------------------------------------------------------------------ the versions in turns
def run(what: str, code: Path) -> dict:
    """One measurement with the code in this folder; {"error": text} if it failed."""
    folder = tempfile.mkdtemp(prefix="pyris_speed_")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(code / "src"), str(code)]), "LAB_CONFIG": folder,
           **dict.fromkeys(("TMP", "TEMP", "TMPDIR"), folder), "PYTHONUTF8": "1"}
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    if sys.platform == "win32":
        env.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts"))
    try:
        p = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--measure", what], env=env, cwd=code, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=300)
        found = [line for line in p.stdout.splitlines() if line.startswith(RESULT)]
        if found:
            return json.loads(found[-1][len(RESULT):])
        return {"error": "\n".join((p.stderr.strip() or p.stdout.strip() or f"exit code {p.returncode}").splitlines()[-3:])}
    except subprocess.TimeoutExpired:
        return {"error": "not finished after 5 minutes"}
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def much_more(old: float, new: float, unit: str) -> bool:
    return new > MUCH * old and new - old > LEAST[unit]


class Comparison:
    """old: the version before, new: this one, fixed: the one that stays the same over many merges, if it is measured."""

    def __init__(self, old: Path, new: Path, fixed: Path | None = None, measure=run):
        self.code = {"old": old, "new": new} | ({"fixed": fixed} if fixed else {})
        self.measure = measure
        self.values: dict = {}  # name: {"old": [...], "new": [...], "fixed": [...]}
        self.errors: dict = {}  # (measurement, version): text
        self.of: dict = {}  # name: measurement

    def rounds(self, whats, n: int) -> None:
        for k in range(n):
            for what in whats:
                for version in list(self.code)[::1 if k % 2 == 0 else -1]:
                    got = self.measure(what, self.code[version])
                    print(f"{what}, {version} version:", ", ".join(f"{k} {v:.4g}" if isinstance(v, float) else f"{k} {v}" for k, v in got.items()), flush=True)
                    if "error" in got:
                        self.errors[what, version] = got["error"]
                        continue
                    for name, value in got.items():
                        self.of[name] = what
                        self.values.setdefault(name, {"old": [], "new": [], "fixed": []})[version].append(value)

    def best(self) -> dict:
        """{name: {"old": the lowest value or None, "new": ..., "fixed": ...}}"""
        return {name: {k: min(x, default=None) for k, x in v.items()} for name, v in self.values.items()}

    def slower(self) -> list[str]:
        return more(self.best(), "old")

    def crept(self) -> list[str]:
        return more(self.best(), "fixed")

    def failed(self) -> dict:
        """Only what this version cannot do; the others may not have it yet."""
        return {what: text for (what, version), text in self.errors.items() if version == "new"}

    def table(self) -> str:
        lines = [table(self.best(), "fixed" in self.code)]
        for what, text in self.failed().items():
            lines.append(f"| {what} | | could not be measured | | {'| ' if 'fixed' in self.code else ''}{text.splitlines()[-1].replace('|', '/')} |")
        return "\n".join(lines)


# ------------------------------------------------------------------ what the values say; also for tools/speed_note.py
OPENING, LIVE = ("open ", "start to ", "all pages "), ("live ", "points of an image ")
RECORDING = ("write ", "output of the board", "closed loop", "24 fibres", "Register", "miniscope, background")
GROUPS = ("Opening", "Live view", "Memory", "While recording", "Data viewer and finished files")


def group(name: str) -> str:
    """Which of GROUPS this measurement belongs to, so that the long list is easier to read."""
    if name.endswith(", MB") or name.startswith("memory "):
        return GROUPS[2]
    return next((g for g, starts in zip(GROUPS[:2] + GROUPS[3:], (OPENING, LIVE, RECORDING)) if name.startswith(starts)), GROUPS[-1])


def more(best: dict, than: str) -> list[str]:
    """The names of what is much more now than in that version ("old" or "fixed")."""
    return [name for name, v in best.items()
            if v[than] is not None and v["new"] is not None and much_more(v[than], v["new"], name.rsplit(", ", 1)[1])]


def change(before: float | None, now: float | None) -> str:
    return f"{100 * (now / before - 1):+.0f} %" if before and now else ""


def table(best: dict, fixed: bool) -> str:
    def number(x, unit):
        return "–" if x is None else f"{x:.2f} {unit}" if unit == "s" else f"{x:.1f} {unit}" if x < 100 else f"{x:.0f} {unit}"
    slower, crept = more(best, "old"), more(best, "fixed")
    lines = [f"| | Before | Now | Change |{' Since the fixed version |' if fixed else ''} |", f"|---|---:|---:|---:|{'---:|' if fixed else ''}---|"]
    last = None
    for name, v in sorted(best.items(), key=lambda x: GROUPS.index(group(x[0]))):
        if len(best) > 10 and group(name) != last:
            last = group(name)
            lines.append(f"| **{last}** | | | |{' |' if fixed else ''} |")
        what, unit = name.rsplit(", ", 1)
        old, new = v["old"], v["new"]
        verdict = "new" if old is None else "not measured any more" if new is None else "**much more**" if name in slower else \
            "**much more since the fixed version**" if name in crept else "much less" if much_more(new, old, unit) else ""
        since = f" {change(v['fixed'], new)} |" if fixed else ""
        lines.append(f"| {what} | {number(old, unit)} | {number(new, unit)} | {change(old, new)} |{since} {verdict} |")
    return "\n".join(lines)


def names(of: list[str]) -> str:
    return "; ".join(n.rsplit(", ", 1)[0] for n in of)


def _git(*args) -> str:
    return subprocess.run(["git", *args], cwd=HERE, check=True, capture_output=True, text=True, encoding="utf-8").stdout.strip()


def copies(to: Path, *commits: str) -> list[Path]:
    """This version, with what is not committed yet, and those versions. Copies without the settings and profiles of this computer, which
    only this one would have."""
    new = to / "now"
    for name in _git("ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0"):
        if name and (HERE / name).is_file():
            (new / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(HERE / name, new / name)
    out = [new]
    for i, commit in enumerate(commits):
        _git("archive", "--format=zip", "-o", str(to / f"{i}.zip"), commit)
        shutil.unpack_archive(to / f"{i}.zip", to / f"before{i}")
        out.append(to / f"before{i}")
    return out


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--against", default="origin/master", help="the version to compare with: commit, branch or tag")
    p.add_argument("--since", nargs="?", const=SINCE, help="measure a fixed older version too (without a commit: SINCE in this file)")
    p.add_argument("--rounds", type=int, default=3)
    p.add_argument("--only", nargs="*", choices=list(MEASURE), default=list(MEASURE))
    p.add_argument("--summary", type=Path, help="add the table to this file (Markdown)")
    p.add_argument("--json", type=Path, help="write the results to this file, for tools/speed_note.py")
    p.add_argument("--measure", choices=list(MEASURE), help=argparse.SUPPRESS)
    a = p.parse_args()
    if a.measure:
        import pyris
        if not Path(pyris.__file__).resolve().is_relative_to(Path.cwd().resolve()):
            raise SystemExit(f"This would measure another pyRIS: {pyris.__file__}")  # the installed one, if this version has none
        result = MEASURE[a.measure]()
        if result:
            print(RESULT + json.dumps(result), flush=True)
        return 0
    commit = _git("rev-parse", "--short", a.against + "^{commit}")
    since = _git("rev-parse", "--short", a.since + "^{commit}") if a.since else None
    parent = Path(tempfile.mkdtemp(prefix="pyris_versions_"))
    try:
        new, old, *fixed = copies(parent, commit, *([since] if since else []))
        c = Comparison(old, new, *fixed)
        c.rounds(a.only, a.rounds)
        again = sorted({c.of[name] for name in c.slower() + c.crept()})
        if again:
            print("Much slower, so measured again:", ", ".join(again))
            c.rounds(again, 2 * a.rounds)
    finally:
        shutil.rmtree(parent, ignore_errors=True)
    slower, failed = c.slower(), c.failed()
    end = (f"Much slower than before: {names(slower)}. A person has to review this before the merge."
           if slower else "Something could not be measured." if failed else "Nothing is much slower.")
    if since:
        end += f" The fixed version is {since}."
    if c.crept():
        end += f" Much slower than the fixed version: {names(c.crept())}."
    text = f"## Speed against {a.against} ({commit})\n\n{c.table()}\n\n{end}\n"
    print("\n" + text)
    if a.summary:
        with open(a.summary, "a", encoding="utf-8") as f:
            f.write(text)
    if a.json:
        a.json.write_text(json.dumps({"before": commit, "fixed": since, "values": c.best()}, indent=1), encoding="utf-8")
    return 1 if slower else 2 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
