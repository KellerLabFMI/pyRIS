"""Backup of recordings and its check (engine/backup.py), and their buttons on the Recordings page. The backup folders are folders of the test."""

import json
import os
import threading
import time

import pytest
from test_acquire_layout import window  # noqa: F401

from labstyle import COLOR
from pyris import rigs
from pyris.engine import backup, backup_links, helpers, streams, users
from pyris.engine.backup import Choice, Job, find, stack_ids


@pytest.fixture
def lab(tmp_path):
    """Two recordings of 350012 and 350013 with the notes of their stack IDs, and two backup folders."""
    roots = [tmp_path / "nas1", tmp_path / "nas2"]
    for r in roots:
        r.mkdir()
    users.LAB_FILE.write_text(json.dumps({"backup_folders": [str(r) for r in roots]}), encoding="utf-8")
    cfg = {"save_folder": str(tmp_path / "data"), "records_folder": str(tmp_path / "records"), "file_prefix": "S1-T", "min_free_disk_gb": 0,
           "stack_id_folder": str(tmp_path / "ids"), "test_stack_id_folder": str(tmp_path / "test_ids"), "_path": str(tmp_path / "rig.yaml")}
    for n, mouse in ((350012, "AB_1"), (350013, "AB_2")):
        put(tmp_path / "data" / f"S1-T{n}_ch525.wid", os.urandom(300_000))
        put(tmp_path / "data" / f"S1-T{n}_ch525.wii", b"settings")
        put(tmp_path / "records" / "350" / f"S1-T{n}_stim.csv", b"time\n1\n")
        put(tmp_path / "ids" / "350" / f"{n}.json", json.dumps({"experimenter": "Zoe", "mouse": mouse}).encode())
    return cfg, tmp_path / "data", roots


def put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def run(what, cfg, choice=None, **how):
    job = Job(what, [cfg], choice or Choice(), **how)
    job.run()
    return job


def text(job):
    return "\n".join(line[2] for line in job.lines)


def test_stack_ids_as_they_are_typed():
    assert stack_ids("350012, 350020-350031") == [range(350012, 350013), range(350020, 350032)]
    assert stack_ids("5:7 9") == [range(5, 8), range(9, 10)] and stack_ids("5 - 7") == [range(5, 8)]
    for wrong in ("", "abc", "9-5", "12.5"):
        with pytest.raises(ValueError):
            stack_ids(wrong)


def test_backup_and_check(lab):
    cfg, data, roots = lab
    job = run("backup", cfg)
    assert job.result[0] == "ok" and job.part == 1 and job.over, text(job)
    for root in roots:
        for n, mouse in ((350012, "AB_1"), (350013, "AB_2")):
            copy, own = root / "Zoe" / mouse / f"S1-T{n}_ch525.wid", data / f"S1-T{n}_ch525.wid"
            assert copy.read_bytes() == own.read_bytes() and abs(copy.stat().st_mtime - own.stat().st_mtime) < 0.01
            assert sorted(p.name for p in copy.parent.iterdir()) == [f"S1-T{n}_ch525.wid", f"S1-T{n}_ch525.wii", f"S1-T{n}_stim.csv"]
    again = run("backup", cfg)
    assert again.result[0] == "ok" and "0 files copied" in again.result[1] and "12 there already" in again.result[1]
    for whole in (True, False):
        assert run("check", cfg, whole=whole).result == ("ok", "2 of 2 recordings completely in the backup")


def test_the_check_finds_what_is_wrong(lab):
    cfg, data, (a, b) = lab
    run("backup", cfg)
    wid = "S1-T350012_ch525.wid"
    good = a / "Zoe" / "AB_1" / wid
    changed = bytearray(good.read_bytes())
    changed[100_000] ^= 1  # not in the parts that a quick check reads
    times = good.stat()
    good.write_bytes(changed)
    os.utime(good, ns=(times.st_atime_ns, times.st_mtime_ns))
    assert run("check", cfg, whole=False).result[0] == "ok"
    job = run("check", cfg)
    assert job.result[0] == "error" and "other content" in text(job) and "1 of 2" in job.result[1]
    (b / "Zoe" / "AB_1" / wid).unlink()
    assert f"{wid}: missing in {b}" in text(run("check", cfg))
    put(b / "Zoe" / "AB_9" / wid, (data / wid).read_bytes())
    assert "wrong folder: Zoe/AB_9, not Zoe/AB_1" in text(run("check", cfg))
    put(b / "Zoe" / "AB_1" / wid, (data / wid).read_bytes())
    assert "2 times in the backup" in text(run("check", cfg))
    one = run("check", cfg, Choice(stacks=[range(350013, 350014)]))
    assert one.result == ("ok", "1 of 1 recording completely in the backup")


