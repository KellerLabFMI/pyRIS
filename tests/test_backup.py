"""Backup of recordings and its check (engine/backup.py), and its panel on the page Recordings. The backup folders are folders of the test."""

import json
import os
import threading
import time

import pytest
from test_acquire_layout import window  # noqa: F401

from labstyle import COLOR
from pyris import rigs
from pyris.engine import backup, backup_links, calliopy_backup, checksums, data_paths, helpers, lab_config, streams, users
from pyris.engine.backup import Choice, Job, find, stack_ids
from pyris.engine.linked import Place


@pytest.fixture
def lab(tmp_path):
    """Two recordings of 350012 and 350013 with the notes of their stack IDs, and two backup folders."""
    roots = [tmp_path / "nas1", tmp_path / "nas2"]
    for r in roots:
        r.mkdir()
    users.LAB_FILE.write_text(json.dumps({"storage_path": [str(r) for r in roots]}), encoding="utf-8")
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
    users.LAB_FILE.write_text(json.dumps({"storage_path": str(tmp_path / "away")}), encoding="utf-8")
    assert "cannot be reached" in run("backup", cfg).result[1] and not (tmp_path / "away").exists()
    users.LAB_FILE.write_text("{}", encoding="utf-8")
    assert "No storage path" in run("check", cfg).result[1] and "Nothing was copied" in run("backup", cfg).result[1]
    users.LAB_FILE.write_text(json.dumps({"storage_path": [str(roots[0])]}), encoding="utf-8")
    cfg["stack_id_folder"] = str(tmp_path / "no_ids")  # the mouse would not be known, and the files would go to the wrong place
    assert "stack IDs cannot be reached" in run("backup", cfg).result[1]


def test_the_storage_path_of_this_computer_and_of_lab_config(lab, tmp_path):
    cfg, data, (a, b) = lab
    users.LAB_FILE.write_text("{}", encoding="utf-8")
    assert backup.folders() == []
    for wrong in ("backup", str(tmp_path / "away"), str(data), str(put(data / "sub" / "x", b"").parent)):
        with pytest.raises(ValueError):
            backup.choose_storage(wrong, [cfg])
    backup.choose_storage(a, [cfg])
    assert backup.folders() == [a] and run("backup", cfg).result[0] == "ok" and (a / "Zoe" / "AB_1" / "S1-T350012_ch525.wid").exists()
    users.LAB_FILE.write_text(json.dumps({"storage_path": str(b)}), encoding="utf-8")
    assert backup.folders() == [b]  # Lab-Config comes first
    users.LAB_FILE.write_text("storage_path: data/backup", encoding="utf-8")
    assert "whole path" in run("backup", cfg).result[1]


def test_which_recordings_and_whose(lab, tmp_path):
    cfg, data, _ = lab
    old = time.time() - 3 * 86400
    for p in data.glob("S1-T350012*"):
        os.utime(p, (old, old))
    assert [r.stack for r in find([cfg], Choice(since=time.time() - 86400))] == [350013]
    put(data / "S1-T3500130_ch525.wid", b"x")  # another number that begins alike
    put(data / "S1-T350013_ch525.h5.partial", b"x")
    put(data / "S1-T350013_acq.json", json.dumps({"session": {"experimenter": "Ann", "subject_id": "M"}}).encode())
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
    one = put(data / "S1-T350012.h5", b"first")
    put(data / "S1-T350012_ch525.h5", b"compressed copy")
    put(data / "S1-T350012.h5.partial", b"being made")
    with pytest.raises(ValueError):
        Job("backup", [cfg], Choice(), combined=True)
    job = run("backup", cfg)
    there = a / "Zoe" / "AB_1"
    assert not (there / "S1-T350012.h5").exists() and (there / "S1-T350012_ch525.h5").exists() and "not in use yet" in text(job)
    monkeypatch.setattr(backup, "COMBINED_IN_USE", True)
    assert "combined file S1-T350012.h5: missing" in text(run("check", cfg, combined=True))
    assert run("backup", cfg, combined=True).result[0] == "ok" and (there / "S1-T350012.h5").read_bytes() == b"first"
    one.write_bytes(b"made again with more")
    os.utime(one, (time.time() + 60, time.time() + 60))
    job = run("backup", cfg, combined=True)
    assert job.result[0] == "ok" and (there / "S1-T350012.h5").read_bytes() == b"made again with more" and "in place of an older one" in text(job)
    assert run("check", cfg, combined=True).result[0] == "ok"
    assert not list(a.rglob("*.partial"))


