"""Learning from the answers of a person which of the proposed places are spines (tools/deepd3/second_look.py). The images are made up."""

import json
import re
import sys
from pathlib import Path

import numpy as np
import pytest
from scipy import ndimage

pytest.importorskip("onnxruntime")
sys.path.insert(0, str(Path(__file__).parents[1] / "tools" / "deepd3"))
import pick
import second_look as look

NETWORK = Path(__file__).parent / "data" / "deepd3_small.onnx"


def recording(folder, name, seed, first):
    """A dendrite with spines beside it, and what else a network marks: the edge of the dendrite, a thin axon, a speck of noise in one depth. The network of
    the choice was as sure of the one as of the other. Gives the places and the answers."""
    rng, (z, y, x) = np.random.default_rng(seed), np.mgrid[:6, :300, :300].astype(np.float32)
    light = np.exp(-0.5 * (((z - 2.5) / 1.2) ** 2 + ((y - 150) / 4) ** 2)) + 0.5 * np.exp(-0.5 * (((z - 2.5) / 1.2) ** 2 + ((y - 60) / 1.8) ** 2))
    places, answers = [], {}
    for k in range(24):
        what, at = ("spine", "edge", "axon", "speck")[k % 4 if k < 16 else 0], (2 + k % 2, rng.uniform(25, 275))
        line = {"spine": 150 + rng.choice([-13, 13]), "edge": 150 + rng.choice([-4, 4]), "axon": 60, "speck": rng.uniform(190, 270)}[what]
        if what in ("spine", "speck"):
            light += (0.5 if what == "spine" else 0.4) * np.exp(-0.5 * (((z - at[0]) / (1.0 if what == "spine" else 0.2)) ** 2 + ((y - line) ** 2 + (x - at[1]) ** 2) / 2.2 ** 2))
        one = f"p{first + k:03d}"
        places.append({"id": one, "recording": name, "test": False, "kind": "sure 1", "stands_for": 2.0, "p": [round(float(rng.uniform(0.3, 1)), 3)], "voxel": [float(at[0]), float(line), at[1]]})
        answers[one] = {"answer": "yes" if what == "spine" else "no", "seconds": 2}
    images = 300 * light + ndimage.gaussian_filter(rng.normal(0, 1, light.shape), (0, 1, 1)) * 60
    folder.mkdir(exist_ok=True)
    np.save(folder / f"{name}.npy", images.astype(np.float16))
    return places, answers


def folder_of(path, names, seed):
    places, answers = [], {}
    for k, name in enumerate(names):
        some, said = recording(path, name, seed + k, 1 + 24 * k)
        places += some
        answers |= said
    answers["p003"] = {"answer": "unsure"}
    answers["p001-again"] = {"answer": "yes"}
    (path / "candidates.json").write_text(json.dumps({"networks": ["other.onnx"], "sure": [0.6], "kinds": {}, "places": places}), encoding="utf-8")
    (path / "answers.json").write_text(json.dumps(answers), encoding="utf-8")
    return path, path / "answers.json"


@pytest.fixture(scope="module")
def folders(tmp_path_factory):
    top = tmp_path_factory.mktemp("judged")
    return folder_of(top / "page one", ("S1-T5", "S1-T6", "S2-T7"), 1), folder_of(top / "page two", ("S3-T8", "S4-T9"), 7)