def test_files_that_are_gone_here_are_told(lab):
    cfg, data, (a, b) = lab
    run("backup", cfg)
    (data / "S1-T350012_ch525.wid").unlink()
    assert run("check", cfg).result[0] == "ok"  # two copies
    (b / "Zoe" / "AB_1" / "S1-T350012_ch525.wid").unlink()
    job = run("check", cfg, Choice(stacks=[range(350012, 350013)]))
    assert job.result[0] == "warning" and "single copy left" in text(job)


def test_nothing_is_written_over(lab):
    cfg, data, (a, b) = lab
    old = put(a / "Zoe" / "AB_1" / "S1-T350012_ch525.wid", b"something else")
    job = run("backup", cfg)
    assert job.result[0] == "error" and "not replaced" in text(job) and old.read_bytes() == b"something else"
    assert (b / "Zoe" / "AB_1" / "S1-T350012_ch525.wid").exists()  # the others are copied all the same
    before = {p: p.read_bytes() for p in data.iterdir()}
    assert before == {p: p.read_bytes() for p in data.iterdir()}


def test_a_damaged_copy_does_not_get_its_name(lab, monkeypatch):
    cfg, data, roots = lab
    monkeypatch.setattr(Job, "_checksum", lambda self, path: "wrong")
    job = run("backup", cfg)
    assert job.result[0] == "error" and "not the same" in text(job)
    assert not [p for r in roots for p in r.rglob("*") if p.is_file()]


def test_a_file_that_is_still_written_is_not_backed_up(lab, monkeypatch):
    cfg, data, roots = lab
    real = Job._bring

    def bring(self, file, stat, to, combined):
        if file.suffix == ".wid":
            with open(file, "ab") as f:
                f.write(b"more")
        return real(self, file, stat, to, combined)
    monkeypatch.setattr(Job, "_bring", bring)
    job = run("backup", cfg, whole=False)
    assert job.result[0] == "error" and "written to meanwhile" in text(job)
    assert not [p for r in roots for p in r.rglob("*.wid*")] and [p for p in roots[0].rglob("*.wii")]


def test_a_recording_comes_first(lab, monkeypatch):
    cfg, _, roots = lab
    recording = threading.Event()
    recording.set()
    monkeypatch.setattr(helpers, "recording", recording.is_set)
    job = Job("backup", [cfg], Choice()).start()
    until(lambda: job.waiting)
    time.sleep(0.3)
    assert not list(roots[0].iterdir()) and not job.over
    recording.clear()
    until(lambda: job.over)
    assert job.result[0] == "ok" and "Waiting" in text(job)
    recording.set()
    job = Job("check", [cfg], Choice()).start()
    until(lambda: job.waiting)
    job.stop()
    until(lambda: job.over)
    assert job.result[0] == "warning" and "Stopped" in job.result[1]


def until(what, seconds=30):
    end = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < end
        time.sleep(0.01)


def test_no_space_no_folder_no_server(lab, tmp_path, monkeypatch):
    cfg, _, roots = lab
    monkeypatch.setitem(cfg, "min_free_disk_gb", 1e9)
    job = run("backup", cfg)
    assert job.result[0] == "error" and "Not enough space" in job.result[1] and not list(roots[0].iterdir())
    users.LAB_FILE.write_text(json.dumps({"backup_folders": str(tmp_path / "away")}), encoding="utf-8")
    assert "cannot be reached" in run("backup", cfg).result[1] and not (tmp_path / "away").exists()
    users.LAB_FILE.write_text("{}", encoding="utf-8")
    assert "No backup folder" in run("check", cfg).result[1]
    users.LAB_FILE.write_text(json.dumps({"backup_folders": [str(roots[0])]}), encoding="utf-8")
    cfg["stack_id_folder"] = str(tmp_path / "no_ids")  # the mouse would not be known, and the files would go to the wrong place
    assert "stack IDs cannot be reached" in run("backup", cfg).result[1]


def test_a_dummy_is_no_backup(lab, tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "REPO_ROOT", tmp_path / "pyris")
    users.LAB_FILE.write_text("backup_folders: [data/dummy]", encoding="utf-8")
    job = run("backup", lab[0])
    assert job.result[0] == "ok" and any(level == "WARN" and "no real backup" in words for _, level, words in job.lines)
    assert (tmp_path / "pyris" / "data" / "dummy" / "Zoe" / "AB_1" / "S1-T350012_ch525.wid").exists()


