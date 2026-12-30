"""The virtual reality of the mice for a participant: how it moves with them, the picture on a flat screen and in the headset, what the headset tells, and its files."""

import copy
import csv
import json
import math
import os
import re
import time
from pathlib import Path

import numpy as np
import pytest
from test_person_stimuli import HERE, ask, headset, page, recorded, until  # noqa: F401: two of them are fixtures

from pyris.engine import person
from pyris.engine.person import settings as s_
from pyris.engine.person import world as w_
from pyris.engine.person.plan import screen_values
from pyris.engine.person.walk import HEAD, Loop, Someone, Walk, eyed, in_headset, on_screen, read, turned
from pyris.engine.person.way import CLOCK, give_time
from pyris.engine.vr.stimuli import GREY
from pyris.engine.vr.tunnels import Tunnel2D

SCREEN = {**s_.PERSON_STIMULI["screen"], **s_.SIMULATED_SCREEN, "gamma": 1.0}


def world(stimulus="tunnel", by=w_.STEADY, **more):
    """Settings; more: of the world, dictionaries only what is different."""
    s = copy.deepcopy(s_.PERSON_STIMULI)
    s.update(show=s_.WORLD_, seed=5, first_after_s=0.0)
    w = s["world"]
    w.update(stimulus=stimulus, by=by, minutes=1.0)
    for k, v in more.items():
        w[k] = {**w[k], **v} if isinstance(v, dict) else v
    s_.check(s)
    return s


OFTEN = {"mismatch": {"on": True, "mean_interval_s": 3.0, "range_s": 1.0, "durations_s": [0.5, 1.0], "only_moving": False}}


def ways(loop, seconds, room=lambda t: (0.0,) * 5, hz=50):
    """[(t, picture, events)]"""
    out = []
    for k in range(round(seconds * hz)):
        picture = loop.step(k / hz, room(k / hz))
        out.append((k / hz, picture, list(loop.told)))
        loop.told.clear()
    return out


# ------------------------------------------------------------------ settings
def test_all_stimuli_of_the_mice_are_there_with_their_options():
    from pyris.engine.vr.settings import STIMULI, VR
    assert tuple(w_.WORDS) == STIMULI
    gone = {"units_per_volt", "right_deg_per_volt", "turn_input", "reward_line", "outputs", "trigger_input", "ready_line", "cm_per_volt"}
    for kind in STIMULI:
        world(kind)
        assert set(VR[kind]) - set(w_.WORLD[kind]) <= gone


@pytest.mark.parametrize("change, words", [
    ({"stimulus": "cave"}, "no stimulus"), ({"by": "train"}, "What moves"), ({"gain": 50.0}, "gain"), ({"lean_full_cm": 2.0}, "Leaning"), ({"tunnel": {"period": 0.0}}, "stripe"),
    ({"mismatch": {"durations_s": []}}, "duration of a mismatch"), ({"lfm": {"conditions": [{"wall": "up", "low": 0.0, "high": 1.0}]}}, "LFM"), ({"tunnel_2d": {"length": 1.0}}, "length"),
    ({"reward": {"tone_hz": 1000.0, "level_db": 99.0}}, "limit")])
def test_what_cannot_be_used(change, words):
    with pytest.raises(ValueError, match=words):
        world(**{"stimulus": "tunnel", "by": w_.STEADY, **change})


def test_a_flat_screen_does_not_know_where_the_person_is():
    for by in w_.NEEDS_HEADSET:
        assert "flat screen" in w_.refused(world(by=by)["world"], False) and not w_.refused(world(by=by)["world"], True)
    assert not w_.refused(world("gratings", w_.WALK)["world"], False)


def test_what_somebody_has_to_know():
    assert any("fall" in x for x in s_.cautions(world()))
    assert "epilepsy" in s_.cautions(world("patches"))[0]
    assert "28.8 m away" in s_.cautions(world("tunnel_2d", w_.WALK))[0]
    assert "far enough" in s_.cautions(world("lfm", w_.WALK, **OFTEN))[0]