def test_it_learns_what_a_spine_looks_like_at_places_that_it_did_not_see(folders, tmp_path, monkeypatch, capsys):
    one, two = folders
    out = tmp_path / "new.onnx"
    words = "--judged", *one, "--try", *two, "--networks", NETWORK, "--same", "T5", "T6", "--into", out, "--processes", 1
    monkeypatch.setattr(sys, "argv", ["second_look.py", *map(str, words)])
    look.main()
    said = capsys.readouterr().out
    assert "left out in turn: S2-T7, T5" in said  # two days of one place are not told apart
    assert "all, marks of the networks: 36 spines, 35 none" in said  # of one nobody could tell, and what was shown again is not a place more
    for part in ("all, marks", "kept for the test, marks"):
        lines = said.split(part)[1].split("\n\n")[0]
        got = {name: int(v) for name, v in re.findall(r"  (.+?): pairs +(\d+)", lines)}
        assert got["learned from image and networks"] > 85, said
    network = look.spines.Network(out, 1)
    kept = look.secondlook.of(network)
    assert kept.answers == 71 and out.stat().st_size > NETWORK.stat().st_size
    # what the 3D view then marks: surer than the limit, and the network alone takes it for a spine, too
    folder, places = one[0], json.loads((one[0] / "candidates.json").read_text(encoding="utf-8"))["places"]
    likely = kept.likely(look.secondlook.numbers(network, np.load(folder / "S1-T5.npy"), (1, look.PX, look.PX), [p["voxel"] for p in places[:24]]))
    assert likely.shape == (24,) and "what the 3D view marks" in said and re.search(r"with the second look from 0\.\d: right \d+ %", said)
    with pytest.raises(SystemExit):
        look.main()  # the file is there


def test_a_few_places_do_not_decide_alone():
    places = [{"id": k, "weight": w} for k, w in enumerate((1, 2, 2, 3, 900))]
    assert [p["weight"] for p in look.capped(places, 5)] == [1, 2, 2, 3, 10] and look.capped(places, 0) == places and look.capped([], 5) == []


def test_the_places_that_teach_most_are_picked_for_the_next_page(folders, tmp_path, monkeypatch, capsys):
    """Of the edges, axons and specks of made-up recordings a person could not tell some: those come seldom, and so does what is clear by now."""
    many, _ = folder_of(tmp_path / "many", ("S5-T1", "S6-T1"), 11)
    about = json.loads((many / "candidates.json").read_text(encoding="utf-8"))
    for p in about["places"]:
        p["test"] = p["recording"] == "S6-T1"
    (many / "candidates.json").write_text(json.dumps(about), encoding="utf-8")
    words = ("pick.py", tmp_path / "out", many, "--judged", *folders[0], "--judged", *folders[1], "--networks", NETWORK, "--count", 24, "--twice", 3, "--letter", "r",
             "--numbers", tmp_path / "numbers.npz", "--processes", 1)
    monkeypatch.setattr(sys, "argv", list(map(str, words)))
    pick.main()
    said = capsys.readouterr().out
    got = json.loads((tmp_path / "out" / "candidates.json").read_text(encoding="utf-8"))
    places, before = got["places"], {tuple(p["voxel"]): p for p in about["places"]}
    assert len(places) == 24 and {p["id"] for p in places} == {f"r{k:03d}" for k in range(1, 25)} and got["networks"] == about["networks"]
    assert "S6-T1: 12 of 24 places, by lot" in said and "S5-T1: 12 of 24 places, worth" in said
    for p in places:
        assert {**before[tuple(p["voxel"])], "id": 0, "stands_for": 0} == {**p, "id": 0, "stands_for": 0}
        assert p["stands_for"] == pytest.approx(4) if p["test"] else p["stands_for"] >= 2
    page = (tmp_path / "out" / "page.html").read_text(encoding="utf-8")
    assert page.count("data:image/jpeg") == 24 and len(re.findall(r"r\d+-again", page)) == 3
    assert (np.load(tmp_path / "out" / "S5-T1.npy") == np.load(many / "S5-T1.npy")).all()
    monkeypatch.setattr(look, "read", None)  # all is in the file now
    with pytest.raises(SystemExit, match="already has"):
        pick.main()
    monkeypatch.setattr(sys, "argv", [str(tmp_path / "again") if k == 1 else str(w) for k, w in enumerate(words)])
    pick.main()
    assert json.loads((tmp_path / "again" / "candidates.json").read_text(encoding="utf-8")) == got


def test_how_much_an_answer_teaches():
    """One number says if it is a spine, another one if a person can tell."""
    rng = np.random.default_rng(0)
    seen = rng.normal(0, 1, (300, 2))
    some = [{"yes": bool(a + rng.normal(0, 0.3) > 0), "told": bool(b + rng.normal(0, 0.3) > 0), "tissue": k % 6} for k, (a, b) in enumerate(seen)]
    open_and_clear, known, blurred = pick.useful(np.array([[0, 2.0], [2.0, 2.0], [0, -2.0]]), seen, some)
    assert open_and_clear > 0.8 and known < 0.2 and blurred < 0.2


