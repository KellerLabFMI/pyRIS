"""Train models: the training of the networks is started and ended from pyRIS, in a window without a setup. A small program takes the place of the real
trainer (tests/test_quests_trainer.py), which needs PyTorch and DeepLabCut."""

import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pyris.engine.quests import files, networks, training
from pyris.engine.quests.files import Question
from pyris.engine.quests.play import Play

ROOT = Path(__file__).parents[1]
SOURCE = ROOT / "src"
TRAINER = f"""import json, os, socket, sys, threading, time
from pathlib import Path
sys.path.insert(0, {str(SOURCE)!r})
from pyris.engine.quests import networks
here = Path(__file__).parent
if "--check" in sys.argv:
    print("a warning of some package")
    print((here / "check.json").read_text())
    sys.exit()
folder, game = Path(sys.argv[1]), sys.argv[sys.argv.index("--begin" if "--begin" in sys.argv else "--games") + 1]
if "--begin" in sys.argv:
    networks.put(folder, game, Path(sys.argv[-1]), {{"images": 0}})
    sys.exit()
assert "--once" in sys.argv and "--now" in sys.argv and "--with-window" in sys.argv
gone = threading.Event()
def read():
    while os.read(0, 1):
        pass
    gone.set()
threading.Thread(target=read, daemon=True).start()
me = socket.gethostname().lower()
n = len([f for f in (folder / game).rglob("*.npz") if f.name.count(".") == 2])
print(f"a training with {{n}} images begins", flush=True)
networks.say(folder, game, state="training", done=0.25, answers=n, before=0, computer=me)
while not (here / "go on").exists():
    if gone.is_set() or (here / "records").exists():
        networks.say(folder, game, state="waiting", answers=0, computer=me)
        print("ended", flush=True)
        sys.exit()
    time.sleep(0.02)
new = here / "new.onnx"
new.write_text("a network")
found = {{"right": 80, "missed": 20, "wrong": 10, "f1": 0.8}}
networks.put(folder, game, new, {{"answers": n, "new": found, "old": found}})
networks.say(folder, game, state="done", better=True, words="It is used from now on", answers=n, computer=me)
"""


def until(done, seconds=30):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "took too long"
        time.sleep(0.01)


def answer(folder, n, game="pose", who="Anna"):
    for k in range(n):
        q = Question(game, "rig-a", f"S{k}", np.zeros((3, 9, 9), np.int16), name=files.name_for(f"S{k}", 0), um=(1.0, 1.0))
        a = Play(q).answer(who)
        a.by = who
        files.write_answer(folder, q, a)


@pytest.fixture
def computer(tmp_path, monkeypatch):
    """start(): what is behind the page, with the made-up trainer in tmp_path/tool."""
    monkeypatch.setattr(training, "LOOK_S", 0.2)
    monkeypatch.setattr(training, "STATE_S", 0.05)
    tool, made = tmp_path / "tool", []
    tool.mkdir()
    (tool / "trainer.py").write_text(TRAINER, encoding="utf-8")
    (tool / "check.json").write_text(json.dumps({"missing": {"spines": [], "cells": ["cellpose"], "pose": []}, "card": "Card 1", "no_card": ""}))

    def start(python=lambda: Path(sys.executable), ready=True):
        work = training.Training(tmp_path / "nas", rests=lambda: (tool / "records").exists(), trainer=tool / "trainer.py", kept=tmp_path / "kept.json", python=python)
        made.append(work)
        if ready:
            until(lambda: work.missing is not None and work.looked)
        return work
    start.tool, start.folder = tool, tmp_path / "nas"
    yield start
    for work in made:
        work.close()
        assert not work._thread.is_alive()


# ---------------------------------------------------------------------- the engine
def test_a_training_is_started_and_its_network_is_there(computer):
    answer(computer.folder, 3)
    work = computer()
    assert work.programs == ("warning", "Not installed: cellpose")
    until(lambda: work.known["pose"].answered == 3)
    assert work.known["pose"].people == {"Anna": 3} and work.known["pose"].missing(work.enough) == 97 and work.why_not("pose") == ""
    assert "cellpose" in work.why_not("cells") and "No image" in work.why_not("spines")
    work.train("pose")
    until(lambda: work.part("pose") == 0.25)
    assert work.busy == "train" and "one training at a time" in work.why_not("spines")
    (computer.tool / "go on").touch()
    until(lambda: not work.busy and work.known["pose"].networks)
    assert work.known["pose"].told["state"] == "done" and work.part("pose") is None
    assert "a training with 3 images begins" in work.lines


def test_stop_lets_the_trainer_end_by_itself(computer):
    answer(computer.folder, 1)
    work = computer()
    until(lambda: not work.why_not("pose"))
    work.set_by_itself(True)
    work.train("pose")
    until(lambda: work.part("pose") == 0.25)
    work.stop()
    until(lambda: not work.busy)
    assert networks.state(computer.folder, "pose")["state"] == "waiting" and "ended" in work.lines and not work.by_itself
    until(lambda: not work.why_not("pose"))  # it can begin again