def test_a_nwb_is_always_copied_also_when_it_is_all_that_is_left(lab):
    cfg, data, roots = lab
    a, there = roots[0], [root / "Zoe" / "AB_1" for root in roots]
    log = put(data / "S1-T350012_check.log", b"1 all the same\n")
    nwb = put(data / "S1-T350012.nwb", b"first")
    put(data / "S1-T350012.nwb.partial", b"being made")
    assert run("backup", cfg).result[0] == "ok" and all((t / "S1-T350012.nwb").read_bytes() == b"first" and (t / "S1-T350012_ch525.wid").exists() for t in there)
    nwb.write_bytes(b"made again with more")
    log.write_bytes(b"1 all the same\n2 all the same\n")
    os.utime(nwb, (time.time() + 60, time.time() + 60))
    assert run("backup", cfg).result[0] == "ok" and (there[0] / "S1-T350012.nwb").read_bytes() == b"made again with more"
    assert (there[0] / "S1-T350012_check.log").read_bytes() == log.read_bytes() and not list(a.rglob("*.partial"))
    for e in list(data.iterdir()):  # as the button of the data viewer does
        if e.name.startswith("S1-T350012_ch"):
            e.unlink()
    job = run("check", cfg, Choice(stacks=[range(350012, 350013)]))
    assert job.result[0] == "ok" and "but its .nwb is, and it is in the backup" in text(job), text(job)
    for bad in (nwb, log):  # what is worse than the copy never takes its place
        before = (there[0] / bad.name).read_bytes()
        bad.write_bytes(b"short" if bad is nwb else b"another log that is longer than the one in the backup")
        os.utime(bad, (time.time() + 120, time.time() + 120))
        assert run("backup", cfg).result[0] == "error" and (there[0] / bad.name).read_bytes() == before
        bad.write_bytes(before)
    for t in there:
        (t / "S1-T350012.nwb").unlink()
    assert "combined file S1-T350012.nwb: missing" in text(run("check", cfg))
    assert run("backup", cfg).result[0] == "ok" and all((t / "S1-T350012.nwb").exists() for t in there)


def test_recordings_with_an_older_prefix_are_not_passed_over(lab):
    cfg, data, (a, _) = lab
    for name in ("Keller-T350013_ch525.wid", "M350012_ch525.wid", "snapshot-20261227_1200.png", "aux_20261225_043100.lvd", "notes.txt", "x_350012.txt"):
        put(data / name, name.encode())
    cfg["file_prefix"] = "Lab-2-R"
    put(data / "Lab-2-R350012_ch525.wid", b"new")
    job = run("backup", cfg)
    assert job.result[0] == "ok" and set(job.done) == {"S1-T350012", "S1-T350013", "Keller-T350013", "M350012", "Lab-2-R350012"}, text(job)
    assert (a / "Zoe" / "AB_1" / "S1-T350012_ch525.wid").exists() and (a / "Zoe" / "AB_2" / "Keller-T350013_ch525.wid").exists()
    names = {p.name for p in a.rglob("*") if p.is_file()}
    assert not names & {"snapshot-20261227_1200.png", "aux_20261225_043100.lvd", "notes.txt", "x_350012.txt"}
    assert run("check", cfg).result[0] == "ok"


def test_a_recording_that_is_left_out_is_not_noted_as_backed_up(lab):
    cfg, data, _ = lab
    put(data / "S1-T350099.h5", b"all of it")
    job = run("backup", cfg)
    assert "S1-T350099" not in job.done and "S1-T350012" in job.done


def test_buttons_and_log_on_the_page_recordings(window, tmp_path):  # noqa: F811
    w, p = window, window.backup
    users.LAB_FILE.write_text(json.dumps({"storage_path": [str(tmp_path / "nas")]}), encoding="utf-8")
    (tmp_path / "nas").mkdir()
    p.by.setCurrentIndex(p.by.findData("pyris"))
    w.show_page("Recordings")
    put(tmp_path / "S1-T7_ch525.wid", b"images")
    put(tmp_path / "ids" / "0" / "7.json", b'{"experimenter": "Zoe", "mouse": "AB_1"}')
    w.pump(0.1)
    assert p.backup_btn.isVisible() and p.check_btn.isVisible() and not p.combined.isEnabled() and "Locked" in p.combined.toolTip()

    def press(button):
        button.click()
        assert p.job.over or not button.isEnabled() and p.status.busy()  # so small a backup may be done at once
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


