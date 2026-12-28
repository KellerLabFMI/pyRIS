"""A disk that is full, a file server that is gone or too little memory, for a moment: no recording ends and nothing is lost."""

import errno
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from pyris.engine import files, framelog, growing, recorder
from pyris.engine.behaviour import video
from pyris.engine.behaviour.eyefile import read_eye
from pyris.engine.fiber.fiberfile import read_tif
from pyris.engine.fiber.traces import Roi
from pyris.engine.framevalues import ValuesFile
from pyris.engine.nwbmovie import NwbWriter
from pyris.engine.recorder import InfoWriter, Recorder
from pyris.engine.twophoton import worker
from pyris.engine.twophoton.binfile import BinReader
from pyris.engine.twophoton.flim import ptu
from pyris.engine.twophoton.flim import worker as flim
from pyris.engine.twophoton.scan import make_plan
from pyris.engine.widfile import WidReader
from test_behaviour import record as film
from test_behaviour import until
from test_nwbmovie import _all, _image, _put, _valid
from test_nwbmovie import _recorder as _nwb
from test_twophoton_faults import make


class Disk:
    """What a write meets: `bad` writes in a row, from write number `at` on (and `also`), get half of the data onto the disk and fail."""

    def __init__(self, monkeypatch, *kinds):
        self.n, self.at, self.also, self.bad, self.failed = 0, 5, None, 3, 0
        self.error = OSError(errno.ENOSPC, "No space left on device")
        for kind in kinds:
            monkeypatch.setattr(kind, "_put", self._broken(kind._put))
        monkeypatch.setattr(growing, "AGAIN_S", 0.01)

    def _broken(self, put):
        def write(file, at, data):
            self.n += 1
            if any(at is not None and at <= self.n < at + self.bad for at in (self.at, self.also)):
                self.failed += 1
                put(file, at, memoryview(data)[:len(data) // 2])
                getattr(file, "_drop", lambda: None)()
                raise self.error
            put(file, at, data)
        return write


NO_MEMORY = MemoryError()  # as Python raises it: without a word


def _spec_wid(tmp_path, k):
    return {"index": k, "lost_file": str(tmp_path / f"lost{k}.txt"),
            "outputs": [{"wid": str(tmp_path / f"{k}.wid"), "wii": str(tmp_path / f"{k}.wii"), "frames_csv": str(tmp_path / f"{k}.csv")}]}


def _row(i):
    return {"frame": i, "counter": i + 1, "arrival": i * 0.02, "status": "ok"}


def _spec_fiber(tmp_path):
    spec = _spec_wid(tmp_path, 0)
    config = {"stack_name": "S1", "fps": 50.0, "acquisition_start": "2026-12-27T12:00:00.000", "camera_settings": {}, "camera_model": "", "rois": [Roi("a", 4, 4, 2)]}
    spec["outputs"][0].update(wid=str(tmp_path / "0.tif"), wii=str(tmp_path / "0_config.h5"), fiber={"aux": tmp_path / "0_aux.h5", "config": config})
    return spec


def _record(tmp_path, n=20, per_file=20, first=None):
    """A widefield recording with n frames given to it, and room for 20 in memory."""
    told = []
    info = InfoWriter({"fps": 50.0, "exposure_s": 0.01, "roi": [0, 0, 8, 8]}, (8, 8), False)
    r = Recorder(first or _spec_wid(tmp_path, 0), per_file, 20, lambda kind, data: told.append((kind, data)), info)
    if per_file < n:
        r.add_part(_spec_wid(tmp_path, 1))
    for i in range(n):
        r.put(0, np.full((8, 8), i, np.uint16), _row(i))
    return r, told


def test_a_widefield_recording_goes_on(tmp_path, monkeypatch):
    """Full in the middle of an image, with a second file after it."""
    disk = Disk(monkeypatch, growing.GrowingFile)
    r, told = _record(tmp_path, n=30, per_file=15)
    r.close()
    assert disk.failed == 3 and r.error is None and r.written == [30]
    for k in (0, 1):
        got = WidReader(tmp_path / f"{k}.wid")
        assert len(got) == 15 and [int(got.frame(i)[0, 0]) for i in range(15)] == list(range(15 * k, 15 * k + 15))
        assert (tmp_path / f"{k}.wii").exists()
    notes = [d for kind, d in told if kind == "note"]
    assert len(notes) == 2 and "No space left" in notes[0] and "being written again" in notes[1]


def test_too_little_memory_for_an_image_does_not_end_a_recording(tmp_path, monkeypatch):
    disk = Disk(monkeypatch, growing.GrowingFile)
    disk.error = NO_MEMORY
    r, told = _record(tmp_path)
    r.close()
    got = WidReader(tmp_path / "0.wid")
    assert disk.failed == 3 and r.error is None and [int(got.frame(i)[0, 0]) for i in range(len(got))] == list(range(20))
    assert "not enough memory" in next(d for kind, d in told if kind == "note")


def test_what_is_only_said_about_a_frame_does_not_end_a_recording():
    class Frame:
        def max(self):
            raise NO_MEMORY
    assert framelog.as_text(framelog.saturated(Frame(), 5)) == ""


def test_the_files_after_the_first_wait_for_the_folder(tmp_path, monkeypatch):
    """The file server is gone when the next file is to be made, and comes back."""
    monkeypatch.setattr(growing, "AGAIN_S", 0.01)
    made, wid = [], recorder.WidWriter

    def gone(path):
        made.append(path)
        if len(made) in (2, 3):
            raise OSError(errno.ENETUNREACH, "The network path was not found")
        return wid(path)
    monkeypatch.setattr(recorder, "WidWriter", gone)
    r, _ = _record(tmp_path, n=30, per_file=15)
    r.close()
    assert len(made) == 4 and r.error is None and len(WidReader(tmp_path / "1.wid")) == 15


def test_the_end_of_a_recording_is_tried_again(tmp_path, monkeypatch):
    monkeypatch.setattr(growing, "AGAIN_S", 0.01)
    r, told = _record(tmp_path)
    write, n = r.write_info, []

    def info(path, extra):
        n.append(path)
        if len(n) < 3:
            raise OSError(errno.ENOSPC, "No space left on device")
        write(path, extra)
    r.write_info = info
    r.close()
    assert r.error is None and len(n) == 3 and "Frames_saved = 20" in (tmp_path / "0.wii").read_text()


def test_a_disk_that_stays_full_ends_the_recording_once_the_memory_is_full(tmp_path, monkeypatch):
    """What was written before stays a complete file, and Stop does not wait for ever."""
    disk = Disk(monkeypatch, growing.GrowingFile)
    disk.bad = 10**9
    monkeypatch.setattr(growing, "GIVE_UP_S", 0.3)
    r, told = _record(tmp_path, n=0)
    with pytest.raises(RuntimeError, match="memory for waiting frames is full.*No space left"):
        for i in range(100):
            r.put(0, np.full((8, 8), i, np.uint16), _row(i))
    began = time.monotonic()
    r.close()
    assert time.monotonic() - began < 10 and "No space left" in r.error
    got = WidReader(tmp_path / "0.wid")
    assert len(got) == r.written[0] > 0 and [int(got.frame(i)[0, 0]) for i in range(len(got))] == list(range(len(got)))


@pytest.mark.parametrize("at", range(4, 8))
def test_a_fiber_recording_goes_on(tmp_path, monkeypatch, at):
    """Full at each of the pieces that make a page: data, tags, and the link to it in the page before."""
    disk = Disk(monkeypatch, growing.GrowingFile)
    disk.at = at + 10
    r, told = _record(tmp_path, first=_spec_fiber(tmp_path))
    r.close()
    assert disk.failed == 3 and r.error is None and r.written == [20]
    movie = read_tif(tmp_path / "0.tif")
    assert len(movie) == 20 and all((image == i).all() for i, image in enumerate(movie))
    (tmp_path / "whole").mkdir()
    r, _ = _record(tmp_path / "whole", first=_spec_fiber(tmp_path / "whole"))
    r.close()
    assert (tmp_path / "0.tif").read_bytes() == (tmp_path / "whole" / "0.tif").read_bytes()


def test_a_fiber_recording_on_a_disk_that_stays_full_is_a_whole_movie_up_to_there(tmp_path, monkeypatch):
    disk = Disk(monkeypatch, growing.GrowingFile)
    disk.at, disk.bad = 20, 10**9
    monkeypatch.setattr(growing, "GIVE_UP_S", 0.3)
    r, _ = _record(tmp_path, first=_spec_fiber(tmp_path))
    r.close()
    assert "No space left" in r.error and len(read_tif(tmp_path / "0.tif")) == r.written[0] > 0


def test_an_nwb_recording_goes_on(tmp_path, monkeypatch):
    disk = Disk(monkeypatch, NwbWriter)
    r, told = _nwb(tmp_path, 20, 20)
    _put(r, range(20))
    r.close()
    assert disk.failed == 3 and r.error is None
    images, _ = _all(tmp_path / "S1-T5_ch525.nwb")
    assert all(np.array_equal(images[i], _image(i)) for i in range(20)) and _valid(tmp_path / "S1-T5_ch525.nwb")


@pytest.mark.parametrize("short_of", ["disk", "memory"])
def test_a_two_photon_recording_goes_on(tmp_path, monkeypatch, short_of):
    """memory: there is none for the mean image either, which is then left out."""
    disk = Disk(monkeypatch, growing.GrowingFile)
    monkeypatch.setattr(growing.NewText, "__call__", _half_first(growing.NewText.__call__))
    zeros = np.zeros

    def none_for_sums(shape, dtype=float, **more):
        if dtype is np.int64:
            raise NO_MEMORY
        return zeros(shape, dtype, **more)
    if short_of == "memory":
        disk.error = NO_MEMORY
        monkeypatch.setattr(worker.np, "zeros", none_for_sums)
    plan, told, n = make_plan(make(tmp_path)), [], 12
    w = worker.Writer(plan, lambda kind, data: told.append((kind, data)))
    w.parts.put({"index": 0, "frames": n, "lost_file": str(tmp_path / "lost.txt"), "records": str(tmp_path), "mean_of": (0, n),
                 "bin": [str(tmp_path / f"{c}.bin") for c in "ab"], "channels": [0, 1],
                 "ini": [{"path": str(tmp_path / f"{c}.ini"), "values": {"x": 1}, "time_now": False} for c in "ab"]})
    for i in range(n):
        w.put(None if i == 7 else np.full((2, *plan.shape), i, np.int16))
    w.finish()
    assert disk.failed == 3 and not w.error and not [d for kind, d in told if kind == "error"]
    assert dict(told)["part_done"]["written"] == n and not dict(told)["part_done"]["error"]
    assert (dict(told)["part_done"]["mean"] is None) == (short_of == "memory")
    for c in "ab":
        got = BinReader(tmp_path / f"{c}.bin")
        assert got.total == n and [int(got.frame(i)[0, 0]) for i in range(n)] == [0 if i == 7 else i for i in range(n)]
        assert (tmp_path / f"{c}.ini").read_text().count("x=") == 1
        assert (tmp_path / f"{c}_frames.csv").read_text().count("\n") == n + 1


def _half_first(write):
    """Each text file fails at its first try, with half of it written."""
    def tried(self):
        if self._mine:
            return write(self)
        text, self.text = self.text, self.text[:len(self.text) // 2]
        write(self)
        self.text = text
        raise OSError(errno.ENOSPC, "No space left on device")
    return tried


# ------------------------------------------------------------------ the folder for the details is on a server that does not answer
def test_the_list_of_lost_frames_does_not_hold_the_next_file(tmp_path, monkeypatch):
    server = threading.Event()
    write = worker.write_frames_csv
    monkeypatch.setattr(worker, "write_frames_csv", lambda *a: server.wait(20) and write(*a))
    plan, told, n = make_plan(make(tmp_path)), [], 6
    w = worker.Writer(plan, lambda kind, data: told.append((kind, data)), sizes=(n, n))
    for k in (0, 1):
        w.add({"index": k, "unit": k, "frames": n, "lost_file": str(tmp_path / f"lost{k}.txt"), "records": str(tmp_path), "mean_of": (0, n), "bin": [str(tmp_path / f"{k}.bin")],
               "channels": [0], "ini": [{"path": str(tmp_path / f"{k}.ini"), "values": {"x": 1}, "time_now": False}]})
    for i in range(2 * n):
        w.put(None if i == 2 else np.full((2, *plan.shape), i, np.int16))
    try:
        until(lambda: w.written == 2 * n, 10)
    finally:
        server.set()
        w.finish()
    assert not w.error and [d["error"] for kind, d in told if kind == "part_done"] == ["", ""]
    assert (tmp_path / "0_frames.csv").read_text().count("blank") == 1 and not (tmp_path / "lost0.txt").exists()
    assert [int(BinReader(tmp_path / "1.bin").frame(i)[0, 0]) for i in range(n)] == list(range(n, 2 * n))


def test_what_a_camera_says_about_its_images_waits_for_the_server(tmp_path, monkeypatch):
    server, mkdir = threading.Event(), Path.mkdir
    monkeypatch.setattr(Path, "mkdir", lambda *a, **how: server.wait(20) and mkdir(*a, **how))
    f, began = ValuesFile(tmp_path / "new" / "a.csv"), time.monotonic()
    said = [f.add(k, {"counter": k + 1, "values": {"x": k}}) for k in range(50)]
    assert time.monotonic() - began < 5 and not any(said)
    server.set()
    assert f.close() == "" and (tmp_path / "new" / "a.csv").read_text().splitlines() == ["frame,camera_counter,x", *(f"{k},{k + 1},{k}" for k in range(50))]


def test_lines_beside_a_recording_go_on_after_a_fault(tmp_path, monkeypatch):
    disk = Disk(monkeypatch, growing.GrowingFile)
    f = growing.LinesBeside(tmp_path / "a.csv", "head\n")
    for k in range(40):
        f.write(f"{k}\n")
        time.sleep(0.002)
    until(lambda: disk.failed == 3, 10)
    assert f.close() == "" and (tmp_path / "a.csv").read_text() == "head\n" + "".join(f"{k}\n" for k in range(40))


def test_details_wait_until_their_folder_answers(monkeypatch):
    server, asked = threading.Event(), []
    monkeypatch.setattr(files, "check_folders", lambda folders: asked.append(folders) or (None if server.wait(20) else "no answer"))
    saved, said = [], []
    later = files.SavedLater(saved.append, said.append)
    parts = [{"names": {"base": f"S1-T{k}"}} for k in (1, 2)]
    for part in parts:
        later.add(part, ("records",))
    began = time.monotonic()
    for _ in range(100):
        later.look()
    assert time.monotonic() - began < 5 and saved == said == [] and len(asked) == 1  # it does not wait, and asks once
    server.set()
    until(lambda: later.look() or len(saved) == 2, 10)
    assert saved == parts and not said


def test_details_that_failed_are_tried_again_after_the_others(monkeypatch):
    monkeypatch.setattr(files, "check_folders", lambda folders: None)
    monkeypatch.setattr(files.SavedLater, "AGAIN_S", 0.05)
    bad, saved, said = [3], [], []

    def save(part):
        if part["names"]["base"] == "S1-T1" and bad[0]:
            bad[0] -= 1
            raise OSError("the network path was not found")
        saved.append(part["names"]["base"])
    later = files.SavedLater(save, said.append)
    for k in (1, 2):
        later.add({"names": {"base": f"S1-T{k}"}}, ())
    until(lambda: later.look() or len(saved) == 2, 10)
    assert saved == ["S1-T2", "S1-T1"] and "S1-T1" in said[0] and "the recording goes on" in said[0]


def test_an_older_file_is_never_written_over(tmp_path):
    (tmp_path / "a.ini").write_text("old")
    insist = growing.Insist(lambda text: None, lambda: False)
    with pytest.raises(FileExistsError):
        insist(growing.NewText(tmp_path / "a.ini", "new"))
    assert (tmp_path / "a.ini").read_text() == "old"


def _photons(tmp_path, told):
    unit = {"model": "", "serial": "1", "record_type": 0x00010306, "resolution_ps": 25.0, "divider": 1, "sync_hz": 80_000_000, "line_marker": 1, "frame_marker": 0}
    return flim.Writer(ptu.PtuWriter(tmp_path / "a.ptu", unit, {"pixels": 8, "lines": 8}), told.append)


def test_a_file_of_photons_goes_on(tmp_path, monkeypatch):
    disk, told, records = Disk(monkeypatch, growing.GrowingFile), [], np.arange(20_000, dtype=np.uint32)
    disk.at = 3
    w = _photons(tmp_path, told)
    for piece in np.split(records, 20):
        w.put(piece)
        time.sleep(0.001)
    w.finish()
    w.file.close()
    assert disk.failed == 3 and not w.error and np.array_equal(np.concatenate(list(ptu.read_records(tmp_path / "a.ptu"))), records)
    assert len(told) == 2 and ptu.read_header(tmp_path / "a.ptu")[0]["TTResult_NumberOfRecords"] == 20_000


def test_photons_that_wait_for_a_disk_do_not_fill_the_memory(tmp_path, monkeypatch):
    disk = Disk(monkeypatch, growing.GrowingFile)
    disk.at, disk.bad = 2, 10**9
    monkeypatch.setattr(flim.Writer, "LAST_S", 0.2)
    w = _photons(tmp_path, [])
    w.most = 40_000
    w.put(np.zeros(1000, np.uint32))
    until(lambda: w._insist.trouble)
    with pytest.raises(RuntimeError, match="memory for waiting photons is full.*No space left"):
        for _ in range(20):
            w.put(np.zeros(1000, np.uint32))
    w.finish()
    assert "No space left" in w.error


@pytest.mark.parametrize("save", [{}, {"format": "avi"}, {"images": "some", "some_every_s": 1e-6}])
def test_a_behaviour_camera_goes_on(tmp_path, monkeypatch, save):
    """Nothing is lost, and the files are those of a recording without trouble, but for the times."""
    disk = Disk(monkeypatch, growing.GrowingFile)
    disk.at, disk.also = 15, 40
    began, ended, _, told = film(tmp_path, [(5.5, 45.5)], save=save, follow=lambda f: True)
    assert disk.failed == 6 and ended[0]["saved"] == 40 and not (ended[0]["unsaved"] or ended[0]["lost"] or ended[0]["problems"])
    base = tmp_path / began[0]["base"]
    if save.get("format") == "avi":
        times, images = video.read_images(f"{base}_eye.avi")
        assert len(times) == 40 and [round(images[n].mean()) for n in range(40)] == list(range(5, 45))
        images.close()
    else:
        images = read_eye(f"{base}_few.eye" if save else f"{base}.eye")[1]
        assert [int(image[0, 0]) for image in images] == list(range(5, 45))
    assert [kind for kind, _ in told if kind in ("note", "error")] == ["note"] * 4 + ["error"]  # the last: this camera ends. Before: each time that it fails, and that it is over


def test_a_video_is_the_same_file_after_a_disk_that_failed(tmp_path, monkeypatch):
    def write(name, insist):
        w = insist(lambda: video.AviWriter(tmp_path / f"{name}.avi", tmp_path / f"{name}_times.csv", 30.0))
        for i in range(30):
            insist(lambda: w.write(np.full((33, 47), 5 * i, np.uint8), i, i, i))
        insist(w.close)
        return (tmp_path / f"{name}.avi").read_bytes(), (tmp_path / f"{name}_times.csv").read_bytes()
    whole = write("whole", lambda do: do())
    disk = Disk(monkeypatch, growing.GrowingFile)
    disk.also = 60
    assert write("again", growing.Insist(lambda text: None, lambda: False)) == whole and disk.failed == 6