# ------------------------------------------------------------------ the closed loop
def test_walking_moves_the_world_as_a_real_room_would():
    s = world("tunnel", w_.WALK, eye_height_m=1.6)
    loop = Loop(Walk(s).plan)
    ways(loop, 2, lambda t: (0.1 * t, 0.5 * t, 0.0, 0.0, 0.0))
    assert loop.along * w_.unit_m(s["world"]) == pytest.approx(0.99) and loop.across * 0.4 == pytest.approx(0.198)
    loop = Loop(Walk(world("tunnel", w_.WALK, gain=3.0)).plan)
    ways(loop, 2, lambda t: (0.1 * t, 0.5 * t, 0.0, 0.0, 0.0))
    assert loop.along * 0.4 == pytest.approx(2.97) and loop.across * 0.4 == pytest.approx(0.198)  # to the side nothing is gained


def test_a_mismatch_stops_the_flow_and_only_while_the_person_moves():
    s = world("tunnel", w_.WALK, mismatch={**OFTEN["mismatch"], "only_moving": True, "durations_s": [1.0], "range_s": 0.0})
    loop = Loop(Walk(s).plan)
    seen = ways(loop, 9, lambda t: (0.0, 0.4 * max(0.0, t - 5), 0.0, 0.0, 0.0))
    begins, ends = (next(t for t, _, told in seen if name in told) for name in ("mismatch", "mismatch ends"))
    assert 5.0 < begins < 6.0 and ends - begins == pytest.approx(1.0, abs=0.021)
    at = {round(t, 2): p["position"] for t, p, _ in seen}
    assert at[round(begins, 2)] == at[round(begins + 0.9, 2)] != at[round(ends + 0.2, 2)]


def test_a_mismatch_can_stop_the_turning_too():
    for turning, angle in ((False, 0.5), (True, 0.0)):
        loop = Loop(Walk(world("tunnel", w_.WALK, mismatch={**OFTEN["mismatch"], "turning": turning, "mean_interval_s": 0.5, "range_s": 0.0, "durations_s": [10.0]})).plan)
        ways(loop, 3, lambda t: (0.0, 0.0, 0.5 * (t > 1), 0.0, 0.0))
        assert loop.heading() == pytest.approx(angle)


def test_leaning_and_the_thumbstick():
    loop = Loop(Walk(world("tunnel", w_.LEAN, speed_m_s=2.0)).plan)
    ways(loop, 1, lambda t: (0.0, 0.03, 0.0, 0.0, 0.0))
    assert loop.along == 0
    ways(loop, 0.02), ways(loop, 0.02)
    loop = Loop(Walk(world("tunnel", w_.LEAN, speed_m_s=2.0)).plan)
    ways(loop, 1.02, lambda t: (0.0, 0.3, 0.0, 0.0, 0.0))
    assert loop.flow[1] == pytest.approx(2.0)
    loop = Loop(Walk(world("tunnel_2d", w_.STICK, speed_m_s=2.0)).plan)
    ways(loop, 1.02, lambda t: (0.0, 0.0, 0.3, 0.0, 1.0))  # the run begins where the person looks
    assert loop.along == pytest.approx(2.0 / 1.6) and loop.across == pytest.approx(0, abs=1e-9)


def test_too_far_from_the_start_it_is_grey_and_stands_still():
    loop = Loop(Walk(world("tunnel", w_.WALK, room_m=1.0)).plan)
    seen = ways(loop, 5, lambda t: (0.0, 0.5 * t if t < 3 else 1.5 - 0.5 * (t - 3), 0.0, 0.0, 0.0))
    assert [e for _, _, told in seen for e in told] == ["Tunnel begins", "too far from the start", "back"]
    assert seen[120][1]["scene"] == GREY and loop.flow[1] == pytest.approx(0.7, abs=0.03)


def test_a_run_ends_at_the_target_and_the_next_begins_where_the_person_looks():
    s = world("tunnel_2d", w_.STICK, speed_m_s=8.0, tunnel_2d={"pause_s": 0.5, "perturbation": {"on": True, "degrees": 30.0, "from": 0.5, "to": 0.5, "probability": 1.0}})
    loop = Loop(Walk(s).plan)
    seen = ways(loop, 6, lambda t: (0.0, 0.0, 3.0 if t > 4 else 0.0, 0.0, 1.0))
    told = [e for _, _, told in seen for e in told]
    assert told[0] == "2D tunnel begins" and told[1].startswith("turned to the") and told[2] == "target reached"
    assert loop.run >= 1 and abs(loop.across) <= Tunnel2D.ACROSS
    reached = next(t for t, _, x in seen if "target reached" in x)
    assert all(p["scene"] == GREY for t, p, _ in seen if reached <= t < reached + 0.49)


