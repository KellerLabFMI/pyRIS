"""One NWB file for each recording, made by itself: engine/nwb.py."""

import multiprocessing as mp
import os
import time
from pathlib import Path

import h5py
import numpy as np
import pytest
from pynwb import NWBHDF5IO, validate
from test_combine import BASE, auxiliary, files_in, widefield
from test_newrig import ENGINES, first_of_each, folder, record, simulated  # noqa: F401
from test_notes import until

from pyris import rigs
from pyris.engine import combine, helpers, newrig, nwb
from pyris.engine.config import defaults, load_config
from pyris.engine.formats import found_in
from pyris.engine.notes import Notes

NUMBER = 350012


@pytest.fixture
def quick(monkeypatch, own_notes):
    monkeypatch.setattr(nwb, "LOOK_S", 0.05)
    monkeypatch.setattr(nwb, "QUIET_S", 0.2)
    monkeypatch.setattr(helpers, "recording", lambda: False)
    said = []
    yield said
    for path in nwb.waiting():  # the thread ends
        path.unlink(missing_ok=True)
    until(lambda: nwb._maker is None or not nwb._maker.is_alive())


@pytest.fixture
def images(tmp_path):
    out = tmp_path / "imaging"
    out.mkdir()
    return out, widefield(out)


def ask(said, folders, notes=None):
    nwb.ask(NUMBER, BASE, folders, notes, True, lambda text, level="INFO": said.append((level, text)))


def everything_in(file) -> bool:
    got = combine.check(file)
    return bool(got) and all(got.values())


# ------------------------------------------------------------------ which setups
def test_the_standard_of_new_setups_and_not_of_the_lab(folder, tmp_path):  # noqa: F811
    for engine in ENGINES:
        if "nwb" not in defaults(engine):
            continue
        path = folder / f"rig7-{engine}" / "rig.yaml"
        newrig.write(path, first_of_each(engine))
        straight = "record_nwb" in defaults(engine).get("storage", {}) and engine != "fiber"
        assert load_config(path)["nwb"] is True and nwb.makes(load_config(path))
        assert (load_config(path).get("storage") or {}).get("record_nwb", False) is straight
        old = path.read_text(encoding="utf-8").replace("  record_nwb: true\n", "").replace("nwb: true\n", "")
        path.write_text(old, encoding="utf-8")  # as before there was this setting
        assert load_config(path)["nwb"] is False
        newrig.write(path, newrig.read(path))
        assert load_config(path)["nwb"] is False and not (load_config(path).get("storage") or {}).get("record_nwb")
    real = sorted(Path(rigs.__file__).parents[2].glob("rigs/**/rig.yaml"))
    assert len(real) > 10 and not any(load_config(p).get("nwb") for p in real)
    assert not any((load_config(p).get("storage") or {}).get("record_nwb") for p in real)


def test_only_the_program_with_the_images_makes_it(tmp_path):
    main, page = tmp_path / "rig7" / "rig.yaml", tmp_path / "rig7" / "ephys" / "rig.yaml"
    page.parent.mkdir(parents=True)
    main.touch(), page.touch()
    assert nwb.makes({"_path": str(main), "nwb": True}) and not nwb.makes({"_path": str(main), "nwb": False})
    assert not nwb.can({"_path": str(page), "nwb": True})
    assert not nwb.can({"_path": str(main), "nwb": True, "rig": {"machine": {"of": "rig6", "number": 1}}})


# ------------------------------------------------------------------ the file
def test_it_is_made_checked_and_can_be_read(quick, images, tmp_path):
    out, movies = images
    before = files_in(out)
    ask(quick, [out])
    file = out / f"{BASE}.nwb"
    until(lambda: len(quick) == 2, 60)
    assert not nwb.waiting() and everything_in(file)
    assert {k: v for k, v in files_in(out).items() if k != file.name} == before  # the raw files, and nothing is left over
    assert [level for level, _ in quick] == ["INFO", "INFO"] and "holds the same as the raw files" in quick[-1][1]
    assert not validate(path=str(file))
    with NWBHDF5IO(str(file), "r") as io:
        for channel, movie in movies.items():
            np.testing.assert_array_equal(io.read().acquisition[f"widefield_{channel}"].data[:].swapaxes(1, 2), movie)
    assert not found_in(out, os.listdir(out))  # in the list of recordings it is not a second one
    for name in before:
        (out / name).unlink()
    assert [e["base"] for e in found_in(out, os.listdir(out))] == [file.name]  # alone it is


def test_it_waits_for_recordings_and_for_open_files(quick, images, own_notes, monkeypatch):
    out, _ = images
    on = [True]
    monkeypatch.setattr(helpers, "recording", lambda: bool(on))
    monkeypatch.setattr(nwb, "_work", None)  # it could not even be started
    ask(quick, [out])
    time.sleep(0.6)
    assert not quick and nwb.waiting()
    r = nwb._read(nwb.waiting()[0])
    notes = Notes("imaging", rests=lambda: False)
    cfg = {"_path": "rigs/rig9-wf/rig.yaml", "auxrec": {"rig9-wf-aux": "aux"}}
    notes.sign_in(cfg, NUMBER, BASE, True)
    notes.sign_out(cfg, NUMBER, BASE, [out], [], True)
    until(lambda: not notes.waiting)
    r["notes"] = str(own_notes / "local" / "test")
    assert nwb.unfinished(r)  # the auxiliary recorder has not said anything
    other = Notes("auxiliary", rests=lambda: False)
    other.sign_in({"_path": "rigs/rig9-wf-aux/rig.yaml"}, NUMBER, "", True)
    until(lambda: not other.waiting)
    assert nwb.unfinished(r)
    other.sign_out({"_path": "rigs/rig9-wf-aux/rig.yaml"}, NUMBER, BASE, [out], [], True)
    until(lambda: not other.waiting)
    assert not nwb.unfinished(r)