def test_closing_ends_a_training(computer):
    answer(computer.folder, 1)
    work = computer()
    until(lambda: not work.why_not("pose"))
    work.train("pose")
    until(lambda: work.part("pose") == 0.25)
    work.close()
    assert networks.state(computer.folder, "pose")["state"] == "waiting"


def test_a_recording_ends_the_training_and_it_begins_anew_afterwards(computer):
    answer(computer.folder, 1)
    work = computer()
    until(lambda: not work.why_not("pose"))
    work.train("pose")
    until(lambda: work.part("pose") == 0.25)
    (computer.tool / "records").touch()
    until(lambda: not work.busy)
    assert "records" in work.why_not("pose")
    time.sleep(0.5)
    assert not work.busy  # nothing begins meanwhile
    (computer.tool / "go on").touch()
    (computer.tool / "records").unlink()
    until(lambda: work.known["pose"].networks)
    assert sum("begins" in words for words in work.lines) == 2


def test_it_trains_by_itself_once_there_are_enough_answers(computer):
    (computer.tool / "go on").touch()
    networks.set_enough(computer.folder, 20)
    answer(computer.folder, 19)
    work = computer()
    work.set_by_itself(True)
    until(lambda: work.known["pose"].answered == 19)
    time.sleep(0.5)
    assert not work.known["pose"].networks
    answer(computer.folder, 20)
    until(lambda: work.known["pose"].networks and not work.busy)
    time.sleep(0.6)
    assert len(networks.all_of(computer.folder, "pose")) == 1  # not again with the same answers
    assert computer().by_itself  # kept on this computer


def test_the_number_of_images_before_a_training_counts_for_the_whole_lab(computer, monkeypatch):
    work, other = computer(), computer()
    assert work.enough == other.enough == 100
    (computer.tool / "records").touch()
    until(lambda: work.resting)
    work.set_enough(40)
    time.sleep(0.5)
    assert work.enough == 40 and networks.enough(computer.folder) == 100  # nothing is written while this computer records
    (computer.tool / "records").unlink()
    until(lambda: other.enough == 40)
    assert networks.enough(computer.folder) == 40
    answer(computer.folder, 1)
    until(lambda: not work.why_not("pose"))
    work.train("pose")
    until(lambda: work.part("pose") == 0.25)
    work.set_enough(60)  # also while something is trained
    until(lambda: other.enough == 60)
    assert work.busy == "train" and work.enough == 60

    def full(*a):
        raise OSError("the disk is full")
    monkeypatch.setattr(networks, "set_enough", full)
    work.set_enough(80)
    until(lambda: work.enough == 60 and any("the disk is full" in words for words in work.lines))  # what it shows is what counts


REAL = f"""import importlib.util, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("trainer", {str(ROOT / "tools" / "quests" / "trainer.py")!r})
real = sys.modules["trainer"] = importlib.util.module_from_spec(spec)
spec.loader.exec_module(real)
real.NEEDED = dict.fromkeys(real.NEEDED, ())
real.card = lambda: ("Card 1", "")
class Trainer(real.Trainer):
    def __init__(self, folder, work, *a, **k):
        super().__init__(folder, Path(__file__).parent / "work", *a, **k)
        self.command = [sys.executable, str(Path(__file__).with_name("slow.py"))]
real.Trainer = Trainer
real.main()
"""
SLOW = """import time
from pathlib import Path
for k in range(1, 5000):
    print(f"Epoch {k}/5000", flush=True)
    Path(__file__).with_name("alive").write_text(str(k))
    time.sleep(0.02)
"""


def test_with_the_real_trainer_nothing_is_left_running(computer):
    """Only the calculation is made up: the trainer hears that its input is closed while it has a program of its own running."""
    (computer.tool / "trainer.py").write_text(REAL, encoding="utf-8")
    (computer.tool / "slow.py").write_text(SLOW, encoding="utf-8")
    answer(computer.folder, 2)
    work = computer()
    assert work.programs == ("ok", "Ready. Graphics card: Card 1")
    until(lambda: not work.why_not("pose"))
    work.train("pose")
    alive = computer.tool / "alive"
    until(alive.exists)
    assert networks.state(computer.folder, "pose")["state"] == "training"
    began = time.monotonic()
    work.stop()
    until(lambda: not work.busy)
    assert networks.state(computer.folder, "pose")["state"] == "waiting" and time.monotonic() - began < training.END_S
    k = alive.read_text()
    time.sleep(0.3)
    assert alive.read_text() == k and not any((computer.tool / "work").iterdir())


def test_the_first_network(computer, tmp_path):
    answer(computer.folder, 1, "spines")
    first = tmp_path / "first.onnx"
    first.write_text("the first one")
    work = computer()
    until(lambda: "choose the first one" in work.why_not("spines"))
    work.begin("spines", first)
    until(lambda: not work.busy and not work.why_not("spines"))


