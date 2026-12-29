"""The processes that are programs of their own: they start also from a packed pyRIS, and a safeguard that does not run is told."""

import importlib
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

import pyris
from pyris.engine import alone, calliopy_backup, journal, own_process
from pyris.engine.auxrec import last_resort

PACKED = "import sys; from pyris.main import main; sys.exit(main(sys.argv[1:]))"  # sys.executable -m ... of a packed program comes to main()


def until(what, seconds=30):
    end = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < end, "it took too long"
        time.sleep(0.05)


@pytest.fixture
def board(tmp_path, monkeypatch):
    """A module a_board for the process. Gives the file in which it writes what it was told to set low."""
    (tmp_path / "a_board.py").write_text(f"import pathlib\ndef set_low(lines): pathlib.Path({str(tmp_path / 'seen.txt')!r}).write_text(repr(lines))\n"
                                         "def look(lines):\n    if lines[0] == ['no package']: raise ImportError('there is no nidaqmx')\n", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join([str(tmp_path), *sys.path]))
    return tmp_path / "seen.txt"


@pytest.fixture
def watcher():
    told = []
    w = last_resort.LastResort("a_board", "the laser", lambda text, level: told.append((text, level)))
    w.told = told
    yield w
    w.close()


def test_all_are_started_in_the_way_that_a_packed_program_can():
    others = {}
    for file in Path(pyris.__file__).parent.rglob("*.py"):
        if n := len(re.findall(r"sys\.executable", file.read_text(encoding="utf-8"))):
            others[file.name] = n
    assert others == {"own_process.py": 2, "calliopy_backup.py": 1}  # the last one only if there is a Python
    for module in (*own_process.MODULES, "pyris.gui.alone_panel"):
        assert callable(importlib.import_module(module).main)
    with pytest.raises(ValueError):
        own_process.command("pyris.main")


def test_main_starts_only_these():
    said = subprocess.run([sys.executable, "-c", PACKED, "-m", "os"], capture_output=True, text=True)
    assert said.returncode and "no program os" in said.stderr


def test_a_packed_program_sets_its_lines_low_too(board, tmp_path):
    program = ("import sys, time\nfrom pyris.engine import own_process\nfrom pyris.engine.auxrec.last_resort import LastResort\n"
               "command = own_process.command\n"
               f"own_process.command = lambda *a: [sys.executable, '-c', {PACKED!r}, *command(*a)[1:]]\n"
               "w = LastResort('a_board')\nw.watch((['line3'], []))\nassert w._ready.wait(30)\nprint('ready', flush=True)\ntime.sleep(60)\n")
    p = subprocess.Popen([sys.executable, "-c", program], stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline() == "ready\n" and not board.exists()
    p.send_signal(getattr(signal, "SIGKILL", signal.SIGTERM))
    p.wait(20)
    until(board.exists)
    until(board.read_text)
    assert board.read_text() == "[['line3'], []]"


def test_a_process_that_does_not_start_is_told_and_then_refused(board, watcher, monkeypatch):
    monkeypatch.setattr(own_process, "command", lambda *a: [sys.executable, "-c", "import sys; sys.exit(2)"])
    try:
        watcher.watch((["line3"], []))
    except OSError:
        pass  # it was quicker than the first word to it
    until(lambda: watcher.told)
    assert "nothing will switch off the laser" in watcher.told[0][0] and watcher.told[0][1] == "ERROR"
    with pytest.raises(OSError):
        watcher.watch((["line3"], []))
    monkeypatch.undo()


def test_a_process_that_was_ended_is_started_again(board, watcher):
    watcher.watch((["line3"], []))
    assert watcher._ready.wait(30)
    first = watcher._process
    first.kill()
    until(lambda: watcher._process not in (None, first))
    assert watcher._ready.wait(30) and not watcher.told and not watcher.failed
    process = watcher._process
    process.stdin.close()  # as when the program is gone
    until(board.exists)
    until(board.read_text)
    assert board.read_text() == "[['line3'], []]"
    until(lambda: watcher._process is not process)  # else close() writes to the input that was closed here, which the program never does


def test_a_process_that_misses_a_package_is_told(board, watcher):
    watcher.watch((["no package"], []))
    until(lambda: watcher.told)
    assert "there is no nidaqmx" in watcher.told[0][0]


def test_closed_in_time_nothing_is_told(board, watcher):
    watcher.watch((["line3"], []))
    watcher.close()
    time.sleep(1.5)
    assert not watcher.told and not board.exists()


def test_a_recording_without_its_window_is_in_the_log_of_the_next_start(tmp_path, monkeypatch):
    monkeypatch.setattr(alone, "FOLDER", tmp_path / "alone")
    monkeypatch.setattr(journal, "FOLDER", tmp_path)
    monkeypatch.setenv(alone.WINDOW, "pyris.gui.alone_panel")
    monkeypatch.setattr(own_process, "command", lambda *a: [sys.executable, "-c", "import sys; sys.exit(3)"])

    class Parent:
        pid = 1

        def is_alive(self):
            return False
    monkeypatch.setattr(alone.mp, "parent_process", Parent)
    monkeypatch.setattr(alone, "LOOK_S", 0.05)
    a = alone.Alone("Board", light=True)
    a.goes_on()
    file = tmp_path / journal.AFTER
    until(lambda: a.look() and file.exists())
    a.end()
    assert "without a button to stop it" in file.read_text(encoding="utf-8")


def test_without_a_python_calliopy_is_not_looked_for_in_pyris(monkeypatch, tmp_path):
    monkeypatch.setattr(own_process, "packed", lambda: True)
    monkeypatch.setattr(calliopy_backup, "lab_settings", dict)
    monkeypatch.setattr(calliopy_backup, "private_folder", lambda: tmp_path / "pyris")
    assert calliopy_backup.python() == "" and calliopy_backup.missing("calliopy") == calliopy_backup.NO_PYTHON
