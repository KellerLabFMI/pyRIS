"""Is this version slower than another one? Measures both on this computer, in turns, and says what differs much.

    uv run --extra digitizer-ni-flexrio python tools/performance.py                        (against the newest merged version)
    uv run --extra digitizer-ni-flexrio python tools/performance.py --against 1a2b3c4      (any commit, branch or tag)
    uv run --extra digitizer-ni-flexrio python tools/performance.py --since                (measures the fixed older version SINCE too)

Everything is simulated: no device is opened, no setting of this pyRIS is changed. It takes a few minutes; let the computer do nothing
else meanwhile. A time is the shortest of several rounds, because other programs can only make it longer. What looks much slower is measured
again before it is reported.

Much slower: by more than a quarter, and by more than what is lost in the noise of a computer (`least` below). Exit code 1 then, 2 if
something could not be measured, else 0. GitHub does this for pull requests (.github/workflows/tests.yml); CLAUDE.md says what follows.

Many small losses in a row are never much slower than the version just before. They show against SINCE, which stays the same over many
merges. That is reported, but does not change the exit code. tools/speed_note.py keeps the results of all merges.

Most of it measures the modules of pyRIS, each on a setup that is made for it (_made) and has nothing else, so what is found holds for any setup, also
for devices that no rig of the lab has. Only what depends on how a whole setup is put together is measured with some of the lab's (rigs/). A new
module, or a new kind of device that has to keep up with a recording, gets a measurement of its own here.

A measurement is a function `measure_...` that gives {name: value}. It is run with the code of both versions, so it should use what
seldom changes. What the other version does not have yet is shown as new. Results have the unit at the end of their name.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing
import os
import re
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


def _window(rig: str, **settings):
    """A setup as main.py opens it, with simulated devices. settings: such as storage={...}, those that this version has. Gives (seconds until it is drawn, application, engine, window)."""
    began = time.perf_counter()
    from PySide6 import QtWidgets

    from labstyle import apply_plot_style, apply_style
    from pyris import rigs
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv[:1])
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
        for part, values in settings.items():
            cfg[part].update({k: v for k, v in values.items() if k in cfg[part]})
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
    for p in multiprocessing.active_children():  # those of the pages: they would go on, and hold the output of this process open
        p.terminate()
    sys.stdout.flush()
    os._exit(0)  # a window that asks something must not hold this up


def _image(images, i: int, brighter: float):
    """The i-th image. It is unlike the 63 before it, as those of a camera are: all of them in turns, brighter by so much each time. The histogram
    is counted every 0.1 s and drawn while it changes. When the images were only repeated, it met the same one again and again if one took about 6.3 ms,
    was not drawn any more, and the same program was a third quicker than with any other speed (#485)."""
    turn = i // len(images) % (64 // len(images))
    return images[i % len(images)] + images[0].dtype.type(turn * brighter)


def _made(name: str, engine: str, cameras: int = 0, tracking: str = "", **devices) -> str:
    """A setup of this one module, on no rig of the lab: the defaults of its engine with these devices (names of files in devices/). Gives its name."""
    import copy

    from pyris import rigs
    from pyris.engine import config, newrig
    cfg = config.complete(copy.deepcopy(config.defaults(engine)))
    cfg["rig"] = {"title": name, "engine": engine, "computers": [], "ready": False, "made_in_pyris": True}
    for kind, device in devices.items():
        newrig.choose(cfg, kind, device)
    if tracking:
        cfg["tracking"]["model"] = tracking
    if cameras:
        newrig.set_cameras(cfg, cameras)
    rigs.RIG_FOLDER = Path(tempfile.gettempdir()) / "rigs"
    newrig.write(rigs.RIG_FOLDER / name / "rig.yaml", cfg)
    return name


def _pages(rig: str, app, window) -> dict:
    """Memory now, and each page for the first time: many are built only then."""
    from pyris.engine.pace import memory_mb
    out = {f"memory {rig}, MB": memory_mb()}
    if not hasattr(window, "show_page"):  # several setups in one window
        return out
    began = time.perf_counter()
    for page in window.PAGES:
        window.show_page(page)
        app.processEvents()
    return out | {f"all pages {rig}, s": time.perf_counter() - began}


def _opens(rig: str) -> None:
    """Opening the window, then all its pages."""
    took, app, engines, window = _window(rig)
    print(RESULT + json.dumps({f"open {rig}, s": took} | _pages(rig, app, window)), flush=True)
    _end(engines)


def _live(rig: str, images, show) -> None:
    """Opening the window, then new images as quickly as they can be drawn, then all pages."""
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
    print(RESULT + json.dumps({f"open {rig}, s": took, f"live images {rig}, ms": ms[len(ms) // 2]} | _pages(rig, app, window)), flush=True)
    _end(engines)


# ---- the setups of the lab: only what depends on how one is put together. What a module does is measured further below
def measure_dual_camera():
    _opens("rig1-wf-2c")


def measure_two_photon_rig():
    _opens("rig2-2p")


def measure_four_setups():
    _opens("rig1-wf-1c-4x")


def measure_auxiliary():
    """The recorder with stimulation, VR controller and behaviour camera as its pages."""
    _opens("rig1-wf-2c-aux")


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


# ---- the modules, each on a setup of its own that has nothing else. MODULES says which engine is measured where (tests/test_performance_tool.py)
def _camera_images(size: int):
    import numpy as np
    rng = np.random.default_rng(0)
    return [(rng.gamma(2, 2000, (size, size)) + 300).astype(np.uint16) for _ in range(4)]


def measure_widefield():
    _live(_made("widefield", "widefield", cameras=1), _camera_images(2048),
          lambda p, image, i: p.show_frame(image, [0, 0, 2048, 2048], 1, {"frame": i, "saturated": 0}))


def measure_three_cameras():
    _live(_made("three-cameras", "widefield", cameras=3), _camera_images(2048),
          lambda p, image, i: p.show_frame(image, [0, 0, 2048, 2048], 1, {"frame": i, "saturated": 0}))


def _detector_images(height: int, width: int):
    import numpy as np
    rng = np.random.default_rng(0)
    return [(rng.gamma(2, 200, (height, width)) - 100).astype(np.int16) for _ in range(4)]


def measure_two_photon():
    _live(_made("two-photon", "twophoton"), _detector_images(400, 750),
          lambda p, image, i: p.show_frame(image, [0, 0, 750, 400], 1, {"frame": i, "saturated": 0}))


def measure_two_photon_miniscope():
    """A MEMS mirror and a focus lens. Its images are corrected for the distortion of the mirror before they are drawn."""
    correction = _correction(256)

    def show(p, image, i):
        image, place = correction.image(image, (0, 0, 256, 256))
        p.show_frame(image, place, 1, {"frame": i, "saturated": 0})
    _live(_made("two-photon-miniscope", "twophoton", scanner="ni-mems", digitizer="ni-analog-pmts", stage="focus-lens"), _detector_images(256, 256), show)


def _correction(size: int):
    """For a mirror that bends the image by a few pixels, from crossings of a grid."""
    from pyris.engine.twophoton.distortion import Distortion, fit
    spacing, at = 50.0, range(12, size - 11, 24)
    points = [{"x": x + 6 * ((y / size) - 0.5) ** 2, "y": y + 8 * ((x / size) - 0.5) ** 2, "i": i, "j": j} for i, x in enumerate(at) for j, y in enumerate(at)]
    return Distortion((size, size), 0, [fit(points, spacing, (size, size))[0]]).at(0)


def measure_behaviour():
    """The behaviour camera while it runs: its window, drawing an image with the points in it, and how long after its arrival the points are
    known. The network is the small example, so that this is what the program itself takes, not a network."""
    rig = _made("behaviour", "behaviour", tracking="example")
    took, app, engines, window = _window(rig)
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
    print(RESULT + json.dumps({f"open {rig}, s": took, f"live images {rig}, ms": sorted(drawn[30:])[30],
                               f"points of an image {rig}, ms": delays[len(delays) // 2]} | _pages(rig, app, window)), flush=True)
    _end(engines)


def measure_live_while_recording():
    """How long after its arrival in the computer an image is on the screen: live view alone, and while each kind of file is recorded. In turns, there and back."""
    _took, app, engines, window = _window(_made("two-cameras", "widefield", cameras=2), storage={"record_nwb": True})
    engine, storage, seconds = engines[0], engines[0].cfg["storage"], 4
    came, shown = {}, {}
    latest = engine.latest_frame

    def get(i):
        at = int(engine.previews[i].head[6]) / 1e9
        got = latest(i)
        if got is not None:
            came[i] = at
        return got
    engine.latest_frame = get

    def until(done, most, delays=None):
        end = time.perf_counter() + most
        while not done() and time.perf_counter() < end:
            app.processEvents()
            if delays is not None:
                delays += [(time.perf_counter() - at) * 1000 for at in came.values()]
            came.clear()
            time.sleep(0.0005)
    kinds = ["live view", "live view while recording .wid", *(["live view while recording .nwb"] if "record_nwb" in storage else [])]
    until(lambda: False, 3)  # the processes of the cameras load what they need
    for kind in kinds + kinds[::-1]:
        if kind == "live view":
            engine.start_live()
        else:
            storage["record_nwb"] = kind.endswith(".nwb")
            engine.start_recording(duration_s=seconds + 1)
        until(lambda: False, 1)
        until(lambda: False, seconds - 1, shown.setdefault(kind, []))
        lost = [] if kind == "live view" else engine.job["parts"][0]["results"]
        if kind == "live view":
            engine.stop()
        until(lambda: engine.state == "idle", 60)
        if engine.state != "idle" or lost and any(r["lost"] or r["write_error"] for r in lost.values()):
            raise SystemExit(f"{kind}: the recording was not as it should be: {lost}")
    out = {}
    if min(map(min, shown.values())) > 1e4:
        raise SystemExit("This version does not say when an image came")
    for kind, delays in shown.items():
        delays.sort()
        out[f"{kind}: image on the screen after, ms"] = delays[len(delays) // 2]
        out[f"{kind}: 95 % of the images after, ms"] = delays[int(0.95 * (len(delays) - 1))]
    print(RESULT + json.dumps(out), flush=True)
    _end(engines)


def measure_tracking_while_recording():
    """How long after the arrival of an image of the behaviour camera its points are known, and how many images per second are followed: alone, and while
    two widefield cameras record each kind of file on the same computer. With a real network, that of the mouse from the side."""
    import numpy as np
    _took, app, cameras, _w = _window(_made("behaviour", "behaviour"), simulation={"first_s": 1e6})  # it gets no start signal: a recording of its own would come now and then
    _took, app, engines, _w2 = _window(_made("two-cameras", "widefield", cameras=2), storage={"record_nwb": True})
    tracking, engine, storage, seconds = cameras[0], engines[0], engines[0].cfg["storage"], 5

    def until(done, most):
        end = time.perf_counter() + most
        while not done() and time.perf_counter() < end:
            app.processEvents()
            time.sleep(0.001)
        return done()
    tracking.set_tracking(on=True, method="network", model="models/behaviour/mouse_from_the_side.onnx", binning=2)
    until(lambda: False, 3)
    if not until(lambda: tracking.tracking_status == "ready" and len(tracking._points) > 20, 60):
        raise SystemExit(f"The tracking does not follow: {tracking.tracking_state()[1]}")
    kinds = ["tracking", "tracking while recording .wid", *(["tracking while recording .nwb"] if "record_nwb" in storage else [])]
    delays, rates = {k: [] for k in kinds}, {k: [] for k in kinds}
    for kind in kinds + kinds[::-1]:
        if kind != "tracking":
            storage["record_nwb"] = kind.endswith(".nwb")
            engine.start_recording(duration_s=seconds + 1)
            until(lambda: False, 1)
        began = time.perf_counter()
        until(lambda: False, seconds - 1)
        got = [p for p in list(tracking._points) if p[0] >= began]
        delays[kind] += [p[1] for p in got]
        rates[kind].append(len(got) / (seconds - 1))
        lost = engine.job["parts"][0]["results"] if kind != "tracking" else {}
        if not until(lambda: engine.state == "idle", 60) or any(r["lost"] or r["write_error"] for r in lost.values()):
            raise SystemExit(f"{kind}: the recording was not as it should be: {lost}")
    out = {}
    for kind in kinds:
        if not delays[kind]:
            raise SystemExit(f"{kind}: no points")
        out[f"{kind}: points after, ms"] = float(np.median(delays[kind]))
        out[f"{kind}: 95 % of the points after, ms"] = float(np.percentile(delays[kind], 95))
        out[f"{kind}: from one followed image to the next, ms"] = 1000 / float(np.mean(rates[kind]))
    print(RESULT + json.dumps(out), flush=True)
    _end([*cameras, *engines])


def _signals(rig: str, start, has_data, pause: float = 0.01, what: str = "signals") -> None:
    """Opening a window with traces, and drawing them while the simulated devices send. has_data(engine, window): there is something to draw. pause: in s, so
    long that something new has come each time."""
    took, app, engines, window = _window(rig)
    engine, window.DRAWN_S = engines[0], 0
    window.DRAWING = 1.0  # each time, however long it takes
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
    print(RESULT + json.dumps({f"open {rig}, s": took, f"live {what} {rig}, ms": sorted(ms[30:])[30]} | _pages(rig, app, window)), flush=True)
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
    _signals(_made("fiber", "fiber"), start, lambda e, w: len(w.traces_page.numbers) > 30, pause=0.05)


def measure_miniscope():
    _signals(_made("miniscope", "miniscope", camera="miniscope-v4-bno", board="no-board", commutator="open-ephys-commutator"), lambda w: w._live(),
             lambda e, w: e.state == "live" and e.latest_frame(0) is not None, pause=0.05, what="images")


def _shows_traces(engine, window) -> bool:
    return engine.state == "live" and engine.now.get("behind_ms") is not None


def measure_electrodes():
    _signals(_made("electrodes", "electrodes"), _listens, _shows_traces)


def measure_human_eeg():
    _signals(_made("human-eeg", "electrodes", electrodes="openbci-cyton"), _listens, _shows_traces)


def measure_person_world():
    """The virtual reality for a person: what each picture needs before it is drawn."""
    from pyris.engine.person import settings, walk
    from pyris.engine.person.plan import screen_values
    s = {**settings.PERSON_STIMULI, "show": settings.WORLD_, "seed": 1}
    s["world"] = {**s["world"], "stimulus": "tunnel_2d", "by": "stick", "mismatch": {**s["world"]["mismatch"], "on": True}}
    plan, screen = walk.Walk(s), screen_values({**s["screen"], **settings.SIMULATED_SCREEN})

    def pictures():
        loop, someone = walk.Loop(plan.plan), walk.Someone(plan.plan)
        for k in range(12000):
            t = k / 120
            walk.on_screen(plan, loop, loop.step(t, someone(t)), screen)
    return {"virtual reality for a person, 12000 pictures, ms": _shortest(pictures, 3) * 1000, "its plan, ms": _shortest(lambda: walk.Walk(s), 5) * 1000}


def measure_neuropixels():
    """All 384 channels of a probe."""
    _signals(_made("neuropixels", "electrodes", electrodes="neuropixels-pxi"), _listens, _shows_traces)


def measure_patch_clamp():
    _signals(_made("patch-clamp", "ephys"), _listens, _shows_traces)


def _records(engine, window) -> bool:
    return engine.state in ("live", "recording") and len(engine.latest(5)[0]) > 0


def measure_recorder():
    _signals(_made("recorder", "auxrec"), _listens, _records)


def measure_noisy_recorder():
    """With noise, as every real input has it: a line that is not smooth can take many times as long to draw."""
    import numpy as np
    def start(window):
        latest, noise = window.engine.latest, np.random.default_rng(0).normal(0, 0.05, (200000, 1))

        def noisy(seconds):
            t, v = latest(seconds)
            return t, v + noise[:len(v)]
        window.engine.latest = noisy
        _listens(window)
    _signals(_made("noisy-recorder", "auxrec"), start, _records, what="noisy signals")


def measure_photometry():
    """Two lights in turn and one detector."""
    _signals(_made("photometry", "photometry"), _listens, _records)


def measure_vr():
    _opens(_made("vr", "vr"))


def measure_vr_controller():
    _opens(_made("vr-controller", "vrcontrol"))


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
    try:
        from pyris.engine.quests.own import Shelf
        from pyris.gui.quests.own_dialog import OwnDialog
        opened("New quest", lambda: OwnDialog(None, Shelf(None)))
    except ImportError:  # versions before #726
        pass
    try:
        from pyris.gui.quests.template_maker import TemplateMaker
        opened("Make a template of ROIs", TemplateMaker)
    except ImportError:  # versions before #763
        pass
    try:
        from pyris.gui.quests.label_dialog import LabelDialog
        opened("Label a folder", lambda: LabelDialog(None, "A", ""))
    except ImportError:  # versions before #759
        pass
    try:
        from pyris.gui.align_window import AlignWindow
        from pyris.gui.place_window import PlaceWindow
        opened("Align channels", lambda: AlignWindow(windows[0].playback))
        opened("Auto ROIs, widefield", lambda: PlaceWindow(windows[0].playback))
        out["align two channels, s"] = _aligning()
        began = time.perf_counter()
    except ImportError:  # versions before #763
        pass
    try:
        from pyris.engine import aligned
        out["aligned copy of one image, ms"] = 1000 * _laying(aligned)
    except ImportError:  # versions before #763
        pass
    try:
        from pyris.engine.quests import template
        out["place a template of 900 ROIs, ms"] = 1000 * _placing(app, template)
    except ImportError:  # versions before #763
        pass
    try:
        from pyris.engine.quests import electrodes
        out["look for electrodes, s"] = _electrodes(electrodes)
    except ImportError:  # versions before #763
        pass
    print(RESULT + json.dumps(out), flush=True)
    sys.stdout.flush()
    os._exit(0)


def _aligning() -> float:
    """s, until the place of one camera on the other is found: 1024 x 1024 pixels, turned and in a mirror."""
    import numpy as np

    from pyris.engine import coregister
    y, x = np.mgrid[:1024, :1024]
    vessels = sum(np.exp(-((x * np.cos(a) + y * np.sin(a) - at + 40 * np.sin((x - y) / (90 + 9 * k))) / 7) ** 2) for k, (a, at) in enumerate(((0.3, 500), (1.2, 700), (2.0, 200), (2.6, -300), (0.9, 900))))
    image = 5000 * np.exp(-((x - 512) ** 2 + (y - 512) ** 2) / 500 ** 2) * (1 - 0.3 * vessels) + 100
    return _shortest(lambda: coregister.find(image, image[::-1, ::-1][:, ::-1]), 1)


def _laying(aligned) -> float:
    """s, until an image of 1200 x 1107 pixels lies as that of the first camera."""
    from types import SimpleNamespace

    import numpy as np
    movie = SimpleNamespace(height=1107, width=1200, placed=np.array([0.999, 0.03, 1190.0, 4.0, 1.0]))
    lay, image = aligned.Lay(movie, movie, (False, False)), np.random.default_rng(0).integers(0, 60000, (1107, 1200), np.uint16)
    return _shortest(lambda: lay(image, 14), 5)


def _electrodes(electrodes) -> float:
    """s, for an image without any, 1108 x 1220 pixels: what every user of Auto ROIs waits for, also without a probe."""
    import numpy as np
    y, x = np.mgrid[:1108, :1220]
    image = 100 + 1500 * np.exp(-((x - 610) ** 2 + (y - 554) ** 2) / 500 ** 2) * (1 + 0.3 * np.sin(x / 40) * np.cos(y / 50))
    rois = electrodes.probe()
    return _shortest(lambda: electrodes.on(image, rois), 2)


def _placing(app, template) -> float:
    """s, until a step with the mouse is seen."""
    import numpy as np
    from PySide6 import QtWidgets

    from pyris.engine.quests.files import Question
    from pyris.engine.quests.play import Play
    from pyris.gui.quests.board import Board
    rois = template.made([(f"{i} {j}", [(i, j), (i + 0.8, j), (i + 0.8, j + 0.8), (i, j + 0.8)]) for i in range(30) for j in range(30)])
    image = np.random.default_rng(0).integers(0, 255, (1, 1024, 1024), np.uint8)
    ask = QtWidgets.QWidget()
    QtWidgets.QVBoxLayout(ask)
    board, question = Board(ask, QtWidgets.QWidget()), Question("place-a", "rig", "a", image, name="a_0000")
    play = Play(question, first=rois.start(1024, 1024))
    board.resize(1200, 800)
    board.show()
    board.set_play(play, rois)
    app.processEvents()

    def step():
        play.lay(template.moved(play.placed, 1, 1))
        board.show_marks()
        board.grab()
    return _shortest(step, 10)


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
    out |= _viewer(path, "Playback")
    try:
        from pyris.engine.nwbmovie import NwbWriter
        from pyris.engine.playback import NwbMovie  # noqa: F401
    except ImportError:
        return out
    path = folder / "S1-T2_ch525.nwb"
    w = NwbWriter(path, "ch525", frames[0].shape, 100, 100.0, {})
    out["write 100 frames .nwb, ms"] = _shortest(lambda: [w.write(frames[i % 4]) for i in range(100)], 1) * 1000
    w.close(False)
    w.finish({})
    return out | _viewer(path, "Playback of .nwb")


def _viewer(path: Path, called: str) -> dict:
    """The answers of the data viewer: opening, the next images, one from anywhere, the trace of a ROI."""
    from pyris.engine.playback import Player, Region
    out, player = {}, Player()

    def until(done, pause=0.0005):
        end = time.perf_counter() + 60
        while not done():
            errors = player.take_errors()
            assert not errors and time.perf_counter() < end, errors or "Playback does not answer"
            time.sleep(pause)

    def show(frames):
        for i in frames:
            player.request(i)
            until(player.take_frames, 0)  # a pause lasts about as long as a frame takes, and would be what is measured

    def open_it():
        player.open(str(path))
        until(player.take_frames, 0)
    try:
        out[f"{called}, open, ms"] = _shortest(open_it, 5) * 1000
        out[f"{called}, 20 frames, ms"] = _shortest(lambda: show(range(20)), 10) * 1000
        out[f"{called}, 20 frames from anywhere, ms"] = _shortest(lambda: show([37 * i % 100 for i in range(1, 21)]), 10) * 1000
        rois = iter([Region(name, "circle", x, 300, radius=20) for name, x in zip("abcde", range(200, 700, 100))])

        def trace():
            roi = next(rois)  # a new one each time, because a trace is calculated once
            player.set_regions([roi])
            until(lambda: (t := player.trace(0, roi)) and t.complete)
        out[f"{called}, trace of a ROI, ms"] = _shortest(trace, 5) * 1000
    finally:
        player.shutdown()
    return out


def measure_saved_lifetimes():
    """A file with lifetimes in the data viewer: 20 images of two detectors."""
    import numpy as np
    import tifffile
    from pyris.engine import formats
    from pyris.engine.playback import Region
    from pyris.engine.twophoton.flim import decay, saved
    path, rng = Path(tempfile.gettempdir()) / "a.flim", np.random.default_rng(0)
    share = decay.curve(decay.Clock(200, 12.5, bins=62), [2.5], [1.0], 1.5, 0.1)
    page = rng.poisson(100 * share, (2, 256, 256, len(share))).astype(np.uint8).reshape(1, -1)
    text = "\n".join(["State.Acq.pixelsPerLine = 256;", "State.Acq.linesPerFrame = 256;", "State.Acq.nChannels = 2;", f"State.Spc.spcData.n_dataPoint = {len(share)};",
                      "State.Spc.spcData.resolution = [200, 200];", "State.Spc.datainfo.syncRate = [80000000, 0];", "Format = Linear;"])
    with tifffile.TiffWriter(path) as f:
        for _ in range(20):
            f.write(page, description=text, metadata=None, contiguous=False)
    movie, rois = formats.movies_of(path)[0], [Region(str(k), "circle", 40 + 40 * k, 128, radius=15) for k in range(5)]
    view = saved.load(movie, rois)
    response = saved.response_of(view.decays[0, 0], view.clock)
    out = {"lifetimes of a file, 20 images, ms": _shortest(lambda: saved.load(movie, rois), 3) * 1000}
    return out | {"lifetime of each pixel, ms": _shortest(lambda: view.tau(0, response, 3), 5) * 1000}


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


def measure_distortion():
    correction, images = _correction(512), _detector_images(512, 512)
    return {"distortion of a MEMS mirror, 20 images, ms": _shortest(lambda: [correction.image(image, (0, 0, 512, 512)) for image in images * 5], 5) * 1000}


def measure_averaging():
    """Two lines and four frames of two detectors become one."""
    import copy

    from pyris.engine.twophoton.scan import make_plan
    from pyris.engine.twophoton.settings import TWOPHOTON
    from pyris.engine.twophoton.worker import Averager
    import numpy as np
    cfg = copy.deepcopy(TWOPHOTON)
    cfg["acquisition"].update(line_average=2, frame_average=4)
    plan = make_plan(cfg)
    frames = np.random.default_rng(0).integers(-100, 2000, (4, plan.channels, plan.swept_lines, plan.shape[1])).astype(np.int16)

    def average():
        averager = Averager(plan)
        done = [f for i in range(40) for f in averager.add(i, frames[i % 4])]
        assert len(done) == 10
    return {"average lines and frames, 40 frames, ms": _shortest(average, 5) * 1000}


def measure_demultiplex():
    """30 s of a detector with two lights in turn, in blocks of 0.1 s."""
    import numpy as np
    from pyris.engine.photometry.demultiplex import Demultiplexer
    rng, light = np.random.default_rng(0), np.arange(300_000) // 5 % 6  # 2 of 6 parts for each light, 1 dark after it
    signal = np.stack([rng.normal(0.1, 0.01, 300_000) + (light % 3 < 2), 5.0 * (light < 2), 5.0 * ((light > 2) & (light < 5))], axis=1)

    def take_apart():
        d = Demultiplexer(0, [1, 2], 2.5, 2)
        assert sum(len(d.feed(signal[k:k + 1000])) for k in range(0, len(signal), 1000)) > 19_900
    return {"photometry, two lights apart for 30 s, ms": _shortest(take_apart, 5) * 1000}


def measure_arena():
    """The animal in images from above."""
    import copy

    from pyris.drivers.behaviour_camera.simulated import SimulatedBehaviourCamera
    from pyris.engine.behaviour import trackers
    from pyris.engine.behaviour.settings import BEHAVIOUR
    cfg = copy.deepcopy(BEHAVIOUR)
    cfg["tracking"].update(method="arena", binning=2)
    camera = SimulatedBehaviourCamera(cfg)
    camera.open()
    images = [camera.draw(n) for n in range(60)]

    def follow():
        tracker = trackers.load(cfg["tracking"], images[0].shape[1], images[0].shape[0])
        for n, image in enumerate(images):
            tracker.t = 100 + n / 30
            tracker.find(image)
    return {"arena, 60 images, ms": _shortest(follow, 5) * 1000}


# What the drivers do with the data of devices that no rig of the lab has. The devices are the imitations of tests/, of the same version as the driver
def _imitation(name: str):
    """(module of tests/, what replaces parts of modules)"""
    import importlib

    import pytest
    sys.path.insert(0, str(Path.cwd() / "tests"))
    return importlib.import_module(name), pytest.MonkeyPatch()


def _reads(board, prepare, samples: int = 30000) -> float:
    """The shortest time to read so many samples, in ms. prepare(): lay out what will be read, because the imitation is slower than the driver."""
    board.now = lambda: board._taken  # nothing is late, so the blocks are as small as they get
    times = []
    for _ in range(3):
        prepare()
        got, began = 0, time.perf_counter()
        while got < samples:
            got += len(board.read())
        times.append(time.perf_counter() - began)
    assert board.lost == 0
    return min(times) * 1000


def measure_neuropixels_driver():
    import numpy as np
    from pyris.engine.ephys.device import usual_channels
    t, patch = _imitation("test_neuropixels")
    cfg = t.settings()
    cfg["channels"] = usual_channels("neuropixels-pxi")
    board, library = t.imitated(patch, cfg)
    board.open()
    make = library.packets
    laid_out = make(*board.where, most=1)

    def packets(*where, most):
        nonlocal laid_out
        out, laid_out = laid_out[:most], laid_out[most:]
        return out
    library.packets = packets

    def prepare():
        nonlocal laid_out
        laid_out = np.concatenate([laid_out, make(*board.where, most=2700)])
    board.start()
    return {"read 1 s of a Neuropixels probe, ms": _reads(board, prepare)}


def measure_spikegadgets_driver():
    from types import SimpleNamespace
    t, patch = _imitation("test_spikegadgets")
    unit = t.Unit(electrodes=256)
    patch.setattr(t.sg, "socket", unit.socket)
    patch.setattr(t.sg, "select", unit.select)
    if hasattr(t.sg, "udp_ports"):  # not in versions before #637
        patch.setattr(t.sg.udp_ports, "own_address", lambda *_: "192.168.0.2")
        patch.setattr(t.sg.udp_ports, "program_at", lambda *_: "")
    board = t.sg.SpikeGadgets(t.settings(*(f"H1-{k + 1}" for k in range(256))))
    board.open()
    board.start()
    laid_out = iter(())

    def prepare():
        nonlocal laid_out
        laid_out = iter([*laid_out, *(unit.packet() for _ in range(33000))])

    def receive(row):
        data = next(laid_out)
        row[:len(data)] = data
        return len(data)
    board.data = SimpleNamespace(recv_into=receive)
    return {"read 1 s of 256 electrodes, SpikeGadgets, ms": _reads(board, prepare)}


def _fed(board, feed) -> None:
    """Before each read the library hands over what came meanwhile, in a real recording from a thread of its own. That costs time too."""
    read = board.read

    def both():
        feed()
        return read()
    board.read = both


def measure_intan_driver():
    from types import SimpleNamespace

    import numpy as np
    t, patch = _imitation("test_other_electrode_boards")
    rhx = t.Rhx("ControllerRecordUSB3", (("A", 128), ("B", 128)))
    board = t.intan_rhx.IntanRHX(t.settings("intan", [f"{p}1-{k + 1}" for p in "AB" for k in range(128)], command_port=rhx.ports[0], data_port=rhx.ports[1]))
    board.open()
    blocks = np.zeros(300, board._block)  # more than 1 s
    blocks["magic"] = t.intan_rhx.MAGIC
    blocks["rows"]["values"] = np.random.default_rng(0).integers(30000, 35000, blocks["rows"]["values"].shape)
    laid_out, at, first = memoryview(b""), 0, 0

    def prepare():
        nonlocal laid_out, at, first
        blocks["rows"]["at"] = np.arange(first, first + blocks["rows"]["at"].size).reshape(blocks["rows"]["at"].shape)
        first += blocks["rows"]["at"].size
        laid_out, at = memoryview(bytes(laid_out[at:]) + blocks.tobytes()), 0

    def receive(view):
        nonlocal at
        n = min(len(view), 65536)
        view[:n] = laid_out[at:at + n]
        at += n
        return n
    board.data = SimpleNamespace(recv_into=receive, settimeout=lambda s: None)
    board.begin(first=None)
    return {"read 1 s of 256 electrodes, Intan through RHX, ms": _reads(board, prepare)}


def measure_blackrock_driver():
    import numpy as np
    t, patch = _imitation("test_other_electrode_boards")
    patch.setattr(t.Session, "front", 256)
    board = t.imitated_nsp(patch, *(f"H1-{k + 1}" for k in range(256)))
    board.open()
    board.start()
    group, take = t.Session.last.batch
    sent = t.Session.last.get_group_channels(group)
    patch.setattr(t.Session, "get_group_channels", lambda self, group: sent)
    samples = np.random.default_rng(0).integers(-3000, 3000, (30, len(sent))).astype(np.int16)
    first = 0

    def feed():  # 1 ms
        nonlocal first
        take(samples, 10 ** 18 + np.arange(first, first + 30, dtype=np.uint64) * 100000 // 3)
        first += 30
    feed()  # the newest packet always waits for the next one
    _fed(board, feed)
    return {"read 1 s of 256 electrodes, Blackrock, ms": _reads(board, lambda: None)}


def measure_onix_driver():
    """With the loop over the frames in drivers/oni.py, which takes most of the time. Per sample there come one frame of the headstage, one of the
    digital inputs and four of the analog ones."""
    from types import SimpleNamespace

    import numpy as np
    t, patch = _imitation("test_other_electrode_boards")
    oni, card = t.oni, t.Card()
    patch.setattr(t.onix.time, "sleep", lambda s: None)
    patch.setattr(t.onix.Onix, "_library", lambda self: card)
    board = t.onix.Onix(t.settings("onix", [*(f"A1-{k + 1}" for k in range(64)), "ADC1"], headstage="headstage-64"))
    board.open()
    board.start()
    others = {device: np.zeros(len(held), np.uint8) for device, held in board._held.items()}

    def frame(device, data):
        return oni._Frame(0, device, len(data), data.ctypes.data)
    beside = [frame(d, others[d]) for d in others for _ in range(4 if d == t.onix.ANALOG[0] else 1)]
    laid_out, kept, first = iter(()), [], 0

    def prepare():
        nonlocal laid_out, first
        rows = np.random.default_rng(0).integers(0, 255, (31000, t.onix.SIZE), np.uint8)
        rows[:, :8] = (np.arange(first, first + len(rows)) * t.CLOCK // 30000).astype("<u8").view(np.uint8).reshape(-1, 8)
        first += len(rows)
        kept.append(rows)  # the frames only point to them
        laid_out = iter([*laid_out, *(f for row in rows for f in (*beside, frame(board._hub, row)))])

    def take(ctx, where):
        where._obj.contents = next(laid_out)
        return 0
    library = SimpleNamespace(oni_read_frame=take, oni_destroy_frame=lambda pointer: None)
    card.frames_with = lambda *a: oni.Oni.frames_with(SimpleNamespace(_lib=library, _ctx=None), *a)
    return {"read 1 s of 64 electrodes, ONIX, ms": _reads(board, prepare)}


def measure_alazar_driver():
    """512 x 512 pixels of two detectors, both directions of a resonant scanner at 8 kHz."""
    import numpy as np
    from pyris.engine.twophoton.scan import make_plan
    t, patch = _imitation("test_twophoton_alazar")
    t.imitated_ni(patch)
    cfg = t.config(scan__pixels=512, scan__lines=512, digitizer__samples_per_pixel=12, digitizer__start_delay=1000)
    card = t.Card(np.zeros((4, 512, 512)), 12)
    card.do_WaitAsyncBufferComplete = lambda *_: 512  # the buffers keep what is written into them below
    digitizer = t.opened(patch, cfg, card)
    digitizer.start(make_plan(cfg))
    for k, buffer in enumerate(digitizer.buffers):
        buffer[:] = np.random.default_rng(k).integers(0, 255, len(buffer), np.uint8)
    return {"read 20 images of an AlazarTech card, ms": _shortest(lambda: [digitizer.read(1.0) for _ in range(20)], 5) * 1000}


def _analog_images(digitizer, board, n: int = 20) -> float:
    """The shortest time to make so many images of the samples of an NI board, in ms."""
    import numpy as np
    samples = np.random.default_rng(0).integers(-3000, 3000, digitizer.samples.shape).astype(np.int16)

    def fill(_task, out):
        out[:] = samples[:, :out.shape[1]]
    board.read = fill
    return _shortest(lambda: [digitizer.read(1.0) for _ in range(n)], 5) * 1000


def measure_two_galvos():
    """512 x 512 pixels of two detectors."""
    import copy

    from pyris.engine.twophoton.scan import make_plan
    t, patch = _imitation("test_twophoton_mirrors")
    board, cfg = t.Board(patch), t.galvos(copy.deepcopy(t.TWOPHOTON), pixels=512, lines=512)
    scanner, digitizer = t.opened(cfg)
    plan = make_plan(cfg)
    scanner.start(plan)
    digitizer.start(plan)
    return {"two galvos, 20 images from analog inputs, ms": _analog_images(digitizer, board)}


def measure_mems_mirror():
    """256 x 256 pixels of two detectors."""
    import copy

    from pyris.engine.twophoton.scan import make_plan
    t, patch = _imitation("test_twophoton_mems")
    cfg = copy.deepcopy(t.TWOPHOTON)
    cfg["hardware"].update(scanner="ni-mems", digitizer="ni-analog-pmts", stage="focus-lens")
    cfg, board = t.miniscope(cfg, pixels=256, lines=256, rate=3.0), t.Board(patch)
    scanner, digitizer = t.opened(cfg)
    plan = make_plan(cfg)
    scanner.start(plan)
    digitizer.start(plan)
    type(digitizer.task).avail_samp_per_chan = property(lambda _: 10 ** 9)  # as if all had come already
    took = _analog_images(digitizer, board)
    scanner.stop()
    return {"MEMS mirror, 20 images from analog inputs, ms": took}


def measure_laser_pulses():
    """A laser with 1 MHz, two detectors at a card with 1 GS/s: one number for each pulse."""
    t, patch = _imitation("test_alazar_pulses")
    digitizer, _card, plan = t.opened(patch, t.config(scan__pixels=256, scan__lines=256))
    digitizer.start(plan)
    pulses = digitizer.shape[0]
    return {"AlazarTech card, 0.1 s of laser pulses, ms": _shortest(lambda: digitizer._numbers(digitizer.buffers[0]), 5) * 1e5 / pulses * 1000}


def measure_genicam():
    """12-bit images of a FLIR camera with 5 megapixels: they come at the upper end of 16 bits."""
    import numpy as np
    t, patch = _imitation("test_cameras_genicam")
    imitated = t.imitated(patch)
    camera, *_ = imitated.connect(t.flir, "flir-bfs-u3-51s5m", serial=7, exposure_in="ctr0")
    camera.configure([0, 0, 2448, 2048], 1, 0.01, "external", 20.0)
    camera.start()
    image, number = np.random.default_rng(0).integers(0, 4096, (2048, 2448), np.uint16) << 4, iter(range(1000))
    times = []
    for _ in range(5):
        imitated.images[:] = [(image.copy(), next(number), 1.0, None) for _ in range(10)]
        times.append(_shortest(lambda: [camera.read() for _ in range(10)], 1))
    return {"FLIR camera, 10 images, ms": min(times) * 1000}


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


def measure_miniscope_copy():
    """The copy without movement and background."""
    from pyris.engine.miniscope import corrected
    from pyris.engine.playback import Recording
    t, _ = _imitation("test_miniscope_viewer")
    folder = Path(tempfile.gettempdir()) / "miniscope"
    folder.mkdir()
    corrected.RESERVE_GB = 0
    movie, times = Recording(t.make(folder)).movies[0], []
    for _ in range(3):
        began = time.perf_counter()
        copy = corrected.Copy(movie, folder / "records").start()
        copy._thread.join()
        times.append(time.perf_counter() - began)
        assert copy.finished, copy.error
        for f in folder.rglob("*-corrected.*"):
            f.unlink()
    return {"miniscope, corrected copy of 80 images, ms": min(times) * 1000}


def measure_grid():
    t, _ = _imitation("test_twophoton_distortion")
    from pyris.engine.twophoton.distortion import find_crossings
    image, _ = t.slide()
    return {"find the grid of the slide, MEMS mirror, ms": _shortest(lambda: find_crossings(image), 3) * 1000}


def measure_lines():
    """What the data viewer does to put the lines of both scan directions in line, and live view to see whether they are."""
    import numpy as np
    from pyris.engine.twophoton import lines
    rng = np.random.default_rng(0)
    images = [np.repeat(rng.integers(0, 2000, (400, 150)), 5, 1).astype(np.int16) for _ in range(4)]

    class Movie:
        height, width, skip, blank = 400, 750, 0, np.zeros(1000, bool)

        def rows(self, indices, first, last):
            return (images[i % 4] for i in indices)
    return {"lines of a two-photon recording compared, ms": _shortest(lambda: lines.measure(Movie()), 3) * 1000,
            "lines of 20 images put in line, ms": _shortest(lambda: [lines.straight(images[i % 4], 1.3) for i in range(20)], 5) * 1000}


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


def measure_photons_in_one_file():
    """2 million photons of an image with lifetimes, into the NWB file and back."""
    import numpy as np
    from pyris import rigs
    from pyris.engine import combine, config
    from pyris.engine.twophoton.flim import ptu
    from pyris.engine.twophoton.flim.records import encode
    from pyris.engine.twophoton.scan import make_plan
    name = _made("two-photon", "twophoton")
    cfg, rng, n = config.load_config(rigs.RIG_FOLDER / name / "rig.yaml"), np.random.default_rng(0), 2_000_000
    plan = make_plan(cfg)
    lines = (np.arange(0, 2, 1 / plan.line_rate_hz) * 80e6).astype(np.int64)
    pulse = np.concatenate([rng.integers(0, 160_000_000, n), lines])
    marker, order = np.arange(len(pulse)) >= n, np.argsort(pulse, kind="stable")
    step = np.where(marker, 0, np.minimum(rng.exponential(100, len(pulse)) + 60, 499).astype(int))
    unit = {"model": "TimeHarp 260 P", "serial": "1", "record_type": 0x00010306, "resolution_ps": 25.0, "divider": 1, "sync_hz": 80_000_000, "line_marker": 1, "frame_marker": 0}
    details = {"pixels": plan.shape[1], "lines": plan.shape[0], "segments": [], "unit": unit, "inputs": [0], "channels": ["ch525"], "line_offset": 0, "shift_us": 0.0,
               "digitizer": cfg["digitizer"], "scan": plan.to_dict()}
    folder = Path(tempfile.mkdtemp())
    writer = ptu.PtuWriter(folder / "S1-T350001_photons.ptu", unit, details)
    writer.write(encode(pulse[order], step[order], np.where(marker, 1, 0)[order], marker[order]))
    writer.close()
    return {"one file with 2 million photons, ms": _shortest(
        lambda: combine.combine("S1-T350001", [folder], folder, images=True, again=True, say=lambda *_: None, ending=".nwb"), 3) * 1000}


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
        said = [line for line in p.stderr.splitlines() if "resource_tracker" not in line and line.strip()]  # it speaks last, and only of what the end left
        return {"error": "\n".join((said or p.stdout.strip().splitlines() or [f"exit code {p.returncode}"])[-3:])}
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
        return with_failed(table(self.best(), "fixed" in self.code), self.failed(), "fixed" in self.code)


# ------------------------------------------------------------------ what the values say; also for tools/speed_note.py
LAB = re.compile(r" rig\d|^start to ")  # a setup of the lab by its name, and the whole program, which opens one
OPENING, LIVE = ("open ", "all pages "), ("live ", "points of an image ", "tracking")
RECORDING = ("write ", "read ", "output of the board", "closed loop", "24 fibres", "Register", "miniscope, background", "distortion of", "average lines",
             "photometry, two", "arena, ", "two galvos", "MEMS mirror", "FLIR")
GROUPS = ("Setups of the lab", "Modules: opening", "Modules: live view", "Modules: memory", "Modules: while recording", "Modules: data viewer and finished files")


def group(name: str) -> str:
    """Which of GROUPS this measurement belongs to, so that the long list is easier to read."""
    if LAB.search(name):
        return GROUPS[0]
    if name.endswith(", MB") or name.startswith("memory "):
        return GROUPS[3]
    return next((g for g, starts in zip((*GROUPS[1:3], GROUPS[4]), (OPENING, LIVE, RECORDING)) if name.startswith(starts)), GROUPS[-1])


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


def with_failed(lines: str, failed: dict, fixed: bool) -> str:
    return "\n".join([lines, *(f"| {what} | | could not be measured | | {'| ' if fixed else ''}{text.splitlines()[-1].replace('|', '/')} |"
                               for what, text in failed.items())])


def names(of: list[str]) -> str:
    return "; ".join(n.rsplit(", ", 1)[0] for n in of)


def report(result: dict) -> tuple[str, int]:
    """(what to tell, exit code). result: as main() writes it."""
    best, failed, since = result["values"], result["failed"], result["fixed"]
    slower, crept = more(best, "old"), more(best, "fixed")
    end = (f"Much slower than before: {names(slower)}. A person has to review this before the merge."
           if slower else "Something could not be measured." if failed else "Nothing is much slower.")
    if since:
        end += f" The fixed version is {since}."
    if crept:
        end += f" Much slower than the fixed version: {names(crept)}."
    text = f"## Speed against {result['before']}\n\n{with_failed(table(best, bool(since)), failed, bool(since))}\n\n{end}\n"
    return text, 1 if slower else 2 if failed else 0


def joined(parts: list[dict]) -> dict:
    """The results of several parts as one, in the order of MEASURE as far as it can be told: that of the parts."""
    if len({(p["before"], p["fixed"]) for p in parts}) != 1:
        raise SystemExit("These parts did not measure the same versions.")
    return parts[0] | {k: {name: v for p in parts for name, v in p[k].items()} for k in ("values", "failed")}


SLOW = {"tracking_while_recording": 750, "live_while_recording": 640, "auxiliary": 110, "neuropixels": 110, "lines": 100}  # seconds of all rounds on GitHub's computer
OTHERS_S = 33  # of each other one


def part(text: str) -> list[str]:
    """2/3: the second of three parts of all measurements. The slowest first, each to the part that has least to do."""
    k, n = map(int, text.split("/"))
    if not 1 <= k <= n:
        raise argparse.ArgumentTypeError(f"there is no part {text}")
    parts, load = [[] for _ in range(n)], [0] * n
    for name in sorted(MEASURE, key=lambda m: -SLOW.get(m, OTHERS_S)):
        i = load.index(min(load))
        parts[i].append(name)
        load[i] += SLOW.get(name, OTHERS_S)
    return [m for m in MEASURE if m in parts[k - 1]]


def _git(*args) -> str:
    return subprocess.run(["git", *args], cwd=HERE, check=True, capture_output=True, text=True, encoding="utf-8").stdout.strip()


def merged() -> str:
    """The branch of merged versions: main, or master as long as it is not renamed. A clone may still have the old one after the renaming."""
    there = _git("for-each-ref", "--format=%(refname)", "refs/remotes/origin/main", "refs/remotes/origin/master").split()
    if not there:
        raise SystemExit("origin has neither main nor master here: git fetch origin, or name a version with --against")
    return there[0]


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
    p.add_argument("--against", help="the version to compare with: commit, branch or tag (without it: the newest merged version that was fetched)")
    p.add_argument("--since", nargs="?", const=SINCE, help="measure a fixed older version too (without a commit: SINCE in this file)")
    p.add_argument("--rounds", type=int, default=3)
    p.add_argument("--only", nargs="*", choices=list(MEASURE), default=list(MEASURE))
    p.add_argument("--part", type=part, dest="only", help="for example 2/3: measure only the second of three parts, for several computers at the same time")
    p.add_argument("--join", nargs="+", type=Path, help="measure nothing, put these results of parts together")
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
    if a.join:
        return tell(joined([json.loads(f.read_text(encoding="utf-8")) for f in a.join]), a)
    commit = _git("rev-parse", "--short", (a.against or merged()) + "^{commit}")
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
    return tell({"before": commit, "fixed": since, "values": c.best(), "failed": c.failed()}, a)


def tell(result: dict, a) -> int:
    text, code = report(result)
    print("\n" + text)
    if a.summary:
        with open(a.summary, "a", encoding="utf-8") as f:
            f.write(text)
    if a.json:
        a.json.write_text(json.dumps(result, indent=1), encoding="utf-8")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
