"""tools/deepd3/candidates.py: what is counted from the answers of a person. The dendrite is made up."""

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

sys.path.insert(0, str(Path(__file__).parents[1] / "tools" / "deepd3"))
import candidates as tool


def run(monkeypatch, *words):
    monkeypatch.setattr(sys, "argv", ["candidates.py", *map(str, words)])
    tool.main()


def test_the_answers_are_counted(tmp_path, monkeypatch, capsys):
    path, true = recording(tmp_path / "rec")
    before = path.read_bytes()
    stacks, marks, out = tmp_path / "stacks", tmp_path / "marks", tmp_path / "out"
    run(monkeypatch, "read", stacks, path, "--processes", 1)
    assert path.read_bytes() == before
    # the places: all that the network marks
    stack = tool.read(path, (0, 0), stacks)
    fine = tool.again.FINE  # µm, the pixels of marks()
    images, size = tool.spines.resampled(stack.images, stack.size_um, (tool.PX, tool.PX))
    places = [{"id": f"p{k:03d}", "recording": path.stem, "test": False, "kind": "sure 1" if p >= 0.6 else "unsure", "stands_for": 1.0, "p": [round(float(p), 3)],
               "voxel": [float(z), float((y + 0.5) * fine / size[1] - 0.5), float((x + 0.5) * fine / size[2] - 0.5)], "y_um": float(y + 0.5) * fine, "x_um": float(x + 0.5) * fine}
              for k, (z, y, x, p) in enumerate(tool.again.marks(marks, path.stem, NETWORK, images, size)[:, :4], 1)]
    assert len(places) >= 10
    out.mkdir()
    (out / "candidates.json").write_text(json.dumps({"networks": [NETWORK.name], "kinds": {path.stem: {"sure 1": 9, "unsure": 9}}, "places": places}), encoding="utf-8")
    answers = {p["id"]: {"answer": "yes" if any(np.hypot(p["y_um"] - y, p["x_um"] - x) < 0.6 for _, y, x in true) else "no"} for p in places}
    answers["p001-again"] = answers["p001"]
    (tmp_path / "answers.json").write_text(json.dumps(answers), encoding="utf-8")
    capsys.readouterr()
    run(monkeypatch, "count", out, tmp_path / "answers.json", "--networks", NETWORK, "--stacks", stacks, "--marks", marks)
    said = capsys.readouterr().out
    first, later = (tuple(map(int, v)) for v in re.findall(rf"{NETWORK.name} from 0.6: right (\d+) %.*?finds (\d+) %", said))
    assert min(first) > 60 and first == later, said  # the same network, as if it came later
    assert "shown twice: 1, the same answer 1 times" in said and re.search(rf"{path.stem}: spines among .*sure 1 \d+ of \d+", said)
    run(monkeypatch, "count", out, tmp_path / "answers.json")  # only the networks that made the choice
    assert re.findall(r"from 0.6: right (\d+) %", capsys.readouterr().out) == [str(first[0])]
    with pytest.raises(SystemExit, match="needs --stacks"):
        run(monkeypatch, "count", out, tmp_path / "answers.json", "--networks", NETWORK)
