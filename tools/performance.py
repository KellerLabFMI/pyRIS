"""Is this version slower than another one? Measures both on this computer, in turns, and says what differs much.

    uv run --extra twophoton python tools/performance.py                        (against origin/master)
    uv run --extra twophoton python tools/performance.py --against 1a2b3c4      (any commit, branch or tag)

Everything is simulated: no device is opened, no setting of this pyRIS is changed. It takes a few minutes; let the computer do nothing
else meanwhile. A time is the shortest of several rounds, because other programs can only make it longer. What looks much slower is measured
again before it is reported.

Much slower: by more than a quarter, and by more than what is lost in the noise of a computer (`least` below). Exit code 1 then, 2 if
something could not be measured, else 0. GitHub does this for pull requests (.github/workflows/tests.yml); CLAUDE.md says what follows.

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


# ------------------------------------------------------------------ what is measured, each in a process of its own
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
        folder = Path(tempfile.gettempdir())  # of this measurement, see run()
        cfg.update(_simulate=True, save_folder=str(folder), records_folder=str(folder / "records"), min_free_disk_gb=0,
                   test_stack_id_folder=str(folder / "ids"), lost_frames_folder=str(folder / "lost"))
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


def _live(rig: str, images, show) -> dict:
    """Opening the window, then new images as quickly as they can be drawn."""
    took, app, engines, window = _window(rig)
    window.timer.stop()
    panels = [p for p in window.panels if p.isVisible()]

    def update(i):
        began = time.perf_counter()
        window._tick()
        for p in panels:
            show(p, images[i % len(images)], i)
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


def measure_four_setups():
    took, _app, engines, _w = _window("rig1-wf-1c-4x")
    print(RESULT + json.dumps({"open rig1-wf-1c-4x, s": took}), flush=True)
    _end(engines)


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

    def until(done):
        end = time.perf_counter() + 60
        while not done():
            errors = player.take_errors()
            assert not errors and time.perf_counter() < end, errors or "Playback does not answer"
            time.sleep(0.0005)

    def show(n):
        for i in range(n):
            player.request(i)
            until(player.take_frames)
    try:
        player.open(str(path))
        until(player.take_frames)
        out["Playback, 20 frames, ms"] = _shortest(lambda: show(20), 3) * 1000
        began = time.perf_counter()
        roi = Region("a", "circle", 300, 300, radius=20)
        player.set_regions([roi])
        until(lambda: (t := player.trace(0, roi)) and t.complete)
        out["Playback, trace of a ROI, ms"] = (time.perf_counter() - began) * 1000
    finally:
        player.shutdown()
    return out


MEASURE = {n.removeprefix("measure_"): f for n, f in list(globals().items()) if n.startswith("measure_")}


# ------------------------------------------------------------------ both versions in turns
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
    def __init__(self, old: Path, new: Path, measure=run):
        self.code, self.measure = {"old": old, "new": new}, measure
        self.values: dict = {}  # name: {"old": [...], "new": [...]}
        self.errors: dict = {}  # (measurement, version): text
        self.of: dict = {}  # name: measurement

    def rounds(self, whats, n: int) -> None:
        for k in range(n):
            for what in whats:
                for version in ("old", "new") if k % 2 == 0 else ("new", "old"):
                    print(f"{what}, {version} version", flush=True)
                    got = self.measure(what, self.code[version])
                    if "error" in got:
                        self.errors[what, version] = got["error"]
                        continue
                    for name, value in got.items():
                        self.of[name] = what
                        self.values.setdefault(name, {"old": [], "new": []})[version].append(value)

    def rows(self) -> list[tuple]:
        """(name, unit, old or None, new or None, verdict)"""
        out = []
        for name, v in self.values.items():
            unit = name.rsplit(", ", 1)[1]
            old, new = (min(v[k], default=None) for k in ("old", "new"))
            verdict = "new" if old is None else "not measured any more" if new is None else \
                "MUCH MORE" if much_more(old, new, unit) else "much less" if much_more(new, old, unit) else ""
            out.append((name.rsplit(", ", 1)[0], unit, old, new, verdict))
        return out

    def slower(self) -> list[str]:
        return [f"{n}, {u}" for n, u, _, _, verdict in self.rows() if verdict == "MUCH MORE"]

    def failed(self) -> dict:
        """Only what this version cannot do; the other one may not have it yet."""
        return {what: text for (what, version), text in self.errors.items() if version == "new"}

    def table(self) -> str:
        def number(x, unit):
            return "–" if x is None else f"{x:.2f} {unit}" if unit == "s" else f"{x:.1f} {unit}" if x < 100 else f"{x:.0f} {unit}"
        lines = ["| | Before | Now | Change | |", "|---|---:|---:|---:|---|"]
        for name, unit, old, new, verdict in self.rows():
            change = f"{100 * (new / old - 1):+.0f} %" if old and new else ""
            lines.append(f"| {name} | {number(old, unit)} | {number(new, unit)} | {change} | {'**much more**' if verdict == 'MUCH MORE' else verdict} |")
        for what, text in self.failed().items():
            lines.append(f"| {what} | | could not be measured | | {text.splitlines()[-1].replace('|', '/')} |")
        return "\n".join(lines)


def _git(*args) -> str:
    return subprocess.run(["git", *args], cwd=HERE, check=True, capture_output=True, text=True, encoding="utf-8").stdout.strip()


def copies(commit: str, to: Path) -> tuple[Path, Path]:
    """That version, and this one with what is not committed yet. Copies without the settings and profiles of this computer, which only
    this one would have."""
    old, new = to / "before", to / "now"
    _git("archive", "--format=zip", "-o", str(to / "before.zip"), commit)
    shutil.unpack_archive(to / "before.zip", old)
    for name in _git("ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0"):
        if name and (HERE / name).is_file():
            (new / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(HERE / name, new / name)
    return old, new


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--against", default="origin/master", help="the version to compare with: commit, branch or tag")
    p.add_argument("--rounds", type=int, default=3)
    p.add_argument("--only", nargs="*", choices=list(MEASURE), default=list(MEASURE))
    p.add_argument("--summary", type=Path, help="add the table to this file (Markdown)")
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
    parent = Path(tempfile.mkdtemp(prefix="pyris_versions_"))
    try:
        c = Comparison(*copies(commit, parent))
        c.rounds(a.only, a.rounds)
        again = sorted({c.of[name] for name in c.slower()})
        if again:
            print("Much slower, so measured again:", ", ".join(again))
            c.rounds(again, 2 * a.rounds)
    finally:
        shutil.rmtree(parent, ignore_errors=True)
    slower, failed = c.slower(), c.failed()
    end = ("Much slower than before: " + "; ".join(n.rsplit(", ", 1)[0] for n in slower) + ". A person has to review this before the merge."
           if slower else "Something could not be measured." if failed else "Nothing is much slower.")
    text = f"## Speed against {a.against} ({commit})\n\n{c.table()}\n\n{end}\n"
    print("\n" + text)
    if a.summary:
        with open(a.summary, "a", encoding="utf-8") as f:
            f.write(text)
    return 1 if slower else 2 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