def test_a_patch_stands_still_for_the_person_and_stays_on_the_wall():
    s = world("lfm", w_.STEADY, **{"mismatch": {**OFTEN["mismatch"], "mean_interval_s": 1.0, "range_s": 0.0, "durations_s": [1.0]}, "lfm": {"conditions": [{"wall": "left", "low": 0.0, "high": 2.0}]}})
    seen = ways(Loop(Walk(s).plan), 4)
    before = next(a for (_, a, _), (_, b, _) in zip(seen, seen[1:]) if any(b["patch_wall"]))
    during, after = seen[90][1], seen[150][1]
    assert during["patch_wall"] == [-1.0, 0.0, 2.0, 0.0] and during["patch_along"][:2] == [-1.0, 14.0]
    assert during["position"] - during["patch_along"][2] == pytest.approx(before["position"])  # its pattern stays as it was
    assert after["patch_along"][0] < -1.0 and after["position"] > during["position"]


def test_gratings_come_as_for_the_mice_and_the_same_number_gives_the_same_order():
    a, b = Walk(world("gratings")), Walk(world("gratings"))
    assert a.as_json() == b.as_json() and a.as_json() != Walk({**world("gratings"), "seed": 6}).as_json()
    names = [a.plan["pictures"][k]["name"] for _, k in a.plan["times"]]
    assert names[0] == "grey" and set(names[1::2]) <= {f"{d}°" for d in range(0, 360, 45)} and set(names[::2]) == {"grey"}
    noise = Walk(world("sparse_noise", sparse_noise={"total_s": 5.0}))
    assert len(noise.plan["noise"]) == 20 and noise.lasts == 5.0


def walk_file(tmp_path, s, seconds):
    loop, file = Loop(Walk(s).plan), tmp_path / "S1-T1_EEG_walk.csv"
    with open(file, "w", newline="") as f:
        out = csv.writer(f)
        out.writerow(HEAD)
        for k in range(seconds * 50):
            loop.step(k / 50, (0.0, 0.3 * k / 50, 0.1, 0.0, 0.0))
            out.writerow([k / 50, *loop.row(1.6)])
    return file, loop


def test_a_recorded_walk_is_shown_again(tmp_path):
    file, before = walk_file(tmp_path, world("tunnel", w_.WALK, room_m=5.0, **OFTEN), 10)
    s = world("tunnel", w_.REPLAY, replay=str(file), gain=7.0)
    plan = Walk(s)
    assert plan.lasts == pytest.approx(10.0, abs=0.1)
    loop = Loop(plan.plan)
    told = [e for _, _, told in ways(loop, 9.9) for e in told]
    assert loop.flow[1] == pytest.approx(before.flow[1], abs=0.05) and "mismatch, shown again" in told  # not with the gain once more
    for bad in ("", str(tmp_path / "none.csv")):
        with pytest.raises(ValueError, match="walk"):
            read(bad)


# ------------------------------------------------------------------ in the headset
@pytest.fixture(scope="module")
def script():
    """class Loop of the page of the headset, to be run without a browser: script(plan, [[t, room]...]) gives [[picture, events, row]...]"""
    QtQml = pytest.importorskip("PySide6.QtQml")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    text = Path(person.__file__).with_name("headset.html").read_text(encoding="utf-8")
    engine = QtQml.QJSEngine()
    found = engine.evaluate(re.search(r"/\*loop\*/(.*)/\*end of loop\*/", text, re.S)[1] + """
        function go(plan, steps) {
          const l = new Loop(JSON.parse(plan));
          return JSON.stringify(JSON.parse(steps).map(([t, room]) => { const p = l.step(t, room), told = l.told; l.told = []; return [p, told, l.row(1.6), p.scene === undefined ? p : eyed(p, 0.1, 0.2, 0.3)]; }));
        }""")
    assert not found.isError(), found.toString()

    def go(plan, steps):
        out = engine.globalObject().property("go").call([engine.toScriptValue(json.dumps(x)) for x in (plan, steps)])
        assert not out.isError(), out.toString()
        return json.loads(out.toString())
    yield go
    del app


def flat(x):
    """All numbers, by their place."""
    if isinstance(x, dict):
        return {f"{k}.{a}": b for k, v in x.items() for a, b in flat(v).items()}
    if isinstance(x, (list, tuple)):
        return flat(dict(enumerate(x)))
    return {"": x}


CASES = [(kind, w_.STEADY) for kind in w_.WORDS] + [(kind, by) for kind in ("tunnel", "tunnel_2d", "lfm") for by in w_.NEEDS_HEADSET] + [("tunnel", w_.REPLAY)]