def test_a_training_of_a_computer_that_went_silent_does_not_count_for_ever(computer, monkeypatch):
    answer(computer.folder, 1)
    networks.say(computer.folder, "pose", state="training", done=0.5, answers=1, before=0, computer="another")
    work = computer()
    until(lambda: work.part("pose") == 0.5)
    assert "on another" in work.why_not("pose")
    monkeypatch.setattr(training, "OTHERS_SILENT_S", 0.1)
    until(lambda: not work.why_not("pose"))


def test_what_is_not_installed_is_said(computer):
    work = computer(lambda: None, ready=False)
    until(lambda: work.programs == ("warning", training.NOT_FOUND))
    assert work.why_not("pose")
    work.choose(sys.executable)
    until(lambda: work.missing is not None)
    (computer.tool / "check.json").write_text("something else")
    work.check()
    until(lambda: work.programs[0] == "error")
    assert "something else" in work.programs[1]


def test_only_conda_forge_and_as_the_page_in_docs_says():
    command = training.install_command()
    assert "--override-channels" in command and command[command.index("-c") + 1] == "conda-forge" and "defaults" not in command
    told = (ROOT / "docs" / "quests.md").read_text(encoding="utf-8")
    assert all(p in told for p in training.PACKAGES)


# ---------------------------------------------------------------------- the window
@pytest.fixture
def app():
    from PySide6 import QtWidgets

    from labstyle import apply_style
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    return app


def test_the_window_has_quests_and_the_training(app, computer, tmp_path):
    from PySide6 import QtCore, QtGui

    from pyris.engine.quests.desk import Desk
    from pyris.gui.quests.window import TrainWindow

    def shown(done):
        until(lambda: app.processEvents() or done())
    answer(computer.folder, 2)
    work = computer()
    win = TrainWindow("Anna", Desk(computer.folder, start=tmp_path / "none", networks_here=tmp_path / "copies", kept=tmp_path / "answers"), work)
    win.resize(1536, 793)
    win.show()
    assert win.quests.isVisible() and win.quests.options.who.text() == "Anna" and [win.tabs.tabText(k) for k in (0, 1)] == ["Quests", "Training"]
    win.tabs.setCurrentIndex(1)
    page, pose = win.training, win.training.games["pose"]
    assert page.isVisible() and not win.quests.isVisible()
    shown(pose.train_btn.isEnabled)
    assert "2 images answered: Anna 2" in pose.answered.text() and not page.games["cells"].train_btn.isEnabled()
    assert page.enough.value() == 100 and "after 98 more images" in pose.state.text()
    at = QtCore.QPointF(5, 5)
    app.sendEvent(page.enough, QtGui.QWheelEvent(at, page.enough.mapToGlobal(at), QtCore.QPoint(), QtCore.QPoint(0, 120), QtCore.Qt.MouseButton.NoButton,
                                                 QtCore.Qt.KeyboardModifier.NoModifier, QtCore.Qt.ScrollPhase.NoScrollPhase, False))
    assert page.enough.value() == 100  # it counts for the whole lab, so not in passing
    page.enough.setValue(50)
    shown(lambda: "after 48 more images" in pose.state.text() and networks.enough(computer.folder) == 50)
    networks.set_enough(computer.folder, 30)  # on another computer
    shown(lambda: page.enough.value() == 30 and "after 28 more images" in pose.state.text())
    assert page.minimumSizeHint().width() <= 1536 and page.minimumSizeHint().height() <= 740
    pose.train_btn.click()
    shown(lambda: pose.bar.value() == 25)
    assert "25 %" in pose.state.text() and page.stop_btn.isEnabled()
    asked = []
    win._sure = lambda: asked.append(1)  # not to be closed
    assert not win.close() and asked and win.isVisible()
    (computer.tool / "go on").touch()
    shown(lambda: pose.results.rowCount() == 1)
    assert pose.results.item(0, 2).text() == "80 of 100" and "images begins" in page.log.toPlainText()
    shown(lambda: not work.busy)
    assert win.close() and not work._thread.is_alive()
    win.deleteLater()


def test_the_start_window_offers_it_without_a_setup(app, tmp_path, monkeypatch):
    from pyris.engine import users
    from pyris.gui.profile_dialog import ProfileDialog
    config = tmp_path / "rig.yaml"
    config.write_text((ROOT / "keller-lab-setups" / "rigs" / "rig1-wf-2c" / "rig.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    users.save("Anna", "", users.folder(config))
    d = ProfileDialog(config)
    d._fill_users("Anna")
    d.train_btn.click()
    assert d.training and d.chosen == "Anna" and d.result() == d.DialogCode.Accepted
    d.deleteLater()
    later = ProfileDialog(config, "")  # while a setup is open there is the page Quests of its window
    assert later.train_btn.parent() is None
    later.deleteLater()
