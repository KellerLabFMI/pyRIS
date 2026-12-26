"""Does the page Quests cost a recording anything? Records with simulated devices, in turns with and without Quests in use, and compares.

    uv run --extra twophoton --extra spines python tools/quests/beside_recordings.py [--setups rig1-wf-2c rig4-2p rig8-fiber] [--rounds 4] [--seconds 10]

    without   nobody has opened the page
    with      somebody plays in the same window: new images are being made when the recording begins, and the keys are pressed until it ends
    second    a second pyRIS is open on this computer, and nobody has opened the page
    beside    somebody plays in this second pyRIS

What is compared, for each recording:

    lost      frames that are missing. The files are read again for that: as many frames as planned, and those of a pco camera with their numbers in order
    waiting   most frames that waited to be saved
    late      how much later than planned each block of control signals came (two-photon: each image from the card), against the earliest one
    begins    from Record to the first control signal (two-photon: to the start of the scan)
    unseen    the longest time in which the window did not look after its devices
    ended     from Record until the process that makes images for Quests was gone
    still     the longest time in which the computer itself stood still: a program that only sleeps for 2 ms at a time was not woken up for so long. What is
              as late as that is not due to pyRIS
    held      if the window did not look after its devices for more than 0.1 s: what every thread of its program did at that moment

No device is opened, and no setting of this pyRIS is changed. Let the computer do nothing else meanwhile. A real board plays its signals by its own clock, from a
buffer: it is not late at all as long as "late" is shorter than this buffer. The recordings are deleted at the end; --keep FILE writes all numbers into a .json.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

SETUPS, WAYS = ("rig1-wf-2c", "rig4-2p", "rig8-fiber"), ("without", "with", "second", "beside")
WATCH = "PYRIS_WATCHED"  # environment variable: the folder into which the simulated devices write how late they were
NETWORK = ROOT / "tests" / "data" / "cells_small.onnx"
BUSY_S = 1.0  # the images are being made for so long already when the recording begins
KEY_S = 0.25  # between two keys
HELD_S = 0.1
RESULT = "RESULT "


# ------------------------------------------------------------------ how late are the devices? This runs in their processes
def watch() -> None:
    """The simulated devices write down when they gave each block of signals, or each image, and when it was planned."""
    from pyris.drivers.board.simulated import SimulatedBoard
    from pyris.drivers.digitizer.simulated import SimulatedDigitizer

    def keep(device, name):
        times, device.times = getattr(device, "times", None), None
        if times:
            np.save(Path(os.environ[WATCH]) / f"{name}_{os.getpid()}_{time.time_ns()}.npy", np.array(times))

    def done(board, ticks):
        before, board.__dict__["ticks"] = board.__dict__.get("ticks", 0), ticks
        if ticks > before and getattr(board, "times", None) is not None:
            board.times.append((time.perf_counter(), before / board.rate))  # planned was the beginning of the block
    play, start, read, stop = SimulatedBoard._hw_play, SimulatedDigitizer.start, SimulatedDigitizer.read, SimulatedDigitizer.stop

    def played(board, gen):
        board.times = []
        try:
            play(board, gen)
        finally:
            keep(board, "board")

    def started(card, plan):
        start(card, plan)
        card.times = []

    def taken(card, timeout_s):
        got = read(card, timeout_s)
        if got is not None and card.times is not None:
            card.times.append((time.perf_counter(), (got[0] + 1) / card.plan.frame_rate_hz))
        return got

    def stopped(card):
        stop(card)
        keep(card, "card")
    SimulatedBoard.ticks_done = property(lambda board: board.__dict__.get("ticks", 0), done)
    SimulatedBoard._hw_play, SimulatedDigitizer.start, SimulatedDigitizer.read, SimulatedDigitizer.stop = played, started, taken, stopped


if os.environ.get(WATCH):
    watch()


# ------------------------------------------------------------------ a folder for Quests with a recording that takes long
def prepare(folder: Path, movies: Path, frames: int = 4000) -> None:
    """Made-up time series, in the list of all setups: a short one, whose images are asked about, and a long one, of which new ones are being made."""
    from dataclasses import asdict

    from scipy import ndimage

    from pyris.engine.quests import files, making, networks, sources
    from pyris.engine.twophoton.binfile import BinWriter, write_ini
    rng = np.random.default_rng(0)
    yy, xx = np.mgrid[:240, :400]
    cells = np.zeros(yy.shape, int)
    for number, (y, x) in enumerate(((y, x) for y in range(30, 230, 40) for x in range(30, 390, 45)), 1):
        cells[np.hypot((yy - y) * 0.8, (xx - x) * 0.5) < 6] = number
    noise = [(ndimage.gaussian_filter(rng.normal(size=yy.shape), 0.5) * 120 + 60).astype(np.int16) for _ in range(16)]
    movies.mkdir(parents=True)
    for name, n in (("S1-T1", 400), ("S2-T1", frames)):
        w = BinWriter(movies / f"{name}_ch525.bin", yy.shape)
        light = np.zeros(cells.max())
        for k in range(n):
            light = light * 0.95 + (rng.random(len(light)) < 0.01) * 400
            w.write(noise[k % 16] + np.concatenate([[0], 120 + light]).astype(np.int16)[cells])
        w.close()
        write_ini(movies / f"{name}_ch525.ini", {"piezo.nbrlayers": 1, "pyris.framerate_per_layer_hz": 40.0, "pyris.scan.acquisition": "time",
                                                 "pyris.scan.um_per_px": [0.5, 0.8], "pyris.flyback_lines": 0})
    if NETWORK.is_file():
        networks.put(folder, "cells", NETWORK, {"better": True})
    short, long = sorted(sources.in_folder(movies, "cells"), key=lambda s: s.base)
    for q in making.cells(short, (str(NETWORK),) if NETWORK.is_file() else (), set(), lambda *_: None):
        files.write(folder, q)
    listed = folder / sources.FOLDER / "rig-a"
    listed.mkdir(parents=True)
    (listed / "long_cells.json").write_text(json.dumps({**asdict(long), "setup": "rig-a"}), encoding="utf-8")


# ------------------------------------------------------------------ one recording, in a program of its own
class Player:
    """Plays on the page of a window: opens it, and presses a key again and again."""

    def __init__(self, window, shared: Path, copies: Path):
        from PySide6 import QtCore

        from pyris.engine.quests import networks, sources
        from pyris.gui.quests.place import QuestsPlace
        sources.shared_folder, networks.COPIES = lambda: (shared, False), copies
        Key = QtCore.Qt.Key
        self.keys = 4 * [Key.Key_Right, Key.Key_Left, Key.Key_Backspace] + 2 * [Key.Key_H]  # there are more marks than keys pressed
        self.window, self.pressed, self.since, self.ended = window, 0, None, []
        self.place = window.findChild(QuestsPlace)
        window.show_page("Quests")
        self.timer = QtCore.QTimer(window, interval=int(1000 * KEY_S))
        self.timer.timeout.connect(self._press)

    def _open(self, page) -> None:
        from pyris.gui.quests.page import GAMES
        page.tabs.setCurrentIndex(list(GAMES).index("cells"))
        end = page.desk._end_making

        def ends():  # in the thread of the desk: the window is busy with Record at this moment
            made = page.desk._process is not None
            end()
            if made:
                self.ended.append(time.perf_counter())
        page.desk._end_making = ends

    def ready(self) -> bool:
        """An image is asked about, and the next ones are being made for a while."""
        page = self.place.page
        if page is None:
            return False
        if page.game != "cells":
            self._open(page)
        if page.play is None or page.desk._process is None:
            self.since = None
            return False
        self.since = self.since or time.perf_counter()
        if not self.timer.isActive():
            self.timer.start()
        return time.perf_counter() - self.since > BUSY_S

    def _press(self) -> None:
        from PySide6.QtTest import QTest
        QTest.keyClick(self.place.page, self.keys[self.pressed % len(self.keys)])
        self.pressed += 1


def open_window(setup: str, folder: Path, seconds: float, large: bool):
    from PySide6 import QtWidgets

    from labstyle import apply_plot_style, apply_style
    from pyris import rigs
    from pyris.engine.config import load_config
    from pyris.gui.base_window import free_memory_between_events
    app = QtWidgets.QApplication(sys.argv[:1])
    apply_style(app)
    apply_plot_style()
    app.memory = free_memory_between_events()  # as the program does it
    known = rigs.rigs()[setup]
    cfg = load_config(known.path)
    cfg.update(_simulate=True, save_folder=str(folder), records_folder=str(folder / "records"), min_free_disk_gb=0, test_stack_id_folder=str(folder / "ids"),
               lost_frames_folder=str(folder / "lost"))
    cfg["acquisition"]["duration_s"] = seconds
    if "prerendered" in cfg["simulation"]:
        cfg["simulation"]["prerendered"] = True  # drawing images takes longer than a camera does
        if known.engine == "widefield" and not large:
            cfg["acquisition"]["binning"] = 2
    engine = rigs.load_class(known.engine)(cfg)
    window = rigs.load_class(known.engine, window=True)(engine)
    window.resize(1600, 950)
    window.show()
    return app, engine, window


def run(app, step) -> None:
    """step() every 5 ms, until it gives True."""
    from PySide6 import QtCore
    timer = QtCore.QTimer(interval=5)
    timer.timeout.connect(lambda: step() and app.quit())
    timer.start()
    app.exec()


def note_pauses(looks: list, at: dict, held: list) -> None:
    """A thread: whenever the window has not looked after its devices for HELD_S during a recording, what it is at, and in one line each what the other threads
    are at. Not with faulthandler, which reads the threads while they go on running: on Windows that ended the program now and then."""
    told, window = 0.0, threading.main_thread().ident
    while "end" not in at:
        time.sleep(HELD_S / 4)
        if "runs" not in at or looks[-1] == told or time.perf_counter() - looks[-1] < HELD_S:
            continue
        told, frames, names = looks[-1], sys._current_frames(), {t.ident: t.name for t in threading.enumerate()}
        held.append(f"{told - at['record']:.2f} s after Record\n{''.join(traceback.format_stack(frames.pop(window))[-12:])}")
        for who, frame in frames.items():
            if who != threading.get_ident():
                last = traceback.extract_stack(frame)[-1]
                held.append(f"  {names.get(who, who)}: {last.filename}:{last.lineno} {last.name}")


def record(setup: str, way: str, seconds: float, folder: Path, shared: Path, large: bool) -> None:
    app, engine, window = open_window(setup, folder, seconds, large)
    looks, waiting, look, handle, now = [], [0], engine.poll, engine._handle, time.perf_counter
    held: list[str] = []

    def poll():
        looks.append(now())
        return look()

    def heard(*what):
        if what[-2] == "progress" and isinstance(what[-1], dict):
            waiting.append(max(what[-1].get("peak", 0), what[-1].get("queue", 0)))
        return handle(*what)
    engine.poll, engine._handle = poll, heard
    player, beside, at = None, folder / "beside", {"open": now()}

    def step():
        nonlocal player
        if "end" in at:
            return True
        if now() - at["open"] > 120 + seconds:
            raise SystemExit(f"{setup}, {way}: it did not come to an end ({engine.state}).")
        if "record" not in at:
            if engine.state != "idle":
                return False
            at.setdefault("idle", now())
            if way == "with":
                player = player or Player(window, shared, folder / "copies")
                if not player.ready():
                    return False
            elif way in ("second", "beside"):
                if not beside.exists():
                    return False
            elif now() - at["idle"] < BUSY_S + 1:
                return False
            at["record"] = now()
            window._record(asked=True)
            if engine.state == "idle":
                raise SystemExit(f"{setup}: the recording did not start: {getattr(engine, 'messages', [])[-3:]}")
            at["runs"] = now()
            return False
        if engine.recordings and engine.state == "idle":
            at["end"] = now()
        return False
    threading.Thread(target=note_pauses, args=(looks, at, held), daemon=True).start()
    run(app, step)
    r = engine.recordings[-1]
    during = np.array([t for t in looks if at["record"] <= t <= at["end"]])
    signals = [np.load(f) for f in sorted(folder.glob("board_*.npy")) + sorted(folder.glob("card_*.npy"))]
    out = {"setup": setup, "way": way, "planned": r["frames_planned"], "saved": r["frames"], "problems": r["problems"], "missing": missing(r),
           "waiting": max(waiting), "unseen_ms": 1000 * float(np.diff(during).max()), "from": at["record"], "to": at["end"], "held": "\n".join(held)}
    if signals:
        when, planned = max(signals, key=len).T
        late = when - planned
        out |= {"begins_s": float(late.min() - at["record"]), "late_ms": (1000 * (late - late.min())).round(3).tolist()}
    if way in ("with", "beside"):
        ended = player.ended if player else [float(f.read_text()) for f in sorted(folder.glob("ended_*"))]
        out["ended_s"] = next((t - at["record"] for t in ended if t >= at["record"]), None)
    print(RESULT + json.dumps(out), flush=True)
    engine.shutdown()
    os._exit(0)


def missing(r: dict) -> int:
    """Frames that are not in the files, or not at their place by the numbers that the camera gave them."""
    from pyris.engine.fiber.fiberfile import read_h5
    from pyris.engine.playback import open_movie
    from pyris.engine.widfile import WidReader, decode_pco_timestamp
    planned, movies = r["frames_planned"], [f for f in Path(r["folder"]).glob(f"{r['base']}*") if f.suffix in (".wid", ".bin", ".tif")]
    out = 0 if movies else planned
    for f in movies:
        numbers = None
        if f.suffix == ".wid":
            movie = WidReader(f)
            n, numbers = len(movie), [decode_pco_timestamp(movie.frame(k))["counter"] for k in range(len(movie))]
        else:
            movie = open_movie(f)
            n = movie.n - int(np.sum(movie.blank))
            if f.suffix == ".tif":
                numbers = read_h5(f.with_name(f"{f.stem}_aux.h5"))["frames"]["camera_frame_number"]
        out += max(0, planned - n)
        if numbers is not None:
            out += int(np.sum(np.diff(np.asarray(numbers, np.int64)) != 1))
    return out


def second(setup: str, way: str, folder: Path, shared: Path) -> None:
    """The second pyRIS, until the first one has ended. In it somebody plays, or not."""
    app, engine, window = open_window(setup, folder / "second", 10, False)
    player, since, told = None, time.monotonic(), 0

    def step():
        nonlocal player, told
        if engine.state == "idle":
            if way == "beside":
                player = player or Player(window, shared, folder / "copies")
            if player is None or player.ready():
                (folder / "beside").touch()
            if player and len(player.ended) > told:
                (folder / f"ended_{told:03d}").write_text(repr(player.ended[told]))
                told += 1
        return (folder / "over").exists() or time.monotonic() - since > 300
    run(app, step)
    engine.shutdown()
    os._exit(0)


# ------------------------------------------------------------------ all of them in turns
class Witness(threading.Thread):
    """Sleeps, in this program that only waits for the others."""

    def __init__(self):
        super().__init__(daemon=True)
        self.gaps, self.over = [], False  # [(until when, how long)]
        self.start()

    def run(self) -> None:
        before = time.perf_counter()
        while not self.over:
            time.sleep(0.002)
            now = time.perf_counter()
            if now - before > 0.005:
                self.gaps.append((now, now - before))
            before = now

    def longest_ms(self, since: float, until: float) -> float:
        return 1000 * max((gap for at, gap in self.gaps if at > since and at - gap < until), default=0.005)


def once(setup: str, way: str, seconds: float, shared: Path, large: bool) -> dict:
    folder = Path(tempfile.mkdtemp(prefix="pyris_beside_"))
    here = {**os.environ, WATCH: str(folder), "TMPDIR": str(folder), "TEMP": str(folder), "TMP": str(folder)}
    own = shutil.copytree(shared, folder / "quests")  # so that each one finds the same images without an answer
    command = [sys.executable, str(Path(__file__).resolve()), "--seconds", str(seconds), *(["--large"] if large else [])]
    other, witness = None, Witness()
    try:
        if way in ("second", "beside"):
            other = subprocess.Popen([*command, "--second", setup, way, str(folder), str(own)], env=here, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        done = subprocess.run([*command, "--record", setup, way, str(folder), str(own)], env=here, capture_output=True, text=True, timeout=300)
        lines = [line for line in done.stdout.splitlines() if line.startswith(RESULT)]
        if not lines:
            raise SystemExit(f"{setup}, {way}:\n{done.stdout[-1500:]}\n{done.stderr[-3000:]}")
        r = json.loads(lines[-1].removeprefix(RESULT))
        return {**r, "still_ms": witness.longest_ms(r["from"], r["to"])}
    finally:
        witness.over = True
        (folder / "over").touch()
        if other is not None:
            try:
                other.wait(30)
            except subprocess.TimeoutExpired:
                other.kill()
        shutil.rmtree(folder, ignore_errors=True)


def table(results: list[dict]) -> str:
    rows = ["| Setup | Quests | Recordings | Frames planned | Missing | Most waiting | Signals late, median / 99.9 % / most (ms) | Begins after (s) | Not looked after, most (ms) | Computer still, most (ms) | Images ended after (s) |",
            "|---|---|---|---|---|---|---|---|---|---|---|"]
    for setup in dict.fromkeys(r["setup"] for r in results):
        for way in WAYS:
            some = [r for r in results if (r["setup"], r["way"]) == (setup, way)]
            if not some:
                continue
            late = np.concatenate([r.get("late_ms", []) for r in some])
            ended = [r["ended_s"] for r in some if r.get("ended_s") is not None]
            rows.append(f"| {setup} | {way} | {len(some)} | {sum(r['planned'] for r in some)} | {sum(r['missing'] for r in some)} | {max(r['waiting'] for r in some)} | "
                        + (f"{np.median(late):.2f} / {np.percentile(late, 99.9):.1f} / {late.max():.1f}" if len(late) else "") + " | "
                        + f"{np.median([r.get('begins_s', np.nan) for r in some]):.2f} | {np.median([r['unseen_ms'] for r in some]):.0f}, at most {max(r['unseen_ms'] for r in some):.0f} | "
                        + f"{np.median([r['still_ms'] for r in some]):.0f}, at most {max(r['still_ms'] for r in some):.0f} | "
                        + (f"{np.median(ended):.2f}, at most {max(ended):.2f}" if ended else "") + " |")
    more = [f"{r['setup']}, {r['way']}: {'; '.join(r['problems'])}" for r in results if r["problems"]]
    more += [f"{r['setup']}, {r['way']}, held:\n{r['held']}" for r in results if r["held"]]
    return "\n".join(rows + ([""] + more if more else []))


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--setups", nargs="+", default=SETUPS)
    p.add_argument("--ways", nargs="+", default=WAYS, choices=WAYS)
    p.add_argument("--rounds", type=int, default=4)
    p.add_argument("--seconds", type=float, default=10.0, help="of each recording")
    p.add_argument("--large", action="store_true", help="widefield: all pixels, without binning. Needs a disk for 840 MB/s")
    p.add_argument("--keep", type=Path, help="a .json file for all numbers")
    p.add_argument("--record", nargs=4, help=argparse.SUPPRESS)
    p.add_argument("--second", nargs=4, help=argparse.SUPPRESS)
    a = p.parse_args()
    if a.record:
        setup, way, folder, shared = a.record
        return record(setup, way, a.seconds, Path(folder), Path(shared), a.large)
    if a.second:
        setup, way, folder, shared = a.second
        return second(setup, way, Path(folder), Path(shared))
    top, results = Path(tempfile.mkdtemp(prefix="pyris_quests_")), []
    try:
        prepare(shared := top / "quests", top / "movies")
        for n in range(a.rounds):
            for setup in a.setups:
                for k in range(len(a.ways)):  # another one first in each round
                    results.append(once(setup, a.ways[(n + k) % len(a.ways)], a.seconds, shared, a.large))
                    r = results[-1]
                    print(f"{time.strftime('%H:%M:%S')} {r['setup']}, {r['way']}: {r['saved']} of {r['planned']} frames, {r['missing']} missing, "
                          f"at most {r['waiting']} waiting", flush=True)
                    if a.keep:
                        a.keep.write_text(json.dumps(results), encoding="utf-8")
    finally:
        shutil.rmtree(top, ignore_errors=True)
    print("\n" + table(results))


if __name__ == "__main__":
    main()