def test_places_come_as_often_as_is_said():
    rng, chance = np.random.default_rng(0), np.array([1, 1, 2, 4, 50, 0.5, 0.5, 1])
    came = np.zeros(8)
    for _ in range(4000):
        some, likely = pick.by_lot(chance, 3, rng)
        assert len(some) == 3
        came[some] += 1
    assert likely.sum() == pytest.approx(3) and likely[4] == 1 and np.allclose(came / 4000, likely, atol=0.03)
    assert pick.by_lot(chance, 20, rng)[0].tolist() == list(range(8)) and len(pick.by_lot(chance, 0, rng)[0]) == 0


def test_what_cannot_be_told_is_shared_among_the_others():
    places = [{"stands_for": v} for v in (1, 1, 2, 4)]
    assert look.candidates.counts_for(places, np.array([True, True, True, True])).tolist() == [1, 1, 2, 4]
    assert look.candidates.counts_for(places, np.array([True, True, True, False])).tolist() == [2, 2, 4, 0]
    assert look.candidates.counts_for(places, np.zeros(4, bool)).tolist() == [0, 0, 0, 0]


def test_what_is_only_true_of_one_place_is_not_taken_for_learned():
    """The numbers say nothing but which recording it is, and in each recording nearly all answers are the same."""
    rng = np.random.default_rng(0)
    tissue = np.repeat([f"T{k}" for k in range(8)], 30)
    yes = np.repeat(np.arange(8) % 2 == 0, 30) ^ (rng.random(240) < 0.1)
    x = np.repeat(rng.normal(size=(8, 6)), 30, 0) + rng.normal(0, 0.05, (240, 6))
    weight = np.ones((1, 240))
    known, new = (look.worth(v, yes, weight)[0][0] for v in (look.secondlook._fit(x, yes, 1.0).likely(x), look.tested(x, yes, tissue)))
    assert known > 80 and new < 65


def test_pairs_and_right():
    high, yes = np.array([5, 4, 3, 2, 1, 0]), np.array([True, True, False, True, True, False])
    pairs, right = look.worth(high, yes, np.array([[1.0] * 6, [1, 1, 3, 1, 1, 1]]))
    assert pairs == pytest.approx([75, 62.5]) and right == pytest.approx([75, 50])
    pairs, right = look.worth(np.zeros(6), yes, np.ones((1, 6)))  # all are equally high
    assert pairs[0] == 50 and right[0] == pytest.approx(100 * 4 / 6)


def test_the_numbers_of_the_image():
    """A round dot, a line, and a dot that hangs on something brighter."""
    y, x = np.mgrid[:look.SIDE, :look.SIDE].astype(float)
    rng = np.random.default_rng(1)

    def of(light):
        return dict(zip(look.OF_IMAGE, look.of_image(np.stack([0.5 * light, light, 0 * light]) * 100 + rng.normal(0, 1, (3, look.SIDE, look.SIDE)), 1, (64.0, 64.0))))
    dot, line = np.exp(-0.5 * ((y - 64) ** 2 + (x - 64) ** 2) / 9), np.exp(-0.5 * (y - 64) ** 2 / 9)
    dendrite = 2 * np.exp(-0.5 * (y - 78) ** 2 / 16)
    a, b, c = of(dot), of(line), of(dot + dendrite)
    assert a["round"] > 0.7 > 0.2 > b["round"] and b["wide"] > a["wide"] + 0.5
    assert a["stands apart"] == 1 and 0.3 < c["stands apart"] < 1
    assert a["bright for the dendrite"] > 1 and c["bright for the dendrite"] < -0.4
    assert a["in one more depth"] == pytest.approx(0.5, abs=0.1) and a["in both other depths"] == pytest.approx(0, abs=0.1)
    assert a["brighter than beside it"] > 2