@pytest.mark.parametrize("kind, by", CASES)
def test_the_headset_works_it_out_as_python_does(script, tmp_path, kind, by):
    more = {**OFTEN, "flow_gain": {"on": True, "mean_interval_s": 4.0, "range_s": 1.0}, "speed_m_s": 6.0, "sparse_noise": {"total_s": 20.0}}
    more["tunnel_2d"] = {"perturbation": {"on": True, "degrees": 30.0, "from": 0.2, "to": 0.8, "probability": 0.7}, "training": {"on": True, "interval_s": 26.0, "every": 2, "longest": 60.0}}
    more["mismatch"] = {**more["mismatch"], "turning": True, "flow_left": 0.25}
    more["lfm"] = {"next_after": 5.0, "far": 3.0}
    if by == w_.REPLAY:
        more["replay"] = str(walk_file(tmp_path, world("tunnel", w_.WALK, room_m=30.0, **OFTEN), 15)[0])
    plan = json.loads(json.dumps(Walk(world(kind, by, **more)).plan))
    rng, who = np.random.default_rng(1), Someone(plan)
    times = np.round(np.cumsum(rng.choice([1 / 72, 1 / 72, 2 / 72, 0.3], 900, p=[0.6, 0.35, 0.04, 0.01])), 5)
    steps = [[float(t), [float(x) for x in who(t)]] for t in times if t < 19]
    for k, (t, room) in enumerate(steps):
        room[2] += 2.5 * math.sin(t)  # turns round, also behind
        room[0] += 3.0 * (6 < t < 7)  # and once goes too far
    loop = Loop(plan)
    here = []
    for t, room in steps:
        p = loop.step(t, room)
        here.append([p, loop.told, loop.row(1.6), eyed(p, 0.1, 0.2, 0.3) if "scene" in p else p])
        loop.told = []
    there = script(plan, steps)
    assert [x[1] for x in here] == [x[1] for x in there] and sum(len(x[1]) for x in here) > 3
    for a, b in zip(here, there):
        a, b = flat([a[0], a[2], a[3]]), flat([b[0], b[2], b[3]])
        assert a.keys() == b.keys()
        for k in a:
            assert math.isclose(a[k], b[k], abs_tol=1e-6) or abs(abs(a[k] - b[k]) % 360 - 360) < 1e-6, (k, a[k], b[k])


def test_the_headset_gets_the_world_and_tells_the_way(headset):  # noqa: F811
    plan = Walk(world("tunnel", w_.WALK), 3.0)
    ask(headset, said=HERE)
    headset.give(plan, 50.0)
    answer = json.loads(ask(headset, said=HERE)[1])
    assert answer["plan"]["begins"] == 3.0 and answer["plan"]["world"]["by"] == "walk" and answer["plan"]["panel"] == [2.4, 1.35]
    run, row = answer["run"], [53.1, 0.1, 0.2, 1.65, 5.0, 0.5, 0.0, 5.0, 0.0, 0.2, 0, 1]
    look = {"scene": 1, "position": 0.5, "tunnel": [6, 12, 5, 4], "turned": [1, 0, 0, 0, 1, 0, 0, 0, 1], "unknown": "x"}
    said = {**HERE, "run": run, "has": run, "shown": [[0, 53.0, "Tunnel begins"]], "walked": [row, [53.2, *row[1:]]], "look": look}
    for _ in range(2):  # what was not confirmed comes again
        assert ask(headset, said=said)[0] == 200
    assert headset.told() == [(0, 53.0, "Tunnel begins")]
    assert [r[0] for r in headset.walked()] == [53.1, 53.2] and headset.walked() == []
    assert headset.look()["tunnel"] == (6.0, 12.0, 5.0, 4.0) and "unknown" not in headset.look()
    for wrong in ({"walked": [[1.0]]}, {"walked": [["a"] * len(HEAD)]}, {"look": {"tunnel": [1]}}, {"look": {"scene": "x"}}, {"shown": [[1, 53.0, "a\nb"]]}):
        assert ask(headset, said={**said, **wrong})[0] == 400


def test_the_page_of_the_headset_is_complete_and_can_be_packed(headset):  # noqa: F811
    text = ask(headset, "GET", "/")[1].decode()
    assert not re.search(r"/\*(field|scene|patterns)\*/", text) and "precision highp sampler2DArray" in text