def test_which_recordings_and_whose(lab, tmp_path):
    cfg, data, _ = lab
    old = time.time() - 3 * 86400
    for p in data.glob("S1-T350012*"):
        os.utime(p, (old, old))
    assert [r.stack for r in find([cfg], Choice(since=time.time() - 86400))] == [350013]
    put(data / "S1-T3500130_ch525.wid", b"x")  # another number that begins alike
    put(data / "S1-T350013_ch525.h5.partial", b"x")
    put(data / "S1-T350013_acq.json", json.dumps({"session": {"experimenter": "Ann", "mouse_id": "M"}}).encode())
    (r,) = find([cfg], Choice(stacks=[range(350013, 350014)]))
    assert len(r.files) == 4 and (r.user, r.mouse) == ("Zoe", "AB_2")  # what all computers can read counts first
    (tmp_path / "ids" / "350" / "350013.json").write_text("{}", encoding="utf-8")
    (r,) = find([cfg], Choice(stacks=[range(350013, 350014)]))
    assert (r.user, r.mouse) == ("Ann", "M")
    (r,) = find([cfg], Choice(stacks=[range(3500130, 3500131)]))
    assert r.place.as_posix() == "no_user/no_mouse_ID"
    r.user, r.mouse = "../..", "a/b:c"
    assert len(r.place.parts) == 2 and ".." not in r.place.parts


def test_combined_files_are_locked(lab, monkeypatch):
    cfg, data, (a, _) = lab
    h5 = put(data / "S1-T350012.h5", b"first")
    put(data / "S1-T350012_ch525.h5", b"compressed copy")
    with pytest.raises(ValueError):
        Job("backup", [cfg], Choice(), combined=True)
    job = run("backup", cfg)
    there = a / "Zoe" / "AB_1"
    assert not (there / "S1-T350012.h5").exists() and (there / "S1-T350012_ch525.h5").exists() and "not in use yet" in text(job)
    monkeypatch.setattr(backup, "COMBINED_IN_USE", True)
    assert "combined file S1-T350012.h5: missing" in text(run("check", cfg, combined=True))
    assert run("backup", cfg, combined=True).result[0] == "ok" and (there / "S1-T350012.h5").read_bytes() == b"first"
    h5.write_bytes(b"made again with more")
    os.utime(h5, (time.time() + 60, time.time() + 60))
    job = run("backup", cfg, combined=True)
    assert job.result[0] == "ok" and (there / "S1-T350012.h5").read_bytes() == b"made again with more" and "in place of an older one" in text(job)
    assert run("check", cfg, combined=True).result[0] == "ok"


def test_buttons_and_log_on_the_recordings_page(window, tmp_path):  # noqa: F811
    w, p = window, window.session.backup
    users.LAB_FILE.write_text(json.dumps({"backup_folders": [str(tmp_path / "nas")]}), encoding="utf-8")
    (tmp_path / "nas").mkdir()
    w.show_page("Recordings")
    put(tmp_path / "S1-T7_ch525.wid", b"images")
    put(tmp_path / "ids" / "0" / "7.json", b'{"experimenter": "Zoe", "mouse": "AB_1"}')
    w.pump(0.1)
    assert p.backup_btn.isVisible() and p.check_btn.isVisible() and not p.combined.isEnabled() and "Locked" in p.combined.toolTip()

    def press(button):
        button.click()
        assert not button.isEnabled() and p.status.busy()
        until(lambda: w.pump(0.05) or button.isEnabled(), 30)
        return p.log.toPlainText()
    assert "S1-T7_ch525.wid   AB_1" in press(p.backup_btn) and "1 file copied" in p.status.text()
    assert (tmp_path / "nas" / "Zoe" / "AB_1" / "S1-T7_ch525.wid").read_bytes() == b"images"
    assert "1 of 1 recording completely" in press(p.check_btn)
    p.which.setCurrentText("By stack ID")
    p.ids.setText("seven")
    p.check_btn.click()
    assert p.ids_error.isVisible() and p.check_btn.isEnabled()
    p.ids.setText("7")
    assert not p.ids_error.isVisible()
    assert "1 of 1" in press(p.check_btn)
    assert len(w.session._all_settings()) == len(w.windows)


