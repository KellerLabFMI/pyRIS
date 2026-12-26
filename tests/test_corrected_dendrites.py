"""Chosen dendrites that are kept for the training of a network: what is written, and that it waits for a recording and for the shared folder."""

import time

import numpy as np

from pyris.engine.twophoton import corrected, reconstruct, zlayout

A, B = ((4.0, 5.0, 3.0), (6.0, 5.0, 20.0)), ((4.0, 5.0, 3.0), (6.0, 9.0, 20.0))  # points at first, and after one was dragged


def plan(**what):
    return reconstruct.Plan("somewhere/1001_ch1.bin", "", zlayout.Layout(1, (0.0, 2.0, 4.0)), **what)


def job(folder):
    folder.mkdir()
    images = np.random.default_rng(1).normal(300, 40, (3, 40, 60)).astype(np.float32)
    np.savez(folder / "images.npz", images=images, size_um=(2.0, 0.5, 0.3), z_um=np.arange(3) * 2.0, left_out=[], shifts=np.zeros((3, 2)))
    return images


def until(done):
    end = time.monotonic() + 20
    while not done():
        assert time.monotonic() < end
        time.sleep(0.01)


def lines():
    way = np.linspace(A[0], A[1], 9)
    begun = {A: ("whole", ((5.0, 9.0),), A, way), B: ("whole", ((5.0, 9.0),), A, way)}
    return corrected.lines_of({A: way, B: way + (0, 1, 0)}, begun)


def test_a_line_tells_what_was_proposed_and_whether_it_was_corrected():
    same, other = lines()
    assert not same["corrected"] and same["way"] == same["proposed"]
    assert other["corrected"] and other["proposed"] == same["way"] != other["way"] and other["begun_at"] == [[5.0, 9.0]]


def test_images_once_and_the_newest_lines_of_each_person(tmp_path):
    images = job(tmp_path / "job")
    keeper = corrected.Keeper(lambda: False, folder=tmp_path / "nas", kept=tmp_path / "here")
    keeper.add("a setup", "First Person", plan(), tmp_path / "job", lines())
    keeper.add("a setup", "First Person", plan(), tmp_path / "job", lines()[:1])
    keeper.add("a setup", "", plan(), tmp_path / "job", lines())
    keeper.add("a setup", "", plan(region=(0, 0, 9, 9)), tmp_path / "job", lines())  # other images
    until(lambda: not keeper.busy)
    assert len(list((tmp_path / "nas").rglob("*.npz"))) == 2 and not (tmp_path / "here").exists()
    got = {(person, len(found)) for _, _, found, person in corrected.read(tmp_path / "nas")}
    assert got == {("First-Person", 1), ("somebody", 2)}
    again, size, _, _ = next(corrected.read(tmp_path / "nas"))
    assert np.abs(again - images).max() < 0.02 and size == (2.0, 0.5, 0.3)
    keeper.close()


def test_nothing_is_written_while_something_is_recorded(tmp_path):
    job(tmp_path / "job")
    records = [True]
    keeper = corrected.Keeper(lambda: records[0], folder=tmp_path / "nas", kept=tmp_path / "here")
    keeper.add("rig", "me", plan(), tmp_path / "job", lines())
    time.sleep(0.5)
    assert keeper.busy and not (tmp_path / "nas").exists()
    records[0] = False
    until(lambda: not keeper.busy)
    assert list((tmp_path / "nas").rglob("*.json"))
    keeper.close()


def test_without_the_shared_folder_they_wait_here(tmp_path):
    job(tmp_path / "job")
    (tmp_path / "nas").write_text("in the way")
    said = []
    keeper = corrected.Keeper(lambda: False, lambda *what: said.append(what), tmp_path / "nas", tmp_path / "here")
    keeper.add("rig", "me", plan(), tmp_path / "job", lines())
    until(lambda: not keeper.busy)
    assert len(list((tmp_path / "here").rglob("*.*"))) == 2 and not said
    (tmp_path / "nas").unlink()
    keeper.add("rig", "you", plan(), tmp_path / "job", lines())
    until(lambda: not keeper.busy)
    assert {person for *_, person in corrected.read(tmp_path / "nas")} == {"me", "you"}
    assert not [f for f in (tmp_path / "here").rglob("*") if f.is_file()]
    keeper.add("rig", "you", plan(), tmp_path / "gone", lines())
    until(lambda: not keeper.busy)
    assert said and said[0][1] == "WARN"
    keeper.close()
