"""The answers of the Quests in a zip for a training on another computer, and the networks back (engine/quests/parcel.py)."""

import io
import json
import os
import pickle
import random
import shutil
import subprocess
import sys
import time
import types
import zipfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pyris.engine.behaviour.model import PoseModel
from pyris.engine.quests import files, networks, own, parcel, training
from pyris.engine.quests.files import Question
from pyris.engine.quests.play import Play

ROOT = Path(__file__).parents[1]
POINTS = ROOT / "models" / "behaviour" / "mouse_from_the_side.onnx"
PRIVATE = ("Anna", "Berta", "northlab", "mouse-Fritz", "hiddenfolder", "firstnetwork")
GOOD, BAD = {"right": 90, "missed": 10, "wrong": 0, "f1": 0.95}, {"right": 40, "missed": 60, "wrong": 5, "f1": 0.55}
NEVER = dict(rests=lambda: False)


def until(done, seconds=20):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "took too long"
        time.sleep(0.01)


def answer(folder, game, setup, recording, who, chosen="", place=""):
    q = Question(game, setup, recording, np.random.default_rng(len(recording)).integers(0, 200, (3, 40, 50)).astype(np.int16), name=files.name_for(recording, 7), um=(1.0, 1.0),
                 choices=("left", "right") if chosen else (), place=place, made="firstnetwork.onnx", stage_um=(12.0, 13.0), traces=np.ones((2, 5), np.float32))
    p = Play(q)
    if chosen:
        p.choose(chosen)
    a = p.answer(who)
    a.by = who
    files.write_answer(folder, q, a)
    return q


@pytest.fixture
def lab(tmp_path):
    """A shared folder with answers to body parts and to a quest of the lab itself."""
    folder = tmp_path / "lab"
    own.write(folder, own.Quest("choice-side", "Which side?", choices=("left", "right"), images="//server/hiddenfolder", files="mouse-Fritz*"), new=True)
    for setup in ("northlab-1", "northlab-2"):
        for k in range(12):
            answer(folder, "choice-side", setup, f"mouse-Fritz_{k:02d}", "Anna", ("left", "right")[k % 2])
    answer(folder, "pose", "northlab-1", "S1-mouse-Fritz", "Berta", place="mouse-Fritz place")
    answer(folder, "pose", "northlab-1", "S1-mouse-Fritz", files.name_in_vr("Berta"), place="mouse-Fritz place")
    answer(folder, "pose", "northlab-2", "S2-mouse-Fritz", "Anna")
    networks.put(folder, "pose", POINTS, {"answers": 2, "new": {**GOOD, "setups": {"northlab-1": GOOD}}, "old": BAD, "apart": ["mouse-Fritz place"], "trained_as": "firstnetwork"})
    return folder


def everything(file) -> bytes:
    """All that is in the zip, unpacked, and the names."""
    out = b""
    with zipfile.ZipFile(file) as z:
        for name in z.namelist():
            data = z.read(name)
            if name.startswith(parcel.PROGRAMS):  # public
                assert data == (ROOT / name.removeprefix(f"{parcel.PROGRAMS}/")).read_bytes()
                continue
            out += name.encode() + b"\n"
            if name.endswith(".npz"):
                with zipfile.ZipFile(io.BytesIO(data)) as inner:
                    for one in inner.namelist():
                        with np.load(io.BytesIO(data)) as f:
                            a = f[one.removesuffix(".npy")]
                        out += ("\n".join(map(str, np.atleast_1d(a).ravel())) if a.dtype.kind == "U" else "").encode() + inner.read(one)
            out += data
    return out


