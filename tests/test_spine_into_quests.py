"""What people have said on the pages with single places becomes answered images of "Spine by me" (tools/deepd3/into_quests.py)."""

import json
import sys
from pathlib import Path

import numpy as np
import pytest
from test_second_look import folder_of

pytest.importorskip("onnxruntime")
for tools in ("deepd3", "quests"):
    sys.path.insert(0, str(Path(__file__).parents[1] / "tools" / tools))
import into_quests
import train_spines

from pyris.engine.quests import files, networks


@pytest.fixture(scope="module")
def pages(tmp_path_factory):
    top, out = tmp_path_factory.mktemp("pages"), []
    for name, recordings, seed in (("one", ("S1-T5", "S1-T6", "S2-T7"), 1), ("two", ("S3-T8", "S4-T9"), 7)):
        folder, answers = folder_of(top / name, recordings, seed)
        about = json.loads((folder / "candidates.json").read_text(encoding="utf-8"))
        for p in about["places"]:
            p["z_um"] = 40 - 2.0 * p["voxel"][0]
        (folder / "candidates.json").write_text(json.dumps(about), encoding="utf-8")
        out.append((folder, answers))
    return out


def run(monkeypatch, *words):
    monkeypatch.setattr(sys, "argv", ["into_quests.py", *map(str, words)])
    into_quests.main()


def test_the_training_of_quests_reads_what_was_said_on_the_pages(pages, tmp_path, monkeypatch, capsys):
    words = tmp_path, "--setup", "a rig", "--by", "me", "--judged", *pages[0], "--judged", *pages[1], "--same", "T5", "T6", "--leave-out", "T9"
    run(monkeypatch, *words)
    assert "of 4 recordings and 3 places of the tissue: 48 spines, 46 that are none, 2 of which one cannot tell. Not in them: 0" in capsys.readouterr().out
    got = train_spines.read(tmp_path / "spines")
    spots = [(e, at, what) for e in got for at, what in e.spots]
    assert [what for *_, what in spots].count(train_spines.YES) == 48 and [what for *_, what in spots].count(train_spines.NO) == 46
    assert {e.place for e in got} == {"T5", "S2-T7", "S3-T8"} and len(networks.kept_apart(e.place for e in got)) == 1
    assert all(e.size_um == pytest.approx((2, 0.135, 0.135)) and np.diff(e.z_um) == pytest.approx(-2) for e in got)
    # the marks lie where the places are, and what nobody has judged is not known
    places = {(p["recording"], *p["voxel"]) for folder, _ in pages for p in json.loads((folder / "candidates.json").read_text(encoding="utf-8"))["places"]}
    asked = [(q, at) for q, _ in files.answered(tmp_path, "spines") for at in q.places]
    assert len(asked) == 96
    for q, at in asked:  # two of the made-up places are in the same pixel
        number = q.marks[tuple(np.rint(at).astype(int))]
        assert number and np.abs(q.places[number - 1] - at).max() < 1
    for q, at in asked:
        field = np.load(next(f for folder, _ in pages if (f := folder / f"{q.recording}.npy").exists()))
        assert any(q.recording == name and np.allclose(at - np.rint(at), np.array(v) - np.rint(v), atol=1e-3) for name, *v in places) and field.shape == (6, 300, 300)
    assert all((e.kind == train_spines.UNKNOWN).mean() > 0.9 for e in got)
    with pytest.raises(SystemExit, match="earlier run already, of S1-T5, S1-T6, S2-T7, S3-T8"):
        run(monkeypatch, *words)


def test_places_that_lie_together_come_into_one_image(monkeypatch):
    places = [{"voxel": v} for v in ([3, 100, 100], [3, 106, 100], [4, 110, 120], [3, 100, 400], [0, 100, 100], [3, 2, 100])]
    got = into_quests.boxes(places, (8, 500, 500), np.random.default_rng(0))
    assert sorted(len(inside) for _, inside in got) == [1, 3]  # the last two lie at the edge, where nobody is asked
    for corner, inside in got:
        for p in inside:
            assert (np.array(p["voxel"]) - corner >= into_quests.EDGE).all() and (np.array(p["voxel"]) - corner < into_quests.SHAPE - into_quests.EDGE).all()
    near = [[2, 60, 60], [2, 64, 60]]  # half a µm: both keep what is nearer to them
    q = files.Question("spines", "a rig", "S1-T1", np.pad(np.ones((1, 9, 9), np.int16) * 900, ((2, 2), (57, 62), (56, 63))), um=(0.135, 0.135), z_um=np.arange(5) * 2)
    marks = into_quests.marked(into_quests.Play(q), np.array(near))
    assert [int(marks[tuple(at)]) for at in near] == [1, 2] and set(np.unique(marks)) == {0, 1, 2} and marks[2, 57, 60] == 1 and marks[2, 65, 60] == 2