def test_the_file_of_the_stack_id_says_the_mouse(window, tmp_path):  # noqa: F811
    e = window.engine
    e.session.update(mouse_id="AB_1", experimenter="Zoe")
    stack, _ = e._new_files(e.cfg, [{"suffix": "ch525", "camera": 0}])
    note = json.loads((tmp_path / "ids" / str(stack // 1000) / f"{stack}.json").read_text(encoding="utf-8"))
    assert note["mouse"] == "AB_1" and note["experimenter"] == "Zoe"


# ------------------------------------------------------------------ images that ended too early
def test_images_that_are_too_small_for_their_lvd(lab):
    cfg, data, (a, b) = lab
    for n, images in ((350012, 90_000), (350013, 20_000), (350014, 80_000)):
        put(data / f"S1-T{n}_ch525.bin", os.urandom(images))
        put(data / f"S1-T{n}.lvd", os.urandom(5_000))
        put(data.parent / "ids" / "350" / f"{n}.json", b'{"experimenter": "Zoe", "mouse": "AB_1"}')
    run("backup", cfg)
    job = run("check", cfg)
    assert job.result[0] == "error" and "1 recording with too few images" in job.result[1] and len(job.problems) == 1
    assert "S1-T350013   its .bin is only 4.0 times" in job.problems[0][2]
    assert run("check", cfg, Choice(stacks=[range(350012, 350013)])).result[0] == "ok"  # the other one was not chosen
    for root in (a, b):
        for n in (350012, 350014):  # all alike: so it was meant
            f = root / "Zoe" / "AB_1" / f"S1-T{n}_ch525.bin"
            f.write_bytes(f.read_bytes()[:10_000])
    assert not any("times as large" in line[2] for line in run("check", cfg).lines)


# ------------------------------------------------------------------ all computers of a setup
@pytest.fixture
def two(lab, tmp_path, monkeypatch):
    """The imaging computer and the auxiliary computer of a setup, each with files of 350012."""
    cfg, data, roots = lab
    for name, body in (("rig9-2p", {"rig": {"engine": "twophoton"}, "stack_id_folder": str(tmp_path / "ids"), "auxrec": {"rig9-2p-aux": "aux"}}),
                       ("rig9-2p-aux", {"rig": {"engine": "auxrec"}, "behaviour": {"cam9": "aux"}}), ("cam9", {"rig": {"engine": "behaviour"}}),
                       ("rig8-2p", {"rig": {"engine": "twophoton"}, "behaviour": {"cam9": "aux"}})):
        put(tmp_path / "rigs" / name / "rig.yaml", json.dumps(body).encode())
    monkeypatch.setattr(rigs, "RIG_FOLDER", tmp_path / "rigs")
    main = {**cfg, "_path": str(tmp_path / "rigs" / "rig9-2p" / "rig.yaml"), "auxrec": {"rig9-2p-aux": "aux"}}
    aux = {"save_folder": str(tmp_path / "data_aux"), "file_prefix": "S1-T", "min_free_disk_gb": 0, "behaviour": {"cam9": "aux"},
           "_path": str(tmp_path / "rigs" / "rig9-2p-aux" / "rig.yaml")}
    put(tmp_path / "data_aux" / "S1-T350012.lvd", b"signals")
    put(tmp_path / "data_aux" / "S1-T350012.ach", b"names")
    monkeypatch.setattr(backup_links, "TELL_S", 0.05)
    return main, aux, roots


def test_what_belongs_together(two):
    main, aux, _ = two
    assert streams.linked([main]) == ["cam9", "rig9-2p-aux"]
    assert streams.linked([aux]) == ["cam9", "rig9-2p"]  # not rig8-2p, which only shares the camera
    assert streams.linked([main, aux]) == ["cam9"]
    cam = {"_path": aux["_path"].replace("rig9-2p-aux", "cam9")}
    assert streams.linked([cam]) == ["rig8-2p", "rig9-2p", "rig9-2p-aux"]
    (r,) = find([aux], Choice())
    assert (r.user, r.mouse) == ("Zoe", "AB_1")  # from the folder with the stack IDs of its main program


@pytest.mark.parametrize("from_aux", (False, True))
def test_a_backup_from_any_computer(two, monkeypatch, from_aux):
    main, aux, (a, b) = two
    monkeypatch.setattr(backup_links, "SILENT_S", 1.0)
    here, there = (aux, main) if from_aux else (main, aux)
    job, other = backup_links.job("backup", [here], Choice(stacks=[range(350012, 350013)])).start(), backup_links.Listener()
    until(lambda: other.look([there]) or job.over)
    for root in (a, b):
        assert sorted(p.name for p in (root / "Zoe" / "AB_1").iterdir()) == ["S1-T350012.ach", "S1-T350012.lvd", "S1-T350012_ch525.wid",
                                                                            "S1-T350012_ch525.wii", "S1-T350012_stim.csv"]
        assert not (root / "Zoe" / "AB_2").exists()
    name = "rig9-2p" if from_aux else "rig9-2p-aux"
    assert f"{name}: 6 files copied" in job.result[1] or f"{name}: 4 files copied" in job.result[1], job.result
    assert "S1-T350012.lvd   AB_1" in text(job) and "cam9 has not answered" in text(job) and job.result[0] == "warning"
    done = other.job
    other.look([there])
    until(lambda: not other._thread.is_alive())
    assert other.job is done  # not again


def test_errors_of_the_other_computer_come_here(two, monkeypatch):
    main, aux, (a, _) = two
    monkeypatch.setattr(backup_links, "SILENT_S", 1.0)
    put(a / "Zoe" / "AB_1" / "S1-T350012.lvd", b"something else")
    job, other = backup_links.job("backup", [main], Choice()).start(), backup_links.Listener()
    until(lambda: other.look([aux]) or job.over)
    assert job.result[0] == "error" and len(job.problems) == 1 and job.problems[0][2].startswith("rig9-2p-aux: S1-T350012.lvd: the backup has")


def test_a_program_that_is_opened_later_or_records(two, monkeypatch):
    main, aux, (a, _) = two
    monkeypatch.setattr(backup_links, "SILENT_S", 0.2)
    job = backup_links.job("backup", [main], Choice()).start()
    until(lambda: job.over)
    assert "rig9-2p-aux has not answered" in text(job) and "No answer from cam9, rig9-2p-aux yet" in job.result[1]
    other = backup_links.Listener()
    monkeypatch.setattr(helpers, "recording", lambda: True)
    other.look([aux])
    assert other._thread is None
    monkeypatch.setattr(helpers, "recording", lambda: False)
    other.look([{**aux, "_simulate": True}])
    other._thread.join()
    assert other.job is None and not (a / "Zoe" / "AB_1" / "S1-T350012.lvd").exists()
    other.look([aux])
    other._thread.join()
    assert other.job.result[0] == "ok" and (a / "Zoe" / "AB_1" / "S1-T350012.lvd").read_bytes() == b"signals" and "rig9-2p (" in other.asked_by


def test_stop_counts_for_all(two, monkeypatch):
    main, aux, (a, _) = two
    job = backup_links.job("backup", [main], Choice()).start()
    until(lambda: job.own.over)
    job.stop()
    until(lambda: job.over)
    other = backup_links.Listener()
    other.look([aux])
    other._thread.join()
    assert other.job is None


def test_only_real_programs_ask_others(two, lab):
    main, aux, _ = two
    assert isinstance(backup_links.job("backup", [{**main, "_simulate": True}], Choice()), Job)
    assert isinstance(backup_links.job("backup", [lab[0]], Choice()), Job)
    users.LAB_FILE.write_text("backup_folders: ''", encoding="utf-8")
    job = backup_links.job("backup", [main], Choice()).start()
    until(lambda: job.over)
    assert job.result[0] == "error" and "No backup folder" in job.result[1]


# ------------------------------------------------------------------ the log
def test_dots_and_errors_at_the_end(window, tmp_path):  # noqa: F811
    w, p = window, window.session.backup
    nas = tmp_path / "nas"
    nas.mkdir()
    users.LAB_FILE.write_text(json.dumps({"backup_folders": [str(nas)]}), encoding="utf-8")
    put(tmp_path / "S1-T7_ch525.wid", b"images")
    put(tmp_path / "S1-T8_ch525.wid", b"images")
    put(tmp_path / "ids" / "0" / "7.json", b'{"experimenter": "Zoe", "mouse": "AB_1"}')
    put(tmp_path / "ids" / "0" / "8.json", b'{"experimenter": "Zoe", "mouse": "AB_1"}')
    put(nas / "Zoe" / "AB_1" / "S1-T7_ch525.wid", b"other")
    w.show_page("Recordings")
    p.backup_btn.click()
    until(lambda: w.pump(0.05) or p.backup_btn.isEnabled())
    doc, lines = p.log.document(), p.log.toPlainText().splitlines()
    dots = [p.log.dot(doc.findBlockByNumber(i)) for i in range(doc.blockCount())]
    assert "Errors once more:" in lines[-2] and "S1-T7_ch525.wid" in lines[-1] and dots[-1] == "error" and dots[-2] == ""
    assert dots[next(i for i, line in enumerate(lines) if "S1-T8_ch525.wid   AB_1" in line)] == "ok"
    seen = p.log.viewport().grab().toImage()
    assert any(seen.pixelColor(x, y).name() == COLOR["error"].lower() for x in range(seen.width()) for y in range(seen.height()))