# ------------------------------------------------------------------ the picture
@pytest.fixture(scope="module")
def draw():
    moderngl = pytest.importorskip("moderngl")
    try:
        context = moderngl.create_standalone_context(require=330)
    except Exception as error:
        pytest.skip(f"no OpenGL 3.3 here: {error}")
    from pyris.engine.vr.device import Painter
    painter = Painter(context)
    return lambda picture, size=(160, 90): painter.copy(picture, size).astype(float) / 255


def rays(w, h, angle=0.0):
    """Directions of the pixels of SCREEN, first row on top, turned to the left by angle: to the right, ahead, up."""
    x, y = np.meshgrid(((np.arange(w) + 0.5) / w - 0.5) * SCREEN["width_cm"], (0.5 - (np.arange(h) + 0.5) / h) * SCREEN["height_cm"])
    d = SCREEN["distance_cm"]
    return x * math.cos(angle) - d * math.sin(angle), x * math.sin(angle) + d * math.cos(angle), y


@pytest.mark.parametrize("look", [0.0, 60.0])
def test_the_tunnel_is_seen_through_the_screen_from_the_viewing_distance(draw, look):
    """A person 1.6 m tall in a tunnel 4.8 m wide: each pixel shows the place of the wall behind it."""
    plan = Walk(world("tunnel", look_deg=look, tunnel={"half_width": 6.0, "height": 12.0, "period": 5.0}))
    loop = Loop(plan.plan)
    for t in (0.0, 0.1, 0.2):
        picture = loop.step(t)
    along = loop.flow[1]
    assert along == pytest.approx(0.2)
    seen = draw(on_screen(plan, loop, picture, screen_values(SCREEN)), (480, 270))
    right, ahead, up = rays(480, 270, -math.radians(look))
    t = 2.4 / np.maximum(abs(right), 1e-6)  # m
    height, place = 1.6 + t * up, along + t * ahead
    wall = np.where((height < 0) | (height > 4.8), 0.0, 0.5 + 0.5 * np.sin(2 * np.pi * place / 2.0))
    clear = (abs(place) < 9) & (abs(height) > 0.1) & (abs(height - 4.8) > 0.1)  # stripes finer than a pixel fade
    assert clear.mean() > 0.2 and abs(seen - wall)[clear].max() < 0.08


def test_an_eye_beside_the_middle_of_the_head_sees_it_from_there(draw):
    plan = Walk(world("lfm"))
    loop = Loop(plan.plan)
    picture = loop.step(0.0)
    middle = {**picture, "position": 0.5, "pose": [0.25, 0.0], "tunnel": [3.0, 4.0, 16.0, 2.1]}
    a, b = (draw(in_headset(plan, {**p, "turned": turned(0.3)})) for p in (middle, eyed(picture, 0.25, 0.5, 0.1)))
    np.testing.assert_array_equal(a, b)
    assert a.std() > 0.1


def test_a_patch_has_its_angles_on_the_screen(draw):
    """A radius of 1 unit, 3 units away: 18.4 degrees, wherever the person sits."""
    plan = Walk(world("patches", patches={"right_deg": 0.0, "standing_between": True, "radius": 0.5, "conditions": [{"direction_deg": 0.0}]}, background=0))
    loop = Loop(plan.plan)
    seen = draw(on_screen(plan, loop, loop.step(0.0), screen_values(SCREEN)), (320, 180))
    right, ahead, up = rays(320, 180)
    away = np.degrees(np.arctan2(np.hypot(right, up), ahead))
    edge = math.degrees(math.atan(0.5 / 3))
    assert seen[away > edge + 0.5].max() == 0 and seen[away < edge - 0.5].mean() > 0.3


