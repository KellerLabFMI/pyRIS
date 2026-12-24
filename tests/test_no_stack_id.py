"""The file server with the stack IDs goes away while a recording runs: it never ends because of that, and no frame is lost."""

import json
import time
from pathlib import Path

import pytest

from pyris.engine import stackid
from pyris.engine.config import load_config
from pyris.engine.engine import Engine
from pyris.engine.fiber import fiberfile, protocol as p
from pyris.engine.twophoton.binfile import BinReader, read_ini
from pyris.engine.widfile import WidReader, read_wii
from test_fiber_engine import engine as fiber, scanned  # noqa: F401
from test_twophoton_engine import engine as twophoton, light  # noqa: F401


@pytest.fixture
def engine(tmp_path):
    cfg = load_config(str(tmp_path / "none.yaml"))
    cfg.update(min_free_disk_gb=0, **{k: str(tmp_path / k) for k in ("save_folder", "test_stack_id_folder", "lost_frames_folder",
                                                                       "records_folder")})
    cfg["acquisition"].update(roi=[896, 960, 256, 128], exposure_ms=5.0)
    cfg["simulation"]["prerendered"] = True
    cfg["storage"].update(max_file_min=2 / 60, save_details=True)
    cfg["hardware"]["opto"] = False
    e = Engine(cfg)
    e.wait_ready()
    yield e
    e.shutdown()


def away(monkeypatch, e, when):
    """No stack ID while when(engine) is true."""
    new = e._new_files

    def files(*a):
        if when(e):
            raise OSError("the file server does not answer")
        return new(*a)
    monkeypatch.setattr(e, "_new_files", files)


def run(e, seconds=90):
    end = time.time() + seconds
    while e.state != "idle":
        e.poll()
        assert time.time() < end, e.messages[-3:]
        time.sleep(0.01)


def in_files(e):
    """Frames of each file, per channel."""
    out = {}
    for wid in sorted(Path(e.cfg["save_folder"]).glob("*.wid")):
        out.setdefault(wid.stem.split("_")[-1], []).append(len(WidReader(wid)))
    return out


def test_widefield_stays_in_its_file_until_there_is_a_number(engine, monkeypatch):
    e = engine
    e.start_recording(duration_s=5)
    job = e.job
    away(monkeypatch, e, lambda e: job["units"] < 2)
    per_file, n = job["per_file"], job["n_frames"]
    run(e)
    assert e.last_result["problems"] == [] and in_files(e) == {s: [2 * per_file, n - 2 * per_file] for s in ("ch525", "ch610")}
    assert any("no stack ID for the next file" in m and "goes on in" in m for m in e.messages)
    first, second = (sorted(Path(e.cfg["save_folder"]).glob(f"*_ch525{x}")) for x in (".wii", ".wid"))
    info = [read_wii(f) for f in first]
    assert [i["Frames_planned"] for i in info] == [str(2 * per_file), str(n - 2 * per_file)] and len(second) == 2
    assert [i["File_of_recording"] for i in info] == ["1 of 2", "2 of 2"] and info[1]["First_frame_in_recording"] == str(2 * per_file)
    metas = [json.loads(f.read_text(encoding="utf-8")) for f in sorted(Path(e.cfg["save_folder"]).glob("*_acq.json"))]
    assert [m["frames_per_channel"] for m in metas] == [2 * per_file, n - 2 * per_file] and metas[1]["recording"]["first_frame"] == 2 * per_file
    # the start signal rose three times: the numbers for those who record along
    told = json.loads(next(Path(e.cfg["records_folder"]).rglob("current_stackid_test.json")).read_text(encoding="utf-8"))
    a, b = (m["stack_id"] for m in metas)
    assert told["stack_ids"] == [a, a, b]


def test_widefield_without_any_further_number(engine, monkeypatch):
    e = engine
    away(monkeypatch, e, lambda e: e.job is not None)
    e.start_recording(duration_s=5)
    n = e.job["n_frames"]
    run(e)
    assert e.last_result["problems"] == [] and in_files(e) == {"ch525": [n], "ch610": [n]}
    wii = read_wii(next(Path(e.cfg["save_folder"]).glob("*.wii")))
    assert wii["Frames_planned"] == str(n) and "File_of_recording" not in wii


def test_fiber_has_all_trials_in_the_longer_movie(fiber, monkeypatch):  # noqa: F811
    e = fiber
    scanned(e)
    e.cfg["storage"]["max_file_min"] = 3 / 60
    away(monkeypatch, e, lambda e: e.job is not None)
    prot = p.Protocol("test", baseline_before_ms=500, baseline_after_ms=300, blocks=1, pre_ms=1500, stim_ms=200, post_min_ms=400,
                      post_max_ms=600, conditions=p.fill_combinations([(1, "f0"), (3, "f2")], [20]))
    started = e.start_protocol(prot, seed=3)
    whole = p.schedule_table(e.job["protocol"][1])
    run(e)
    config = fiberfile.read_h5(started["names"]["wii0"])
    assert e.last_result["problems"] == [] and config["frames_saved"] == started["frames"] and config["finished"]
    assert list(config["protocol"]["trials"]["stim_frame"]) == whole["stim_frame"] and "recording" not in config


@pytest.mark.parametrize("kind, never", [("time", False), ("time", True), ("time_z", False)])
def test_two_photon(twophoton, monkeypatch, kind, never):  # noqa: F811
    e = twophoton
    light(e)
    e.cfg["storage"]["max_file_min"] = 1.2 / 60  # 240 frames at 200 Hz
    if kind == "time":
        e.cfg["acquisition"]["duration_s"] = 3.2
    else:
        e.cfg["acquisition"]["type"] = kind
        e.cfg["zseries"].update(start_um=150.0, stop_um=170.0, step_um=20.0, frames=120, repeats=3, order="stacks", interval_s=0)
    number = [0]
    away(monkeypatch, e, lambda e: e.job is not None and (never or e.job["units"] < 2))
    info = e.start_recording()
    number = e.job["plan"].files[:]
    result = e.wait_idle(90)
    assert len(number) == 3 and result["problems"] == [] and result["frames"] == info["frames"] == sum(number)
    files = sorted(Path(e.cfg["save_folder"]).glob("*_ch525.bin"))
    want = [sum(number)] if never else [number[0] + number[1], number[2]]
    assert [BinReader(f).total for f in files] == want
    assert [int(float(read_ini(f.with_suffix(".ini"))["pyris.frames_planned"])) for f in files] == want
    assert read_ini(files[0].with_suffix(".ini"))["pyris.file_of_recording"] == f"1 of {len(want)}"
    assert not list(files[0].parent.glob("*.new"))


def test_numbers_of_a_leader_that_went_on_alone():
    told = {"stack_ids": [41], "recording": "S1-T41", "file_min": 5.0}
    led = stackid.Led(lambda: told, 41)
    led.stayed(1)
    told["stack_ids"].append(42)
    assert led.number(1, 0.0) == 42  # it stayed in its file as well
    led = stackid.Led(lambda: told, 41)
    led.stayed(1)  # 42 has begun there meanwhile
    assert led.number(1, 0.0) is None
    told["stack_ids"].append(43)
    assert led.number(1, 0.0) == 43