def test_what_comes_later_is_put_into_it(quick, images, own_notes, tmp_path, monkeypatch):
    out, _ = images
    monkeypatch.setattr(nwb, "OTHERS_S", 0.0)
    monkeypatch.setattr(nwb, "AGAIN_S", 0.3)
    notes = Notes("imaging", rests=lambda: False)
    cfg = {"_path": "rigs/rig9-wf/rig.yaml", "auxrec": {"rig9-wf-aux": "aux"}}
    notes.sign_in(cfg, NUMBER, BASE, True)
    notes.sign_out(cfg, NUMBER, BASE, [out], [], True)
    until(lambda: not notes.waiting)
    ask(quick, [out], own_notes / "local" / "test")
    until(lambda: any("Not in it yet: rig9-wf-aux" in text for _, text in quick), 60)
    assert nwb.waiting()
    far = tmp_path / "aux_pc"
    far.mkdir()
    auxiliary(far)
    other = Notes("auxiliary", rests=lambda: False)
    other.sign_out({"_path": "rigs/rig9-wf-aux/rig.yaml"}, NUMBER, BASE, [far], [], True)
    until(lambda: not nwb.waiting(), 60)
    assert f"{BASE}.lvd" in combine.check(out / f"{BASE}.nwb") and everything_in(out / f"{BASE}.nwb")


def test_after_a_kill_it_is_made_at_the_next_start(images, own_notes, monkeypatch, quick):
    out, _ = images
    before = files_in(out)
    monkeypatch.setattr(nwb, "go_on", lambda say: None)
    ask(quick, [out])
    path, = nwb.waiting()
    says = mp.get_context("spawn").Queue()
    process = mp.get_context("spawn").Process(target=nwb._work, args=(str(path), says), daemon=True)
    process.start()
    until(lambda: (out / f"{BASE}.nwb.partial").exists() or list(out.glob(f"{combine.TEMP}*")), 60)
    process.kill()
    process.join()
    assert not (out / f"{BASE}.nwb").exists() and path.exists() and path.with_name("busy").exists()
    monkeypatch.undo()
    monkeypatch.setattr(nwb, "WAITING", path.parent)
    monkeypatch.setattr(nwb, "LOOK_S", 0.05)
    monkeypatch.setattr(helpers, "recording", lambda: False)
    Notes("imaging")  # as each program has one
    until(lambda: not nwb.waiting(), 60)
    assert everything_in(out / f"{BASE}.nwb") and set(files_in(out)) == {*before, f"{BASE}.nwb"}


def test_a_failure_is_told_once_and_changes_nothing(quick, images, monkeypatch):
    out, _ = images
    (out / f"{BASE}.nwb").write_bytes(b"of somebody else")
    before = files_in(out)
    ask(quick, [out])
    until(lambda: any(level == "WARN" for level, _ in quick), 60)
    time.sleep(1)
    assert len([1 for level, _ in quick if level == "WARN"]) == 1 and files_in(out) == before and nwb.waiting()


@pytest.mark.parametrize("rows", [1, 7, 32, 50])
def test_with_several_cores_the_numbers_are_the_same(tmp_path, rows):
    from concurrent.futures import ThreadPoolExecutor
    data = np.random.default_rng(2).integers(0, 65535, (rows, 30, 20), np.uint16, endpoint=True)
    with h5py.File(tmp_path / "a.h5", "w") as f, ThreadPoolExecutor(3) as pool:
        d = f.create_dataset("a", data.shape, "<u2", chunks=(min(rows, 4), 30, 20), compression="gzip", compression_opts=1, shuffle=True)
        for a in range(0, rows, 12):
            combine._put(d, a, data[a:a + 12], pool)
    with h5py.File(tmp_path / "a.h5", "r") as f:
        np.testing.assert_array_equal(f["a"][()], data)


# ------------------------------------------------------------------ a whole recording
def test_a_new_setup_gives_nwb_files(folder, tmp_path, quick):  # noqa: F811
    path = folder / "rig7-wf-1c" / "rig.yaml"
    newrig.write(path, first_of_each("widefield"))
    cfg = simulated(path, tmp_path)
    assert cfg["nwb"]
    record(cfg)
    until(lambda: any("_" not in p.name for p in (tmp_path / "data").glob("*.nwb")) and not nwb.waiting(), 90)
    file, = (p for p in (tmp_path / "data").glob("*.nwb") if "_" not in p.name)
    assert everything_in(file) and list((tmp_path / "data").glob(f"{file.stem}_*.nwb")) and not list((tmp_path / "data").glob("*.w*"))