# ---------------------------------------------------------------------- names
def test_the_same_recordings_are_kept_apart_under_other_names():
    chance = random.Random(3)
    for n in (2, 3, 7, 40, 300):
        old = [f"place {chance.random()}" for _ in range(n)]
        new = parcel.new_places(old)
        assert len(set(new.values())) == n
        for some in (old, old[:max(2, n // 2)], old[-2:]):  # a training may take only some of them
            assert {new[p] for p in networks.kept_apart(some)} == networks.kept_apart(new[p] for p in some)
            assert {f"setup01/{new[p]}" for p in networks.kept_apart(some)} == networks.kept_apart(f"setup01/{new[p]}" for p in some)
            assert [new[p] for p in sorted(some)] == sorted(new[p] for p in some)


def test_nothing_in_the_zip_names_people_setups_recordings_or_folders(lab, tmp_path):
    assert all(word.encode() in b"".join(str(f).encode() + f.read_bytes() for f in lab.rglob("*") if f.is_file()) for word in ("Anna", "northlab", "mouse-Fritz", "hiddenfolder"))
    about = parcel.pack_answers(lab, tmp_path / "a.zip", **NEVER)
    found = everything(tmp_path / "a.zip")
    for word in PRIVATE:
        for as_written in (word.encode(), word.encode("utf-32-le")):  # numpy's
            assert as_written.lower() not in found.lower(), word
    assert about["games"]["choice-side"]["images"] == 24 and about["games"]["pose"] == {"title": "", "images": 2, "network": networks.newest(lab, "pose")[0].name, "code": False}


def test_the_name_of_the_first_network_is_taken_out():
    onnx = POINTS.read_bytes()
    entry = b"\n\x0atrained_as\x12\x0cfirstnetwork"
    assert parcel.without_origin(onnx) == onnx
    assert parcel.without_origin(b"r" + bytes([len(entry)]) + entry + onnx) == onnx
    with pytest.raises(ValueError):
        parcel.without_origin(onnx[:-5])


# ---------------------------------------------------------------------- there
def test_answers_there_are_the_same(lab, tmp_path):
    parcel.pack_answers(lab, tmp_path / "a.zip", **NEVER)
    there = tmp_path / "there"
    parcel.unpack(tmp_path / "a.zip", there, **NEVER)
    for game in ("pose", "choice-side"):
        here, new = (list(files.answered(f, game)) for f in (lab, there))
        assert len(here) == len(new)
        for (q, answers), (q2, answers2) in zip(here, new):
            assert np.array_equal(q.image, q2.image) and q.choices == q2.choices and len(answers) == len(answers2)
            assert [a.chosen for a in answers] == [a.chosen for a in answers2] and np.array_equal(answers[0].said, answers2[0].said)
            assert not q2.made and not q2.stage_um and not q2.traces.size and q2.place
    assert sorted(a.by for _, answers in files.answered(there, "pose") for a in answers) == ["person1", "person2", "person2-vr"]
    quest = own.read(there, "choice-side")
    assert quest.choices == ("left", "right") and quest.images == parcel.LEFT_OUT
    assert networks.newest(there, "pose")[0].read_bytes() == networks.newest(lab, "pose")[0].read_bytes()
    assert not [f for f in there.iterdir() if f.name.startswith(".")]
    with pytest.raises(ValueError, match="already"):
        parcel.unpack(tmp_path / "a.zip", there, **NEVER)
    with pytest.raises(ValueError, match="no new network"):  # that one came with the answers
        parcel.pack_networks(there, tmp_path / "n.zip", **NEVER)
    assert not list(tmp_path.glob("n.zip*"))


def test_the_zip_has_the_programs_for_the_training(lab, tmp_path):
    """They run without the rest of pyRIS, and pyRIS itself takes none of them out of a zip."""
    parcel.pack_answers(lab, tmp_path / "a.zip", **NEVER)
    with zipfile.ZipFile(tmp_path / "a.zip") as z:
        z.extractall(tmp_path / "elsewhere", [n for n in z.namelist() if n.startswith(parcel.PROGRAMS)])
    root = tmp_path / "elsewhere" / parcel.PROGRAMS
    assert not (root / "src" / "pyris" / "gui").exists() and (root / "LICENSE").is_file()
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    got = subprocess.run([sys.executable, str(root / "tools" / "quests" / "trainer.py"), "--check"], capture_output=True, text=True, env=env, cwd=tmp_path)
    assert "missing" in json.loads(got.stdout), got.stderr
    parcel.unpack(tmp_path / "a.zip", tmp_path / "there", **NEVER)
    assert not (tmp_path / "there" / "programs").exists()


def test_a_recording_comes_first(lab, tmp_path):
    with pytest.raises(InterruptedError):
        parcel.pack_answers(lab, tmp_path / "a.zip", rests=lambda: True)
    assert not list(tmp_path.glob("a.zip*"))
    parcel.pack_answers(lab, tmp_path / "a.zip", **NEVER)
    with pytest.raises(InterruptedError):
        parcel.unpack(tmp_path / "a.zip", tmp_path / "there", rests=lambda: True)
    assert not list((tmp_path / "there").iterdir())


def test_code_of_the_lab_goes_along_only_if_it_trains(lab, tmp_path):
    code = own.folder_of(lab, "choice-side") / own.CODE
    code.write_text("def propose(image, network):\n    return None\n")
    parcel.pack_answers(lab, tmp_path / "a.zip", **NEVER)
    code.write_text(code.read_text() + "def train(labels, old, new, say):\n    pass\n")
    about = parcel.pack_answers(lab, tmp_path / "b.zip", **NEVER)
    assert about["games"]["choice-side"]["code"]
    assert [f"own/choice-side/{own.CODE}" in zipfile.ZipFile(tmp_path / f).namelist() for f in ("a.zip", "b.zip")] == [False, True]


# ---------------------------------------------------------------------- what comes back is not trusted
def rewritten(source, out, add=None, about=None):
    with zipfile.ZipFile(source) as a, zipfile.ZipFile(out, "w") as b:
        for name in a.namelist():
            data = a.read(name)
            b.writestr(name, json.dumps({**json.loads(data), **about}) if about and name == parcel.ABOUT else data)
        for name, data in (add or {}).items():
            b.writestr(name, data)
    return out


@pytest.mark.parametrize("add, about, words", [
    ({"../outside.npz": b"x"}, None, "does not belong"), ({"/outside.npz": b"x"}, None, "does not belong"), ({"pose/networks/../../x.onnx": b"x"}, None, "does not belong"),
    ({"quest.py": b"x"}, None, "does not belong"), ({"programs/pyRIS/src/../../x.py": b"x"}, None, "does not belong"), ({"pose/networks/run.py": b"x"}, None, "does not belong"),
    (None, {"version": 99}, "another version"), (None, {"format": "x"}, "not written by Quests"), (None, {"games": {"../x": {}}}, "not written by Quests")])
def test_other_files_are_refused(lab, tmp_path, add, about, words):
    parcel.pack_answers(lab, tmp_path / "a.zip", **NEVER)
    with pytest.raises(ValueError, match=words):
        parcel.unpack(rewritten(tmp_path / "a.zip", tmp_path / "b.zip", add, about), tmp_path / "there", **NEVER)
    assert not list((tmp_path / "there").iterdir()) and not (tmp_path / "outside.npz").exists()


def test_what_is_no_zip_or_damaged(tmp_path, lab):
    (tmp_path / "x.zip").write_bytes(b"no zip")
    parcel.pack_answers(lab, tmp_path / "a.zip", **NEVER)
    data = bytearray((tmp_path / "a.zip").read_bytes())
    data[len(data) // 2] ^= 255  # in the network, which is most of it
    (tmp_path / "y.zip").write_bytes(data)
    for name in ("x.zip", "y.zip"):
        with pytest.raises(ValueError, match="damaged"):
            parcel.unpack(tmp_path / name, tmp_path / "there", **NEVER)
        assert not list((tmp_path / "there").iterdir())


@pytest.fixture
def back(lab, tmp_path):
    """back(network, about): a zip with a network for body parts that was trained elsewhere."""
    def make(network=POINTS, weights=None, **about):
        there, n = tmp_path / "there", tmp_path / "new"
        shutil.rmtree(there, ignore_errors=True)
        n.mkdir(exist_ok=True)
        (n / "network.onnx").write_bytes(network.read_bytes() + b"r\x06\n\x01k\x12\x01v" if network.suffix == ".onnx" else network.read_bytes())  # another one than in use
        if weights is not None:
            (n / "network.pt").write_bytes(weights)
        networks.put(there, "pose", n / "network.onnx", {"answers": 2, "from": networks.newest(lab, "pose")[0].name, "old": BAD, "new": GOOD, "apart": ["r00001-00001a"], **about})
        parcel.pack_networks(there, tmp_path / "n.zip", **NEVER)
        return tmp_path / "n.zip"
    return make


def test_a_network_comes_back(lab, tmp_path, back):
    before = networks.newest(lab, "pose")[0]
    parcel.unpack(back(), lab, **NEVER)
    after, about = networks.newest(lab, "pose")
    assert after != before and before.is_file() and about["new"] == GOOD and "apart" not in about
    told = networks.state(lab, "pose")
    assert told["state"] == "done" and told["better"] and networks.learned_from(told) == 2
    with pytest.raises(ValueError, match="in use already"):
        parcel.unpack(tmp_path / "n.zip", lab, **NEVER)


def test_networks_in_use_do_not_stop_the_new_ones(lab, tmp_path, back):
    """Of two quests, one was taken over before."""
    parcel.unpack(back(), lab, **NEVER)
    there, first = tmp_path / "there", networks.newest(lab, "pose")[0]
    quest = own.Quest("pose-tail", "Tail", points=tuple(PoseModel(str(POINTS)).parts), images="x")
    for folder in (lab, there):
        own.write(folder, quest, new=True)
    networks.put(there, quest.game, POINTS, {"answers": 3, "from": "", "old": BAD, "new": GOOD})
    about = parcel.pack_networks(there, tmp_path / "two.zip", **NEVER)
    assert parcel.in_use(lab, tmp_path / "two.zip", about["games"]) == {"pose"}
    parcel.unpack(tmp_path / "two.zip", lab, **NEVER)
    assert networks.newest(lab, "pose")[0] == first and networks.newest(lab, quest.game)[0].read_bytes() == parcel.without_origin(POINTS.read_bytes())
    with pytest.raises(ValueError, match="in use already"):
        parcel.unpack(tmp_path / "two.zip", lab, **NEVER)


def test_answers_replace_no_network(lab, tmp_path):
    parcel.pack_answers(lab, tmp_path / "a.zip", **NEVER)
    there = tmp_path / "there"
    used = networks.put(there, "pose", POINTS, {})
    with pytest.raises(ValueError, match="a network of the same quest already"):
        parcel.unpack(tmp_path / "a.zip", there, **NEVER)
    assert networks.newest(there, "pose")[0] == used and not (there / "own").exists()


def test_some_space_stays_free_for_recordings(lab, tmp_path, monkeypatch):
    monkeypatch.setattr(parcel.shutil, "disk_usage", lambda _: SimpleNamespace(free=parcel.SPARE - 1))
    with pytest.raises(ValueError, match="Not enough space"):
        parcel.pack_answers(lab, tmp_path / "a.zip", **NEVER)
    assert not list(tmp_path.glob("a.zip*"))


@pytest.mark.parametrize("about, words", [({"from": "2020-01-01_000000.onnx"}, "not compared with"), ({"new": BAD}, "not clearly better"), ({"new": None}, "not known how good")])
def test_somebody_has_to_agree_if_there_are_doubts(lab, back, about, words):
    file, before = back(**about), networks.newest(lab, "pose")[0]
    with pytest.raises(ValueError, match=words):
        parcel.unpack(file, lab, **NEVER)
    assert networks.newest(lab, "pose")[0] == before
    parcel.unpack(file, lab, replace_=True, **NEVER)
    assert networks.newest(lab, "pose")[0] != before


class Evil:
    def __reduce__(self):
        return os.system, ("echo",)


def weights(what) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("network/data.pkl", pickle.dumps(what, protocol=2) if not isinstance(what, bytes) else what)
    return out.getvalue()


def test_weights_with_code_and_what_is_no_network_are_refused(lab, tmp_path, back):
    before = networks.newest(lab, "pose")[0]
    for bad in (weights(Evil()), weights(pickle.dumps(Evil(), protocol=4)), b"no zip"):
        with pytest.raises(ValueError, match="not only numbers"):
            parcel.unpack(back(weights=bad), lab, **NEVER)
    (tmp_path / "good.pt").write_bytes(weights({"filters": 3}))
    parcel._check_weights(tmp_path / "good.pt")
    (tmp_path / "x.txt").write_bytes(b"no network")
    with pytest.raises(ValueError, match="cannot be used|no network|damaged"):
        parcel.check_network("pose", tmp_path / "x.txt")
    with pytest.raises(ValueError, match="cannot be used"):  # one for body parts is none for cells
        parcel.check_network("cells", POINTS)
    quest = own.Quest("pose-tail", "Tail", points=("tail",), images="x")
    with pytest.raises(ValueError, match="other points"):
        parcel.check_network("pose-tail", POINTS, quest)
    assert networks.newest(lab, "pose")[0] == before


# ---------------------------------------------------------------------- the whole way
@pytest.fixture
def trainer(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "tools" / "quests"))
    monkeypatch.syspath_prepend(str(ROOT / "tools" / "deeplabcut"))
    import trainer
    return trainer


def test_there_and_back(lab, tmp_path, trainer, monkeypatch):
    code = own.write(lab, own.Quest("choice-bright", "Bright?", choices=("no", "yes"), images="x"), new=True, code=own.MAY_DO)
    for k in range(200):
        q = Question("choice-bright", "northlab-1", f"S{k}", np.random.default_rng(k).normal(0, 1, (1, 32, 32)).astype(np.float32), name=files.name_for(f"S{k}", 0))
        q.image[0, :16] += 5 * (k % 2)
        p = Play(q)
        p.choose(("no", "yes")[k % 2])
        files.write_answer(lab, q, p.answer("Anna"))
    parcel.pack_answers(lab, tmp_path / "a.zip", ["choice-bright"], **NEVER)
    said = []
    monkeypatch.setattr(trainer, "tell", said.append)
    monkeypatch.setattr(trainer, "BOTH_S", 0.0)
    monkeypatch.setattr(trainer, "card", lambda: ("Card 1", ""))

    def here(self, game, place, about):  # another process would not see what this test has allowed
        trainer.train_here(game, place)
        return json.loads((place / "result.json").read_text())
    monkeypatch.setattr(trainer.Trainer, "_run", here)
    assert trainer.train_zip(tmp_path / "a.zip", tmp_path / "work") == 1 and any("--allow-code" in words for words in said)
    assert not (tmp_path / "a_networks.zip").exists()
    monkeypatch.setattr(trainer.Trainer.__init__, "__defaults__", (*trainer.Trainer.__init__.__defaults__[:2], lambda: False, said.append, False))
    assert trainer.train_zip(tmp_path / "a.zip", tmp_path / "work", allow_code=True) == 0, said
    assert not list((tmp_path / "work").iterdir()) and (tmp_path / "a_networks.zip").exists(), "\n".join(said)
    parcel.unpack(tmp_path / "a_networks.zip", lab, **NEVER)
    _, about = networks.newest(lab, code.game)
    assert about["new"]["missed"] == 0 and about["answers"] == 200 and not about["from"]


def test_without_a_first_network_it_says_what_to_do(lab, tmp_path, trainer, monkeypatch):
    own.write(lab, own.Quest("cells-nuclei", "Nuclei", images="x"), new=True)
    answer(lab, "cells-nuclei", "northlab-1", "S1", "Anna")
    parcel.pack_answers(lab, tmp_path / "a.zip", ["cells-nuclei"], **NEVER)
    said = []
    monkeypatch.setattr(trainer, "tell", said.append)
    monkeypatch.setattr(trainer, "missing", lambda game: [])
    assert trainer.train_zip(tmp_path / "a.zip", tmp_path / "work") == 1
    assert any("no network to begin with" in words and "--begin cells" in words for words in said), said


def test_a_first_network_can_be_named_there(lab, tmp_path, trainer, monkeypatch):
    """A lab without a graphics card cannot put one into its folder. What nobody has trained is not taken back."""
    own.write(lab, own.Quest("cells-nuclei", "Nuclei", images="x"), new=True)
    answer(lab, "cells-nuclei", "northlab-1", "S1", "Anna")
    parcel.pack_answers(lab, tmp_path / "a.zip", ["cells-nuclei"], **NEVER)
    for end in (".onnx", ".pth"):
        (tmp_path / f"first{end}").write_bytes(b"network")
    begun, said = [], []
    monkeypatch.setattr(trainer, "tell", said.append)
    monkeypatch.setattr(trainer, "missing", lambda game: [])
    monkeypatch.setattr(trainer, "card", lambda: ("Card 1", ""))
    monkeypatch.setattr(trainer.Trainer, "train", lambda self, game, answered: begun.append((game, self._network(game)[1]["trained_as"])) or self._now.discard(game) or True)
    assert trainer.train_zip(tmp_path / "a.zip", tmp_path / "work", first=[("cells", tmp_path / "first.onnx")]) == 0, said
    assert begun == [("cells-nuclei", "first")] and not (tmp_path / "a_networks.zip").exists()


# ---------------------------------------------------------------------- Google Colab
def steps():
    notebook = json.loads((ROOT / training.NOTEBOOK).read_text(encoding="utf-8"))
    return ["".join(c["source"]) for c in notebook["cells"] if c["cell_type"] == "code"]


def test_colab_gets_the_same_programs_as_pyris_installs():
    known = {}
    exec(next(line for line in steps()[1].splitlines() if line.startswith("PACKAGES")), known)
    assert tuple(known["PACKAGES"]) == training.PACKAGES and '"-c", "conda-forge", "--override-channels"' in steps()[1]


@pytest.mark.parametrize("written", ("lab/our.zip", "/lab/our.zip", "lab", " lab/ ", "{drive}/lab", "'{drive}/lab/our.zip'", "lab/none.zip"))
def test_the_zip_is_found_anywhere_in_the_drive(lab, tmp_path, monkeypatch, written):
    drive = tmp_path / "drive" / "MyDrive"
    (drive / "lab").mkdir(parents=True)
    for k, name in enumerate(("before.zip", "our.zip", "our_networks.zip")):
        parcel.pack_answers(lab, drive / "lab" / name, ["choice-side"], **NEVER)
        os.utime(drive / "lab" / name, (k, k))
    colab = types.ModuleType("google.colab")
    colab.drive = SimpleNamespace(mount=lambda to: None)
    monkeypatch.setitem(sys.modules, "google", types.ModuleType("google"))
    monkeypatch.setitem(sys.modules, "google.colab", colab)
    one, known = steps()[0].replace('"/content"', repr(tmp_path.as_posix())).replace('FROM = "This computer"', 'FROM = "Google Drive"'), {}
    one = one.replace('IN_DRIVE = "quests_answers.zip"', f"IN_DRIVE = {written.format(drive=drive.as_posix())!r}")
    if "none" in written:
        with pytest.raises(SystemExit, match="IN_DRIVE"):
            exec(one, known)
    else:
        exec(one, known)
        assert (known["ZIP"], known["OUT"].name) == (drive / "lab" / "our.zip", "our_networks.zip")


@pytest.mark.parametrize("where", ("This computer", "Google Drive"))
def test_the_notebook_trains_what_is_in_the_zip(lab, tmp_path, monkeypatch, where):
    """All but the installation, with the real program for the training and a quest that trains with code of its own."""
    own.write(lab, own.Quest("choice-bright", "Bright?", choices=("no", "yes"), images="x"), new=True, code=own.MAY_DO)
    for k in range(200):
        q = Question("choice-bright", "northlab-1", f"S{k}", np.random.default_rng(k).normal(0, 1, (1, 32, 32)).astype(np.float32), name=files.name_for(f"S{k}", 0))
        q.image[0, :16] += 5 * (k % 2)
        p = Play(q)
        p.choose(("no", "yes")[k % 2])
        files.write_answer(lab, q, p.answer("Anna"))
    parcel.pack_answers(lab, tmp_path / "a.zip", ["choice-bright"], **NEVER)
    here = tmp_path / "content"
    drive = here / "drive" / "MyDrive"
    drive.mkdir(parents=True)
    shutil.copy(tmp_path / "a.zip", drive / "quests_answers.zip")
    down = []
    colab = types.ModuleType("google.colab")
    colab.files = SimpleNamespace(upload_file=lambda to: shutil.copy(tmp_path / "a.zip", to), download=down.append)
    colab.drive = SimpleNamespace(mount=lambda to: None)
    monkeypatch.setitem(sys.modules, "google", types.ModuleType("google"))
    monkeypatch.setitem(sys.modules, "google.colab", colab)
    one, two, three, four = steps()
    known = {}
    exec(one.replace('"/content"', repr(str(here))).replace('FROM = "This computer"', f"FROM = {where!r}"), known)
    begin, rest = two.index("import os"), two.index("WANTED =")
    exec(two[begin:rest].replace('HERE / "training" / "bin" / "python"', repr(Path(sys.executable)).replace("WindowsPath", "Path").replace("PosixPath", "Path")), known)
    exec(three, known)
    assert known["FAILED"]  # nobody has allowed the code
    with pytest.raises(SystemExit, match="no new network"):
        exec(four, known)
    exec(three.replace("ALLOW_CODE = False", "ALLOW_CODE = True"), known)
    assert not known["FAILED"]
    exec(four, known)
    out = (drive if where == "Google Drive" else here) / "quests_answers_networks.zip"
    assert down == [str(out)]
    parcel.unpack(out, lab, **NEVER)
    assert networks.newest(lab, "choice-bright")[1]["answers"] == 200


@pytest.mark.parametrize("why", ("stopped", "recorded"))
def test_what_was_ended_in_the_middle_leaves_nothing(lab, tmp_path, monkeypatch, why):
    records = []
    real = training.Program
    monkeypatch.setattr(training, "Program", lambda command, say, env=None: real([sys.executable, "-c",
                        "import sys, time, pathlib; pathlib.Path(sys.argv[3], f'.zip_{sys.argv[5]}_x').mkdir(); print('begun', flush=True); time.sleep(60)", *command[3:]], say, env))
    work = training.Training(lab, rests=lambda: bool(records), kept=tmp_path / "kept.json", python=lambda: None)
    try:
        until(lambda: work.looked)
        work.bring(tmp_path / "n.zip")
        until(lambda: list(lab.glob(".zip_*")))
        if why == "stopped":
            work.stop()
        else:
            records.append(1)
            until(lambda: not work.busy)
            monkeypatch.setattr(training, "Program", lambda command, say, env=None: real([sys.executable, "-c", "print('done')"], say, env))
            records.clear()
        until(lambda: not list(lab.glob(".zip_*")))
        if why == "recorded":
            until(lambda: work.zip == ("ok", "done"))  # begun anew
    finally:
        work.close()


def test_the_page(lab, tmp_path, back, monkeypatch):
    from PySide6 import QtGui, QtWidgets

    from labstyle import apply_style
    from pyris.gui.quests.training_page import TrainingPage
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv[:1])
    apply_style(app)
    work = training.Training(lab, rests=lambda: False, kept=tmp_path / "kept.json", python=lambda: None)
    page = TrainingPage(work)

    def shown(done):
        until(lambda: app.processEvents() or done())
    try:
        page.show()
        shown(page.export_btn.isEnabled)
        assert page.networks_btn.isEnabled()
        opened = []
        monkeypatch.setattr(QtGui.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()) or True)
        monkeypatch.setattr(page, "_sure", lambda *a, **k: False)
        page.colab_btn.click()
        assert not opened  # not agreed
        monkeypatch.setattr(page, "_sure", lambda *a, **k: True)
        page.colab_btn.click()
        assert opened == [training.COLAB] and training.COLAB.endswith(training.NOTEBOOK)
        file = tmp_path / "out"
        monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", lambda *a, **k: (str(file), ""))
        page.export_btn.click()
        shown(lambda: work.zip[0] in ("ok", "error"))
        assert work.zip[0] == "ok" and "26 answered images of 2 quests" in work.zip[1] and parcel.look(tmp_path / "out.zip")["what"] == parcel.ANSWERS
        asked, before = [], networks.newest(lab, "pose")[0]
        page._sure = lambda *a, **k: asked.append((a, k)) or len(asked) > 1
        monkeypatch.setattr(QtWidgets.QFileDialog, "getOpenFileName", lambda *a, **k: (str(back()), ""))
        shown(page.import_btn.isEnabled)
        page.import_btn.click()
        shown(lambda: asked or work.zip[0] == "error")
        assert asked, (work.zip, list(work.lines))
        assert "found 90 of 100, the one before 40 of 100" in asked[0][0][2] and not asked[0][1]["warn"]
        shown(lambda: not work.busy)
        assert networks.newest(lab, "pose")[0] == before  # not agreed
        shown(page.import_btn.isEnabled)
        page.import_btn.click()
        shown(lambda: networks.newest(lab, "pose")[0] != before)
        shown(lambda: not work.busy)
        (tmp_path / "x.zip").write_bytes(b"no zip")
        monkeypatch.setattr(QtWidgets.QFileDialog, "getOpenFileName", lambda *a, **k: (str(tmp_path / "x.zip"), ""))
        shown(page.import_btn.isEnabled)
        page.import_btn.click()
        shown(lambda: work.zip[0] == "error")
        shown(lambda: "not a zip" in page.zip.text() if hasattr(page.zip, "text") else True)
    finally:
        page.timer.stop()
        page.close()
        work.close()
        page.deleteLater()
