"""tools/deepd3/candidates.py: places for a person to judge, the page, and what is counted from the answers. The dendrite is made up."""

import importlib.util
import json
import os
import re
import sys
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("onnxruntime")
from test_twophoton_stack3d import NETWORK, recording

FILE = Path(__file__).parents[1] / "tools" / "deepd3" / "candidates.py"
sys.path.insert(0, str(FILE.parent))  # it uses again.py beside it


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("candidates", FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(tool, monkeypatch, *words):
    monkeypatch.setattr(sys, "argv", ["candidates.py", *map(str, words)])
    tool.main()


def test_the_page_says_nothing_about_the_places_and_the_answers_are_counted(tool, tmp_path, monkeypatch, capsys):
    path, true = recording(tmp_path / "rec")
    before = path.read_bytes()
    out = tmp_path / "out"
    run(tool, monkeypatch, "choose", out, path, "--networks", NETWORK, "--count", 14, "--stacks", tmp_path / "stacks")
    assert path.read_bytes() == before
    about = json.loads((out / "candidates.json").read_text(encoding="utf-8"))
    page = (out / "page.html").read_text(encoding="utf-8")
    places = {p["id"]: p for p in about["places"]}
    shown = json.loads(re.search(r"ORDER = (\[.*?\]), TURNS = {};", page)[1])
    assert set(shown) - {k for k in shown if k.endswith("-again")} == set(places) and all(k[:4] in places for k in shown)
    assert len(places) >= 10 and page.count("data:image/jpeg") == len(places) and "/*" not in page.split("<script>")[1][:200]
    assert not any(word in page for word in (path.stem, NETWORK.name, "sure 1", "stands_for"))
    answers = {k: {"answer": "yes" if any(np.hypot(p["y_um"] - y, p["x_um"] - x) < 0.6 for _, y, x in true) else "no"} for k, p in places.items()}
    (tmp_path / "answers.json").write_text(json.dumps(answers), encoding="utf-8")
    capsys.readouterr()
    run(tool, monkeypatch, "count", out, tmp_path / "answers.json", "--networks", NETWORK, "--stacks", tmp_path / "stacks", "--marks", tmp_path / "marks")
    said = capsys.readouterr().out
    first, later = (tuple(map(int, v)) for v in re.findall(rf"{NETWORK.name} from 0.6: right (\d+) %.*?finds (\d+) %", said))
    assert min(first) > 60 and first == later, said  # the same network, as if it came later
    assert re.search(rf"{path.stem}: spines among .*sure 1 \d+ of \d+", said)
    with pytest.raises(SystemExit, match="already has"):
        run(tool, monkeypatch, "choose", out, path, "--networks", NETWORK)
    run(tool, monkeypatch, "count", out, tmp_path / "answers.json")  # only the networks that made the choice
    assert re.findall(r"from 0.6: right (\d+) %", capsys.readouterr().out) == [str(first[0])]
    with pytest.raises(SystemExit, match="needs --stacks"):
        run(tool, monkeypatch, "count", out, tmp_path / "answers.json", "--networks", NETWORK)


def test_recordings_are_kept_for_the_test(tool, tmp_path, monkeypatch):
    files = [recording(tmp_path / "rec", f"S{k}-T7")[0] for k in range(3)]
    run(tool, monkeypatch, "choose", tmp_path / "out", *files, "--networks", NETWORK, "--count", 18, "--test", "S1-", "S2-")
    places = json.loads((tmp_path / "out" / "candidates.json").read_text(encoding="utf-8"))["places"]
    many = {k: [p["test"] for p in places if p["recording"].startswith(f"S{k}-")] for k in range(3)}
    assert many[0] and not any(many[0]) and all(many[1]) and len(many[1]) == len(many[2]) == 3 and all(many[2])


def test_squares_of_a_field_do_not_overlap(tool):
    side = int(tool.SQUARE_UM / tool.PX)
    for seed in range(20):
        some = tool.squares((1600, 1500), 3, np.random.default_rng(seed))
        seen = np.zeros((1600, 1500), int)
        for y, x in some:
            seen[y, x] += 1
            assert seen[y, x].shape == (side, side)
        assert len(some) == 3 and seen.max() == 1
    assert tool.squares((1600, 1500), 0, None) == [(slice(0, 1600), slice(0, 1500))] == tool.squares((1600, 1500), 9, None)


def test_what_is_counted_holds_for_all_places(tool):
    """A few places of a frequent kind stand for many."""
    rng = np.random.default_rng(1)
    pool = [{"p": [0.9], "kind": "sure 1"}] * 20 + [{"p": [0.0], "kind": "dot"}] * 400 + [{"p": [0.4], "kind": "unsure"}] * 3
    some = tool.drawn(pool, 40, rng)
    kinds = [p["kind"] for p in some]
    assert len(some) == 40 and kinds.count("unsure") == 3 and kinds.count("sure 1") == 20 and kinds.count("dot") == 17
    assert sum(p["stands_for"] for p in some if p["kind"] == "dot") == pytest.approx(400)
    assert [tool.kind({"p": p}, [0.6, 0.5]) for p in ([0, 0], [0.4, 0], [0.7, 0], [0.4, 0.5], [0.6, 0.6])] == ["dot", "unsure", "sure 1", "sure 2", "sure 1 2"]


def test_the_dendrites_of_another_network_count_too(tool):
    """A spine beside a dendrite that only the other network sees."""
    y, x = np.mgrid[:128, :128]
    shaft, spine = np.abs(y - 60) < 3, np.hypot(y - 50, x - 64) < 3

    class Says:
        path = Path("says.onnx")

        def __init__(self, *what):
            self.what = what

        def planes(self, images, um_per_z):
            for _ in images:
                yield tuple((230 * a).astype(np.uint8) for a in self.what)
    images = np.random.default_rng(0).normal(1, 0.01, (4, 128, 128)).astype(np.float32) + shaft + spine
    size, nothing = np.array([2.0, tool.PX, tool.PX]), np.zeros((128, 128), bool)
    first, other = Says(nothing, spine), Says(shaft, nothing)
    assert not any(p["p"][0] for p in tool.places_in(images, size, [first], say=lambda text: None))
    found = [p for p in tool.places_in(images, size, [first], other, say=lambda text: None) if p["p"][0]]
    assert len(found) == 1 and np.hypot(*(found[0]["at"][1:] - (50, 64))) < 1