def test_the_noise_is_the_one_of_the_plan(draw):
    plan = Walk(world("sparse_noise", sparse_noise={"total_s": 5.0}, look_deg=-90.0))
    loop = Loop(plan.plan)
    a, b = (draw(on_screen(plan, loop, loop.step(t), screen_values(SCREEN))) for t in (0.0, 0.3))
    assert loop.k == 1 and (a != b).any() and np.isin(np.round(a[a.shape[0] // 2] * 255), (0, 105, 128, 255)).mean() > 0.8


# ------------------------------------------------------------------ with a recording
def test_a_recording_has_the_mismatches_and_the_way(tmp_path):
    s = world("tunnel", w_.STICK, minutes=0.06, speed_m_s=2.0, mismatch={"on": True, "mean_interval_s": 1.0, "range_s": 0.2, "durations_s": [0.4]})
    e = recorded(tmp_path, {**s, "first_after_s": 0.3, "seed": 0})
    try:
        until(lambda: not (e.starting or e.person.starting))
        e.listen()
        time.sleep(1.5)  # the second before the start is recorded too
        e.record()
        until(lambda: e.recordings)
        e.settle()
        assert e.recordings[0]["status"] == "Saved", e.recordings[0]["problems"]
        with open(next(tmp_path.rglob("*_events.csv"))) as f:
            events = [(float(r["time_s"]), r["name"]) for r in csv.DictReader(f)
                      if r["kind"] == "marker" and not r["name"].startswith("S  ")]  # those are of the simulated amplifier, one each second
        halts = [t for t, name in events if name == "mismatch"]
        assert events[0][1] == "Tunnel begins" and halts
        file = next(tmp_path.rglob("*_walk.csv"))
        assert file.name == f"{e.recordings[0]['base']}_EEG_walk.csv"
        with open(file) as f:
            rows = list(csv.DictReader(f))
        assert tuple(rows[0]) == (*HEAD, CLOCK) and len(rows) > 60
        began = [float(b["time_s"]) for a, b in zip(rows, rows[1:]) if a["mismatch"] == "0" and b["mismatch"] == "1"]
        assert began == pytest.approx(halts, abs=0.02)
        about = json.loads(next(tmp_path.rglob("*_ephys.json")).read_text())
        assert about["settings"]["person_stimuli"]["world"]["stimulus"] == "tunnel" and about["stimuli_for_the_person"]["number_of_the_order"] == e.person.plan["seed"]
        again = Walk({**s, "world": {**s["world"], "by": w_.REPLAY, "replay": str(file)}})
        assert again.lasts > 3 and any(r[3] for r in again.plan["replay"])
    finally:
        e.shutdown()


def test_the_way_keeps_the_clock_if_its_events_are_not_there(tmp_path):
    way, events = tmp_path / "a_walk.csv", tmp_path / "a_events.csv"
    way.write_text(f"{CLOCK},x\n100.0,1\n101.0,2\n104.0,3\n")
    events.write_text('sample,time_s,kind,name,value,unit\n10,2.0,marker,"a",0,Stimulus\n20,3.0,marker,"b",0,Stimulus\n')
    before = way.read_text()
    assert "keeps the clock" in give_time(way, events, [(100.0, "c")]) and way.read_text() == before
    assert give_time(way, events, [(90.0, "b"), (100.5, "a"), (101.5, "b")]) == ""
    assert [row.split(",")[0] for row in way.read_text().splitlines()] == ["time_s", "1.5000", "2.5000", "5.5000"]


# ------------------------------------------------------------------ the page
def test_the_page_has_the_options_of_each_stimulus(page):  # noqa: F811
    p, person = page, page.engine.person
    p.show_.changed.emit("show", s_.WORLD_)
    w = p.world
    for kind in w_.WORDS:
        w.kind.changed.emit("stimulus", kind)
        assert person.settings["world"]["stimulus"] == kind and [k for k, f in w.forms.items() if not f.isHidden()] == [kind]
    assert p.conditions_panel.isHidden() and not w.moving.isHidden()
    w.kind.changed.emit("stimulus", "wall_patches")
    w.forms["wall_patches"].changed.emit("gap_s 0", 9.0)
    assert person.settings["world"]["wall_patches"]["gap_s"] == [9.0, 9.0]
    w.table.item(1, 1).setText("2.5")
    assert person.settings["world"]["wall_patches"]["conditions"][1]["near"] == 2.5
    w.table.item(1, 1).setText("")
    assert "near" not in person.settings["world"]["wall_patches"]["conditions"][1]
    w.table.item(1, 0).setText("top")
    assert person.settings["world"]["wall_patches"]["conditions"][1]["wall"] == "right" and w.table.item(1, 0).text() == "right"
    n = w.table.rowCount()
    w.add_btn.click()
    assert w.table.rowCount() == n + 1
    w.remove_btn.click()
    assert w.table.rowCount() == n
    w.mismatch.changed.emit("mismatch durations_s", "0.5, 2")
    assert person.settings["world"]["mismatch"]["durations_s"] == [0.5, 2.0]
    p.show_.changed.emit("show", s_.TRIALS)
    assert not p.conditions_panel.isHidden() and w.options.isHidden()