def test_the_file_of_the_stack_id_says_the_mouse(window, tmp_path):  # noqa: F811
    e = window.engine
    e.session.update(subject_id="AB_1", experimenter="Zoe")
    stack, _ = e._new_files(e.cfg, [{"suffix": "ch525", "camera": 0}])
    note = json.loads((tmp_path / "ids" / str(stack // 1000) / f"{stack}.json").read_text(encoding="utf-8"))
    assert note["mouse"] == "AB_1" and note["experimenter"] == "Zoe"


# ------------------------------------------------------------------ images that ended too early
@pytest.mark.parametrize("own", ("", "raw"))
def test_images_that_are_too_small_for_their_lvd(lab, own):
    cfg, data, (a, b) = lab
    for n, images in ((350012, 90_000), (350013, 20_000), (350014, 80_000)):
        put(data / f"S1-T{n}_ch525.{own or 'bin'}", os.urandom(images))
        put(data / f"S1-T{n}.{own or 'lvd'}", os.urandom(5_000))
        if own:  # an ending of the setup: the settings files say it
            put(data / f"S1-T{n}_ch525.ini", b'pyris.raw_ending="raw"')
            put(data / f"S1-T{n}.ach", b'pyris.raw_ending = "raw"')
        put(data.parent / "ids" / "350" / f"{n}.json", b'{"experimenter": "Zoe", "mouse": "AB_1"}')
    run("backup", cfg)
    job = run("check", cfg)
    assert job.result[0] == "error" and "1 recording with too few images" in job.result[1] and len(job.problems) == 1
    assert "S1-T350013   its .bin is only 4.0 times" in job.problems[0][2]
    assert run("check", cfg, Choice(stacks=[range(350012, 350013)])).result[0] == "ok"  # the other one was not chosen
    for root in (a, b):
        for n in (350012, 350014):  # all alike: so it was meant
            f = root / "Zoe" / "AB_1" / f"S1-T{n}_ch525.{own or 'bin'}"
            f.write_bytes(f.read_bytes()[:10_000])
    assert not any("times as large" in line[2] for line in run("check", cfg).lines)


@pytest.mark.parametrize("choice, kinds", ((None, {"blake3"}), ("sha256", {"sha256"}), ("both", {"blake3", "sha256"})))
def test_whole_files_are_compared_by_the_checksum_of_the_user(lab, monkeypatch, choice, kinds):
    cfg, data, (a, _) = lab
    cfg["_profile"] = "Zoe/rig"
    if choice:
        users.save("Zoe", None, users.folder(cfg["_path"]), choice)
    used, new = set(), checksums.new
    monkeypatch.setattr(checksums, "new", lambda kind: used.add(kind) or new(kind))
    assert run("backup", cfg).result[0] == "ok" and used == kinds
    copy = a / "Zoe" / "AB_1" / "S1-T350012_ch525.wid"
    stat = copy.stat()
    data = bytearray(copy.read_bytes())
    data[1000] ^= 1  # one bit
    copy.write_bytes(data)
    os.utime(copy, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert "other content, by the checksum" in text(run("check", cfg))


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


def test_without_a_storage_path_of_the_lab_they_meet_in_the_folder_of_the_main(two, monkeypatch, tmp_path):
    main, aux, (a, _) = two
    users.LAB_FILE.write_text("{}", encoding="utf-8")
    backup.choose_storage(a, [main])  # only known on this computer
    monkeypatch.setattr(backup_links.shared, "of", lambda cfg: backup_links.shared.Place("rig9-2p", "", str(tmp_path / "shared"), own=cfg["_path"] == main["_path"]))
    monkeypatch.setattr(backup_links, "SILENT_S", 1.0)
    job, other = backup_links.job("backup", [main], Choice()).start(), backup_links.Listener()
    until(lambda: other.look([aux]) or job.over)
    assert "S1-T350012.lvd   AB_1" in text(job) and (a / "Zoe" / "AB_1" / "S1-T350012.lvd").exists() and not (a / backup.BOX).exists()
    assert list((tmp_path / "shared").rglob(backup.BOX))
    monkeypatch.setattr(backup_links.shared, "of", lambda cfg: None)
    job = backup_links.job("backup", [main], Choice()).start()
    until(lambda: job.over)
    assert "Not asked, without a folder that all of them reach" in text(job)


def test_the_other_computer_does_not_go_round_calliopy(two, monkeypatch):
    main, aux, (a, _) = two
    monkeypatch.setattr(backup_links, "SILENT_S", 1.0)
    job, other = backup_links.job("backup", [main], Choice()).start(), backup_links.Listener()
    monkeypatch.setattr(calliopy_backup, "enforced", lambda: True)  # its Lab-Config is newer
    until(lambda: other.look([aux]) or job.over)
    assert other.job is None and "enforce_calliopy" in text(job) and job.result[0] == "error" and not list(a.rglob("*.lvd"))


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
    users.LAB_FILE.write_text("storage_path: ''", encoding="utf-8")
    job = backup_links.job("backup", [main], Choice()).start()
    until(lambda: job.over)
    assert job.result[0] == "error" and "No storage path" in job.result[1]


# ------------------------------------------------------------------ the log
def test_dots_and_errors_at_the_end(window, tmp_path):  # noqa: F811
    w, p = window, window.backup
    nas = tmp_path / "nas"
    nas.mkdir()
    users.LAB_FILE.write_text(json.dumps({"storage_path": [str(nas)]}), encoding="utf-8")
    put(tmp_path / "S1-T7_ch525.wid", b"images")
    put(tmp_path / "S1-T8_ch525.wid", b"images")
    put(tmp_path / "ids" / "0" / "7.json", b'{"experimenter": "Zoe", "mouse": "AB_1"}')
    put(tmp_path / "ids" / "0" / "8.json", b'{"experimenter": "Zoe", "mouse": "AB_1"}')
    put(nas / "Zoe" / "AB_1" / "S1-T7_ch525.wid", b"other")
    p.by.setCurrentIndex(p.by.findData("pyris"))
    w.show_page("Recordings")
    p.backup_btn.click()
    until(lambda: w.pump(0.05) or p.backup_btn.isEnabled())
    doc, lines = p.log.document(), p.log.toPlainText().splitlines()
    dots = [p.log.dot(doc.findBlockByNumber(i)) for i in range(doc.blockCount())]
    assert "Errors once more:" in lines[-2] and "S1-T7_ch525.wid" in lines[-1] and dots[-1] == "error" and dots[-2] == ""
    assert dots[next(i for i, line in enumerate(lines) if "S1-T8_ch525.wid   AB_1" in line)] == "ok"
    seen = p.log.viewport().grab().toImage()
    assert any(seen.pixelColor(x, y).name() == COLOR["error"].lower() for x in range(seen.width()) for y in range(seen.height()))
    users.LAB_FILE.write_text("storage_path: ''", encoding="utf-8")  # else closing the window asks about the one that failed


# ------------------------------------------------------------------ a mouse of somebody else
def test_the_mouse_of_another_user(lab):
    cfg, data, (a, b) = lab
    (a / "Kim" / "ab_1").mkdir(parents=True)  # as somebody else has written it
    (a / "Kim" / "AB_2").mkdir()
    (b / "Lou" / "AB_2").mkdir(parents=True)
    job = run("backup", cfg)
    for root in (a, b):
        assert (root / "Kim" / "ab_1" / "S1-T350012_ch525.wid").exists() and not (root / "Zoe" / "AB_1").exists()
        assert (root / "Zoe" / "AB_2" / "S1-T350013_ch525.wid").exists()  # nobody knows whose it is
    assert "AB_1 is a subject of Kim" in text(job) and "under Kim, Lou, but not under Zoe" in text(job) and job.result[0] == "ok"
    assert run("check", cfg).result[0] == "ok"


# ------------------------------------------------------------------ Calliopy
FAKE = """
import json, pathlib, time
def _do(what, data_paths, stacks, destinations, *, files, exp_log, who, whole, log, progress):
    print("not for pyRIS")
    if not destinations:
        log("OK", "Calliopy knows where to")
        return {n: True for n in stacks}
    here = [f["path"] for e in json.loads(pathlib.Path(data_paths).read_text())["programs"] if e["here"] for f in e["folders"]]
    (pathlib.Path(destinations[0]) / "asked.json").write_text(json.dumps([what, stacks, destinations, exp_log, {str(k): list(v) for k, v in who.items()}, whole, here, {str(k): v for k, v in files.items()}]))
    log("OK", "one is there")
    progress(0.5)
    if 9 in stacks:
        raise RuntimeError("the server is full")
    if 8 in stacks:
        for i in range(400):
            (pathlib.Path(destinations[0]) / "alive").write_text(str(i))
            time.sleep(0.02)
    if 350013 in stacks:
        log("WARN", "350013 is not in the ExpLog")
    return {n: n != 350013 for n in stacks}
def primary_backup(*a, **k): return _do("backup", *a, **k)
def check_backup(*a, **k): return _do("check", *a, **k)
"""


@pytest.fixture
def calliopy(lab, tmp_path, monkeypatch):
    """A Calliopy that writes down what it is asked, and an ExpLog that is only a word."""
    cfg, data, roots = lab
    put(tmp_path / "python" / "calliopy" / "__init__.py", b"")
    put(tmp_path / "python" / "calliopy" / "backup.py", FAKE.encode())
    put(tmp_path / "python" / "calliopy_config.py", b"def connect(): return 'the ExpLog'\n")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "python"))
    monkeypatch.setenv("LAB_CONFIG", str(tmp_path / "lab-config"))
    rig = tmp_path / "rigs" / "rig9-wf" / "rig.yaml"
    put(rig, b'{"rig": {"engine": "widefield"}}')
    monkeypatch.setattr(rigs, "RIG_FOLDER", tmp_path / "rigs")
    return {**cfg, "_path": str(rig), "rig": {"engine": "widefield"}}, data, roots


def call(by, what, cfg, choice=None, **how):
    job = calliopy_backup.make(by, what, [cfg], choice or Choice(), **how)
    job.run()
    return job


def test_calliopy_is_the_usual_way(calliopy):
    cfg, data, (a, b) = calliopy
    put(data.parent / "records" / "350" / "S1-T350012_estim.csv", b"pulses")
    assert calliopy_backup.usual() == "explog" and calliopy_backup.missing("explog") == "" and calliopy_backup.missing("calliopy") == ""
    job = call("explog", "backup", cfg)
    what, stacks, to, log, who, whole, here, files = json.loads((a / "asked.json").read_text())
    assert (what, stacks, to, log, who, whole) == ("backup", [350012, 350013], [str(a), str(b)], "the ExpLog", {}, True) and str(data) in here, text(job)
    assert [os.path.basename(f) for f in files["350012"]] == ["S1-T350012_ch525.wid", "S1-T350012_ch525.wii", "S1-T350012_estim.csv", "S1-T350012_stim.csv"]
    assert ("OK", "one is there") in [line[1:] for line in job.lines] and job.done == ["S1-T350012"] and job.part == 1
    assert job.result == ("warning", "1 of 2 recordings completely in the backup") and "S1-T350013" in job.lines[-1][2]
    job = call("calliopy", "check", cfg, Choice(stacks=[range(350012, 350013)]), whole=False)
    asked = json.loads((a / "asked.json").read_text())
    assert asked[:2] == ["check", [350012]] and asked[3:6] == [None, {"350012": ["Zoe", "AB_1"]}, False] and job.result[0] == "ok"


def test_calliopy_needs_no_storage_path(calliopy):
    users.LAB_FILE.write_text("enforce_calliopy: true", encoding="utf-8")
    job = call("explog", "backup", calliopy[0])
    assert job.result[0] == "ok" and "Calliopy knows where to" in text(job) and len(job.done) == 2, text(job)


def test_calliopy_that_fails_or_is_not_there(calliopy, tmp_path, monkeypatch):
    cfg, data, (a, _) = calliopy
    put(data / "S1-T9_ch525.wid", b"images")
    job = call("explog", "backup", cfg, Choice(stacks=[range(9, 10)]))
    assert job.result[0] == "error" and "the server is full" in job.result[1] and not job.done
    assert "simulated" in call("explog", "backup", {**cfg, "_simulate": True}).result[1]
    (tmp_path / "python" / "calliopy_config.py").unlink()
    assert "where the ExpLog is" in calliopy_backup.missing("explog") and not calliopy_backup.missing("calliopy")
    (tmp_path / "python" / "calliopy" / "backup.py").unlink()
    (a / "asked.json").unlink()
    job = call("explog", "backup", cfg)
    assert job.result[0] == "error" and "no primary_backup" in job.result[1] and not (a / "asked.json").exists() and not (a / "Zoe").exists()


def test_calliopy_stands_still_while_something_is_recorded(calliopy, monkeypatch):
    cfg, data, (a, _) = calliopy
    put(data / "S1-T8_ch525.wid", b"images")
    records = []
    monkeypatch.setattr(helpers, "recording", lambda: bool(records))
    job = calliopy_backup.make("calliopy", "backup", [cfg], Choice(stacks=[range(8, 9)])).start()
    until(lambda: (a / "alive").exists())
    records.append(1)
    until(lambda: job.waiting)
    time.sleep(0.1)
    at = (a / "alive").read_text()
    time.sleep(0.5)
    assert (a / "alive").read_text() == at
    records.clear()
    until(lambda: (a / "alive").read_text() not in ("", at))
    job.stop()
    until(lambda: job.over)
    assert job.result == ("warning", "Stopped before the end")
    time.sleep(0.2)
    at = (a / "alive").read_text()
    time.sleep(0.3)
    assert (a / "alive").read_text() == at  # the process has ended


def test_the_way_is_asked_of_the_others_too(two):
    main, _, _ = two
    both = backup_links.job("backup", [main], Choice(), by="explog")
    assert both._asks["by"] == "explog" and isinstance(both.own, calliopy_backup.CalliopyJob)


# ------------------------------------------------------------------ where the data are
def test_the_list_of_all_folders(two):
    main, aux, _ = two
    main = {**main, "rig": {"engine": "twophoton"}, "save_folders": {"eeg": main["save_folder"] + "_eeg"}}
    far = [Place("PC2", "rig9-2p-aux", "D:/data", "", False)]
    assert data_paths.write(data_paths.entries([main], far)) and not data_paths.write(data_paths.entries([main], far))
    own, other = data_paths.read()
    assert (own["setup"], own["role"], own["here"], own["records"]) == ("rig9-2p", "Main", True, "two-photon images")
    assert [f["holds"] for f in own["folders"]] == ["recordings", "eeg", "details"] and own["stack_id_folders"] == [main["stack_id_folder"]]
    assert (other["setup"], other["role"], other["here"], other["records"]) == ("rig9-2p-aux", "Listener", False, "auxiliary channels")
    assert other["folders"] == [{"path": "", "holds": "recordings", "path_there": "D:/data"}]
    data_paths.write(data_paths.entries([aux]))  # another program of this computer: the others stay
    assert len(data_paths.read()) == 3
    teller = data_paths.Teller()
    teller.look([{**main, "_simulate": True, "save_folder": "elsewhere"}])
    assert teller._thread is None


def test_the_template_of_lab_config_names_every_entry_of_the_backup(tmp_path, monkeypatch):
    monkeypatch.setenv("LAB_CONFIG", str(tmp_path / "lab"))
    assert lab_config.missing()
    before = backup.lab_settings()
    lab_config.make()
    assert backup.lab_settings() == before  # only examples
    words = (tmp_path / "lab/pyris/rigs/lab.yaml").read_text(encoding="utf-8")
    assert all(f"# {entry}:" in words for entry in ("enforce_calliopy", "storage_path", "backup_by", "explog", "calliopy_python"))


def test_what_is_not_backed_up_yet(lab):
    cfg, data, _ = lab
    assert backup.not_done([cfg]) == [350012, 350013] and backup.not_done([{**cfg, "_simulate": True}]) == []
    run("check", cfg)
    assert len(backup.not_done([cfg])) == 2
    job = run("backup", cfg, Choice(stacks=[range(350012, 350013)]))
    assert job.result[0] == "ok", text(job)
    assert backup.not_done([cfg]) == [350013]
    later = time.time() + 60
    os.utime(data / "S1-T350012_ch525.wid", (later, later))
    assert backup.not_done([cfg]) == [350012, 350013]
    old = time.time() - 8 * 86400
    for f in [*data.iterdir(), *(data.parent / "records" / "350").iterdir()]:
        os.utime(f, (old, old))
    assert backup.not_done([cfg]) == []


def test_a_clock_behind_that_of_the_files_does_not_ask_again(lab, monkeypatch):
    """The clock of Windows goes in steps of 16 ms, and that of a file server may go ahead."""
    cfg, *_ = lab

    class Late:
        time = staticmethod(lambda: time.time() - 5)

        def __getattr__(self, name):
            return getattr(time, name)
    monkeypatch.setattr(backup, "time", Late())
    assert run("backup", cfg).result[0] == "ok" and backup.not_done([cfg]) == []


NO_FUNCTIONS = "This Calliopy has no primary_backup"


@pytest.fixture
def page(window, tmp_path, tmp_path_factory, monkeypatch):  # noqa: F811
    """page(why Calliopy cannot be used, whether Lab-Config has a storage path, its other settings) -> window, panel, the storage path. One recording is there."""
    nas = tmp_path_factory.mktemp("nas")  # not in the save folder, which is tmp_path
    put(tmp_path / "S1-T7_ch525.wid", b"images")
    put(tmp_path / "ids" / "0" / "7.json", b'{"experimenter": "Zoe", "mouse": "AB_1"}')

    def look(why):
        time.sleep(0.3)  # it starts a process
        return why

    def make(why, storage=True, **lab):
        users.LAB_FILE.write_text(json.dumps({**lab, **({"storage_path": str(nas)} if storage else {})}), encoding="utf-8")
        monkeypatch.setattr(calliopy_backup, "missing", lambda by: look(why))
        window.backup._fill()
        window.show_page("Recordings")
        return window, window.backup, nas
    return make


def ended(w, p):
    until(lambda: w.pump(0.05) or not (p.running() or p._timer.isActive() or p._looking), 30)
    w.pump(0.3)


def test_without_the_functions_of_calliopy_pyris_does_it_itself(page):
    w, p, nas = page(NO_FUNCTIONS)
    went_on = []
    p.back_up([7], lambda: went_on.append(True))  # as before closing: it is not known yet whether Calliopy is there
    assert p.running() and not p.backup_btn.isEnabled()
    ended(w, p)
    assert (nas / "Zoe" / "AB_1" / "S1-T7_ch525.wid").exists() and went_on and "pyRIS makes the backup itself" in p.way.text()
    assert f"{NO_FUNCTIONS}. pyRIS makes the backup itself" in p.log.toPlainText()
    assert p.by.currentData() == "explog" and w.cfg["display"].get("backup_by") != "pyris"  # Calliopy, as soon as it can
    p.check_btn.click()
    ended(w, p)
    assert "1 of 1 recording completely" in p.log.toPlainText()


def test_with_the_functions_of_calliopy_it_is_used_by_itself(page, monkeypatch):
    w, p, nas = page("")
    asked = []
    monkeypatch.setattr(backup_links, "job", lambda *a, by, **k: asked.append(by) or Job("backup", w.all_settings(), Choice(stacks=[range(7, 8)])))
    p.backup_btn.click()
    ended(w, p)
    assert asked == ["explog"] and not p.way.isVisible()


def test_calliopy_that_is_enforced_is_never_replaced(page):
    w, p, nas = page(NO_FUNCTIONS, enforce_calliopy=True)
    ended(w, p)
    assert [p.by.itemData(i) for i in range(p.by.count())] == ["explog", "calliopy"]
    assert "configured correctly" in p.way.text() and "enforce_calliopy" in p.way.text() and NO_FUNCTIONS in p.way.text()
    with pytest.raises(ValueError):
        calliopy_backup.make("pyris", "backup", [w.cfg], Choice())
    assert not p.can_back_up()  # so closing does not ask for what cannot be done
    users.LAB_FILE.write_text(json.dumps({"enforce_calliopy": False, "backup_by": "pyris"}), encoding="utf-8")
    assert not calliopy_backup.enforced() and calliopy_backup.usual() == "pyris"
    users.LAB_FILE.write_text(json.dumps({"enforce_calliopy": True, "backup_by": "pyris"}), encoding="utf-8")
    assert calliopy_backup.enforced() and calliopy_backup.usual() == "explog"


def test_calliopy_that_only_lacks_the_explog_is_not_replaced(page):
    w, p, _ = page(calliopy_backup.NO_EXPLOG)
    ended(w, p)
    assert "Calliopy without ExpLog" in p.way.text() and p.way_now() == "explog"


@pytest.mark.parametrize("what", ("backup", "check"))
def test_the_user_is_asked_to_check_an_enforced_calliopy(page, monkeypatch, what):
    from PySide6 import QtWidgets
    w, p, nas = page(NO_FUNCTIONS, enforce_calliopy=True)
    asked, made, answers = [], [], ["Check again", "Cancel", "Check again"]

    def press(box):
        asked.append(f"{box.text()} {box.informativeText()}")
        answer = answers.pop(0)
        if not answers:
            monkeypatch.setattr(calliopy_backup, "missing", lambda by: "")  # the user has corrected it
        monkeypatch.setattr(QtWidgets.QMessageBox, "clickedButton", lambda self: next(b for b in self.buttons() if b.text() == answer))
        return 0
    monkeypatch.setattr(QtWidgets.QMessageBox, "exec", press)
    monkeypatch.setattr(backup_links, "job", lambda what, *a, by, **k: made.append((what, by)) or Job("check", w.all_settings(), Choice(stacks=[range(7, 8)])))
    ended(w, p)
    button = p.backup_btn if what == "backup" else p.check_btn
    button.click()
    ended(w, p)
    assert len(asked) == 2 and all(NO_FUNCTIONS in t and "configured correctly" in t and "calliopy_python" in t for t in asked)
    assert not made and "Nothing was" in p.status.text() and button.isEnabled() and not list(nas.iterdir())
    button.click()
    ended(w, p)
    assert len(asked) == 3 and made == [(what, "explog")] and not p.way.isVisible()
    p._found["explog"] = NO_FUNCTIONS  # else closing the window asks about the recording


@pytest.mark.parametrize("enforced", (False, True))
def test_both_buttons_call_calliopy_and_show_its_log(window, calliopy, tmp_path, monkeypatch, enforced):  # noqa: F811
    """Without a stand-in for anything of pyRIS: the panel finds Calliopy, calls it in its process and shows what it logs."""
    w, p, (a, _) = window, window.backup, calliopy[2]
    lab = json.loads(users.LAB_FILE.read_text(encoding="utf-8"))
    users.LAB_FILE.write_text(json.dumps({**lab, "enforce_calliopy": enforced}), encoding="utf-8")
    put(tmp_path / "S1-T7_ch525.wid", b"images")
    p._fill()
    w.show_page("Recordings")
    monkeypatch.setitem(w.cfg, "_path", calliopy[0]["_path"])  # the settings of a setup, so that its folders are in the list for Calliopy
    monkeypatch.setattr(p, "can_back_up", lambda: False)  # else closing the window asks about the recording
    for button, what in ((p.backup_btn, "backup"), (p.check_btn, "check")):
        ended(w, p)
        button.click()
        ended(w, p)
        assert "one is there" in p.log.toPlainText(), (p.way.text(), p.log.toPlainText())
        assert json.loads((a / "asked.json").read_text())[0] == what and "one is there" in p.log.toPlainText(), p.log.toPlainText()
        assert not (a / "Zoe").exists() and "pyRIS makes" not in p.log.toPlainText()


def test_the_buttons_are_on_the_recordings_page_of_every_window(window):  # noqa: F811
    w = window
    w.show_page("Recordings")
    w.pump(0.2)
    assert w.pages.currentWidget().isAncestorOf(w.backup) and w.backup.log.isVisible() and w.session.table.isVisible()
    assert "Backup" not in w.PAGES
    w.backup.paths_btn.click()
    w.pump(0.1)
    assert w.backup.paths.isVisible()
    w.backup.paths.close()


@pytest.mark.parametrize("answer", ("Cancel", "Choose folder…"))
def test_without_a_storage_path_it_asks_for_one(page, monkeypatch, answer):
    from PySide6 import QtWidgets
    w, p, nas = page(NO_FUNCTIONS, storage=False)
    asked = []

    def press(box):
        asked.append(box.text())
        monkeypatch.setattr(QtWidgets.QMessageBox, "clickedButton", lambda self: next(b for b in self.buttons() if b.text() == answer))
        return 0
    monkeypatch.setattr(QtWidgets.QMessageBox, "exec", press)
    monkeypatch.setattr(QtWidgets.QFileDialog, "getExistingDirectory", lambda *a: str(nas))
    ended(w, p)
    assert not p.can_back_up()
    p.backup_btn.click()
    ended(w, p)
    assert len(asked) == 1 and "No storage path" in asked[0]
    if answer == "Cancel":
        assert "Nothing was copied" in p.status.text() and p.backup_btn.isEnabled() and not list(nas.iterdir())
    else:
        assert (nas / "Zoe" / "AB_1" / "S1-T7_ch525.wid").exists() and p.can_back_up()
        p.backup_btn.click()
        ended(w, p)
        assert len(asked) == 1


@pytest.mark.parametrize("answer", ("Cancel", "Close without backup", "Back up, then close"))
def test_the_question_before_closing(window, tmp_path, monkeypatch, answer):  # noqa: F811
    from PySide6 import QtWidgets
    w, nas, asked = window, tmp_path / "nas", []
    nas.mkdir()
    users.LAB_FILE.write_text(json.dumps({"storage_path": [str(nas)], "backup_by": "pyris"}), encoding="utf-8")
    w.backup.by.setCurrentIndex(w.backup.by.findData("pyris"))
    put(tmp_path / "S1-T7_ch525.wid", b"images")
    put(tmp_path / "ids" / "0" / "7.json", b'{"experimenter": "Zoe", "mouse": "AB_1"}')

    def press(box):
        asked.append(box.text())
        monkeypatch.setattr(QtWidgets.QMessageBox, "clickedButton", lambda self: next(b for b in self.buttons() if b.text() == answer))
        return 0
    monkeypatch.setattr(QtWidgets.QMessageBox, "exec", press)
    closed = w.may_close()
    assert asked == ["1 recording is not backed up yet."] and closed is (answer == "Close without backup")
    if answer == "Back up, then close":
        ended = []
        monkeypatch.setattr(w, "close", lambda: ended.append(w.may_close()))
        until(lambda: w.pump(0.05) or ended)
        assert ended == [True] and len(asked) == 1 and (nas / "Zoe" / "AB_1" / "S1-T7_ch525.wid").exists()
        monkeypatch.delattr(w, "close")
    users.LAB_FILE.write_text(json.dumps({"backup_by": "pyris"}), encoding="utf-8")  # nothing to be done about it, so the window can be closed
    assert w.may_close()
