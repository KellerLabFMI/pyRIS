"""Stack IDs: one file per number in a shared folder."""

import json
import os
import subprocess
import sys
import threading
import time

import pytest

from pyris.engine import stackid
from pyris.engine.config import load_config
from pyris.engine.engine import Engine

TAKE = """
import sys
from pyris.engine.stackid import take
print(*[take(sys.argv[1], 1000000, {"setup": sys.argv[2]}) for _ in range(int(sys.argv[3]))])
"""


def test_numbers_follow_each_other_over_the_subfolders(tmp_path):
    assert [stackid.take(tmp_path, 1000000, {"setup": "x"}) for _ in range(3)] == [1000000, 1000001, 1000002]
    note = json.loads((tmp_path / "1000" / "1000001.json").read_text(encoding="utf-8"))
    assert note["setup"] == "x" and note["computer"] and note["user"] and note["taken"]
    (tmp_path / "1000" / "1000999.json").touch()  # the last one of a subfolder; an empty file counts too
    assert stackid.take(tmp_path, 1000000) == 1001000
    (tmp_path / "1002").mkdir()  # a program ended between making the subfolder and the file
    (tmp_path / "notes.txt").touch()
    (tmp_path / "old").mkdir()
    assert stackid.take(tmp_path, 1000000) == 1002000
    assert stackid.take(tmp_path, 3000000) == 3000000  # a higher start is respected, a lower one never goes back
    assert stackid.take(tmp_path, 1000000) == 3000001


def test_an_outdated_look_into_the_folder_gives_no_number_twice(tmp_path, monkeypatch):
    for _ in range(3):
        stackid.take(tmp_path, 1000000)
    monkeypatch.setattr(stackid, "_highest", lambda folder, suffix="": None if suffix else 1000)
    assert stackid.take(tmp_path, 1000000) == 1000003


def test_programs_at_the_same_time_never_get_the_same_number(tmp_path):
    p = [subprocess.Popen([sys.executable, "-c", TAKE, str(tmp_path), f"rig{i}", "100"], stdout=subprocess.PIPE,
                          text=True) for i in range(6)]
    got = [[int(x) for x in q.communicate(timeout=60)[0].split()] for q in p]
    assert all(g == sorted(g) and len(g) == 100 for g in got)
    assert sorted(sum(got, [])) == list(range(1000000, 1000600))  # none twice, none left out
    for i, numbers in enumerate(got):
        for n in numbers:
            assert json.loads((tmp_path / "1000" / f"{n}.json").read_text(encoding="utf-8"))["setup"] == f"rig{i}"


def test_no_folder_and_no_answer(tmp_path):
    with pytest.raises(RuntimeError, match="cannot be reached"):
        stackid.take(tmp_path / "gone", 1000000)
    assert not (tmp_path / "gone").exists()
    t = time.time()
    with pytest.raises(RuntimeError, match="did not answer"):
        stackid.in_time(lambda: time.sleep(3), 0.1)
    assert time.time() - t < 1


def test_the_file_for_the_auxiliary_program_is_always_complete(tmp_path):
    file, seen, end = tmp_path / "now.json", [], threading.Event()
    stackid.write_current(file, "S1-T1", "rig", [1])

    def read():
        while not end.is_set():
            try:
                seen.append(json.loads(file.read_text(encoding="utf-8"))["stack_ids"][-1])
            except PermissionError:  # being replaced at this moment
                pass
            time.sleep(0.001)
    t = threading.Thread(target=read, daemon=True)
    t.start()
    for n in range(2, 200):
        stackid.write_current(file, "S1-T1", "rig", [1, n])
    end.set()
    t.join()
    assert len(seen) > 10 and seen == sorted(seen)
    assert os.listdir(tmp_path) == ["now.json"]


def test_a_recording_in_production_and_a_simulated_one(tmp_path, monkeypatch):
    cfg = load_config(str(tmp_path / "none.yaml"))
    cfg.update(save_folder=str(tmp_path / "data"), stack_id_folder=str(tmp_path / "nas"), min_free_disk_gb=0,
               test_stack_id_folder=str(tmp_path / "test"), lost_frames_folder=str(tmp_path / "lost"), records_folder=str(tmp_path / "records"), current_stack_id_file=str(tmp_path / "now.json"))
    cfg["acquisition"].update(roi=[896, 960, 256, 128], exposure_ms=5.0)
    cfg["simulation"]["prerendered"] = True
    cfg["storage"]["max_file_min"] = 1 / 60
    cfg["hardware"]["opto"] = False
    e = Engine(cfg)
    try:
        e.wait_ready()

        def record(s):
            stack = e.start_recording(duration_s=s)["stack"]
            e.wait_idle(60)
            assert e.last_result["problems"] == []
            return stack
        assert e.test_numbers and record(0.5) == 1
        assert not (tmp_path / "now.json").exists()  # nothing for a real auxiliary program

        monkeypatch.setattr(Engine, "simulated", False)  # as with real devices
        with pytest.raises(RuntimeError, match="cannot be reached"):
            e.start_recording(duration_s=0.5)
        assert e.state == "idle" and list((tmp_path / "test" / "0").iterdir()) == [tmp_path / "test" / "0" / "1.json"]
        (tmp_path / "nas").mkdir()
        assert record(2.5) == 350000  # three files
        now = json.loads((tmp_path / "now.json").read_text(encoding="utf-8"))
        assert now["stack_ids"] == [350000, 350001, 350002] and now["recording"] == "S1-T350000"
        assert len(list((tmp_path / "data").glob("S1-T350002_*.wid"))) == 2
        assert record(0.5) == 350003
    finally:
        e.shutdown()
