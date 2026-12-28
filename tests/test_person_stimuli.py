"""The stimuli for a participant: their order and times, what is refused, the pictures, the sound card and the headset (both imitated), and their events in a recording."""

import copy
import csv
import http.client
import json
import ssl
import sys
import time
import types

import numpy as np
import pytest
from test_human_eeg import settings as eeg

from pyris.drivers.person_screen.headset import Headset
from pyris.drivers.person_sound.sound_card import SoundCard
from pyris.engine.ephys.engine import EphysEngine
from pyris.engine.person import plan as plans
from pyris.engine.person import settings as s_
from pyris.engine.person.device import sounds_of, tone


def protocol(name, **more):
    return {**s_.with_protocol(s_.PERSON_STIMULI, name), **more}


# ------------------------------------------------------------------ order and times
@pytest.mark.parametrize("name", s_.PROTOCOLS)
def test_each_protocol_makes_a_plan(name):
    s = protocol(name, seed=7)
    s_.check(s)
    p, again = plans.make(s), plans.make(s)
    assert len(p) == s["trials"] and p.seed == 7
    np.testing.assert_array_equal(p.which, again.which)
    np.testing.assert_array_equal(p.begins, again.begins)
    long, gaps = p.ends - p.begins, p.begins[1:] - p.ends[:-1]
    assert s["trial_s"][0] - 1e-9 <= long.min() and long.max() <= s["trial_s"][1] + 1e-9
    assert s["gap_s"][0] - 1e-9 <= gaps.min() and gaps.max() <= s["gap_s"][1] + 1e-9
    assert p.begins[0] == s["first_after_s"]


def test_without_a_number_each_order_is_another_one_and_it_is_told():
    s = protocol("Gratings, contrast")
    a, b = plans.make(s), plans.make(s)
    assert a.seed != b.seed and (a.which != b.which).any()
    np.testing.assert_array_equal(plans.make({**s, "seed": a.seed}).which, a.which)


def test_an_oddball_has_its_share_and_enough_standards_before_each_rare_one():
    s = protocol("Sound oddball")
    p = plans.make(s)
    rare = np.flatnonzero(p.which)
    assert len(rare) == 100 and rare[0] >= 5 and np.diff(rare).min() > 5


def test_blocks_have_every_condition_once_and_breaks_come_between():
    s = protocol("Gratings, contrast", trials=20, block=10, break_s=30.0, gap_s=[1.0, 1.0])
    p = plans.make(s)
    assert all(sorted(p.which[k:k + 5]) == [0, 1, 2, 3, 4] for k in range(0, 20, 5))
    gaps = p.begins[1:] - p.ends[:-1]
    assert np.isclose(gaps[9], 31) and np.isclose(np.delete(gaps, 9), 1).all()


# ------------------------------------------------------------------ what is refused
@pytest.mark.parametrize("change, words", [
    ({"trial_s": [3.0, 2.0]}, "longest"), ({"trials": 0}, "number of trials"), ({"conditions": []}, "no condition"), ({"grey": 0.8}, "contrast can be 25%"),
    ({"conditions": [{**s_.CONDITION, "name": "a"}] * 2}, "name of its own"), ({"order": "oddball"}, "two conditions"),
    ({"conditions": [{**s_.CONDITION, "name": "a", "tone_hz": 1000.0, "level_db": 90.0}]}, "above the limit"),
    ({"sound": {**s_.PERSON_STIMULI["sound"], "limit_db": 120.0}}, "limit"), ({"conditions": [{**s_.CONDITION, "name": "a", "colour": 1}]}, "colour")])
def test_what_cannot_be_used(change, words):
    with pytest.raises(ValueError, match=words):
        s_.check({**copy.deepcopy(s_.PERSON_STIMULI), **change})


def test_no_size_without_the_measures_and_no_sound_without_a_calibration():
    with pytest.raises(ValueError, match="width of the picture, height of the picture, viewing distance"):
        s_.screen_of(s_.PERSON_STIMULI, False)
    c, sound = {**s_.CONDITION, "name": "a", "tone_hz": 1000.0, "level_db": 60.0}, s_.PERSON_STIMULI["sound"]
    with pytest.raises(ValueError, match="Measure it at the ear"):
        s_.amplitude(c, sound)
    assert s_.amplitude(c, {**sound, "full_scale_db": 80.0}) == pytest.approx(0.1)
    with pytest.raises(ValueError, match="more than can be given"):
        s_.amplitude(c, {**sound, "full_scale_db": 50.0})


def test_flicker_is_cautioned():
    assert not s_.cautions(protocol("Checkerboard")) and not s_.cautions(protocol("Sound oddball"))
    s = protocol("Checkerboard")
    s["conditions"][0]["reversal_hz"] = 10.0
    assert "epilepsy" in s_.cautions(s)[0]


# ------------------------------------------------------------------ the pictures
def seen(s, t, size=(961, 541), **screen):
    s = {**s, "screen": {**s["screen"], **screen}}
    return plans.look({**plans.screen_values(s_.screen_of(s, True)), **plans.dot_of(s), **plans.make(s).picture(t)}, size)


def test_sizes_are_right_for_the_viewing_distance():
    s = protocol("Checkerboard", dot="none", first_after_s=0.0)
    s["conditions"][0].update(size_deg=10.0, check_deg=0.5)
    for distance in (60.0, 120.0):
        x = np.flatnonzero((seen(s, 0.1, distance_cm=distance)[270] != seen(s, 0.1, distance_cm=distance)[0, 0]).any(1))
        assert (x[-1] - x[0] + 1) * 53 / 961 == pytest.approx(2 * distance * np.tan(np.radians(5)), abs=0.12)


def test_the_grey_is_the_mean_luminance_and_a_trial_turns_the_checks_over():
    s = protocol("Checkerboard", dot="none", first_after_s=1.0, trial_s=[1.0, 1.0])
    first, second, before = seen(s, 1.5)[270, ::7, 0], seen(s, 2.5)[270, ::7, 0], seen(s, 0.5)
    assert set(np.unique(first)) == {0, 255} and (first.astype(int) + second == 255).all()
    assert abs(before[0, 0] / 255 - 0.5 ** (1 / 2.2)).max() < 0.003 and (before == before[0, 0]).all()


def test_the_field_for_the_light_sensor():
    s = protocol("Left and right half", first_after_s=0.0)
    on = seen(s, 0.1, sensor="upper right")
    assert (on[2, -3] == 255).all() and (seen(s, 0.7, sensor="upper right")[2, -3] == 0).all() and (on[-3, -3] == on[-3, 3]).all()


def test_the_shader_draws_the_same():
    moderngl = pytest.importorskip("moderngl")
    from pyris.engine.person.device import Painter
    try:
        context = moderngl.create_standalone_context(require=330)
    except Exception:
        pytest.skip("no OpenGL here")
    painter, target = Painter(context), context.simple_framebuffer((480, 270), components=3)
    for name in s_.PROTOCOLS:
        s = protocol(name)
        s["screen"].update(sensor="lower left", eye_up_cm=2.0)
        p = plans.make(s)
        picture = {**plans.screen_values(s_.screen_of(s, True)), **plans.dot_of(s), **p.picture(p.begins[1] + 0.01)}
        painter.draw(target, picture)
        drawn = np.frombuffer(target.read(components=3, alignment=1), np.uint8).reshape(270, 480, 3)[::-1]
        assert (abs(drawn.astype(int) - plans.look(picture, (480, 270))).max(2) > 12).mean() < 0.06, name  # only at the edges


# ------------------------------------------------------------------ sound
def test_a_tone_rises_and_falls_and_the_pulse_is_in_the_other_channel():
    y = tone(1000.0, 50.0, 0.5, 5.0, 48000)
    assert len(y) == 2400 and abs(y).max() == pytest.approx(0.5, abs=0.001) and abs(y[:5]).max() < 0.001 and abs(y[-5:]).max() < 0.001
    s = protocol("Sound oddball", trials=20)
    s["sound"] = {**s["sound"], "full_scale_db": 85.0, "pulse": "right"}
    p = plans.make(s)
    made = sounds_of(p, 100.0, 48000)
    assert len(made) == 20 and made[3][1] == pytest.approx(100 + p.begins[3])
    assert set(np.unique(made[0][2][:, 1])) == {0, 1} and made[0][2][:, 1].sum() == 480 and abs(made[0][2][:, 0]).max() == pytest.approx(0.1, abs=0.001)


def card(monkeypatch):
    class Stream:
        def __init__(self, callback, **_):
            Stream.callback = staticmethod(callback)

        start = stop = close = lambda self: None
    module = types.SimpleNamespace(OutputStream=Stream, PortAudioError=OSError, query_devices=lambda *_: {"default_samplerate": 48000.0, "index": 0, "name": "Imitated"})
    monkeypatch.setitem(sys.modules, "sounddevice", module)
    cfg = eeg(["EEG1"])
    d = SoundCard(cfg)
    assert d.open() == "Imitated, 48000 Hz"
    return d, Stream.callback


def test_a_sound_is_put_at_the_sample_of_its_time(monkeypatch):
    d, callback = card(monkeypatch)
    now = [500.0]
    monkeypatch.setattr("pyris.drivers.person_sound.sound_card.time", types.SimpleNamespace(perf_counter=lambda: now[0]))
    d.give([(0, 500.05, np.ones((600, 2), np.float32) / 2), (1, 499.9, np.ones((10, 2), np.float32))][::-1])
    out, whole = np.zeros((480, 2), np.float32), []
    for _ in range(12):
        callback(out, 480, types.SimpleNamespace(outputBufferDacTime=1.02, currentTime=1.0), None)
        whole.append(out.copy())
        now[0] += 0.01
    whole = np.concatenate(whole)[:, 0]
    assert whole[:10].tolist() == [1] * 10 and np.flatnonzero(whole == 0.5)[0] == round(0.03 * 48000) and (whole == 0.5).sum() == 600
    told = dict(d.told())
    assert told[0] == pytest.approx(500.05, abs=1e-4) and told[1] == pytest.approx(500.02, abs=1e-4)
    assert "1 sounds came late" in d.problem() and not d.problem()
    d.give([(0, now[0] + 0.03, np.ones((600, 2), np.float32))])
    d.stop()
    callback(out, 480, types.SimpleNamespace(outputBufferDacTime=1.02, currentTime=1.0), None)
    assert not out.any()
    d.close()


# ------------------------------------------------------------------ the headset
@pytest.fixture
def headset(monkeypatch, tmp_path):
    from pyris.engine.twophoton import headset as link
    monkeypatch.setattr(link, "PORT", 28443)
    monkeypatch.setattr(Headset, "HOST", "127.0.0.1")
    monkeypatch.setattr(Headset, "FOLDER", tmp_path)
    cfg = eeg(["EEG1"])
    cfg["person_stimuli"]["sound"]["full_scale_db"] = 90.0
    d = Headset(cfg)
    d.open()
    yield d
    d.close()


def ask(d, method="POST", path="/tell", said=None, code=None, body=None):
    c = http.client.HTTPSConnection("127.0.0.1", d.port, timeout=10, context=ssl._create_unverified_context())
    try:
        c.request(method, path, body if body is not None else json.dumps(said) if said else None, {"X-Code": d.code if code is None else code})
        r = c.getresponse()
        return r.status, r.read()
    finally:
        c.close()


HERE = {"there": "vr", "run": 0, "has": 0, "shown": [], "off_ms": 1.4, "hz": 90.0, "late": 0}


def test_the_headset_gets_the_plan_and_tells_what_it_showed(headset):
    status, page = ask(headset, "GET", "/")
    assert status == 200 and b"/*field*/" not in page and b"http://" not in page.replace(b"http://www.w3.org", b"")
    plan = plans.make(protocol("Sound oddball", trials=10))
    with pytest.raises(RuntimeError, match="nobody is in the headset"):
        headset.give(plan, 50.0)
    before = time.perf_counter()
    status, answer = ask(headset, said=HERE)
    assert status == 200 and before < json.loads(answer)["now"] < time.perf_counter() and "plan" not in json.loads(answer)
    assert headset.words() == ("ok", "In the headset, 90 Hz. Its clock is known to 2 ms")
    headset.cfg["person_stimuli"]["sound"]["full_scale_db"] = 90.0
    plan.settings["sound"]["full_scale_db"] = 90.0
    headset.give(plan, 50.0)
    answer = json.loads(ask(headset, said=HERE)[1])
    assert answer["start"] == 50.0 and answer["plan"]["which"] == plan.which.tolist() and answer["plan"]["levels"][0] == pytest.approx(10 ** (-25 / 20))
    run = answer["run"]
    for shown in ([[0, 55.01]], [[0, 55.01], [1, 55.6]]):  # what was not confirmed comes again
        ask(headset, said={**HERE, "run": run, "has": run, "shown": shown})
    assert headset.told() == [(0, 55.01), (1, 55.6)] and headset.told() == []
    ask(headset, said={**HERE, "run": run - 1, "has": run, "shown": [[2, 56.0]]})  # of a run before
    assert headset.told() == []


def test_nobody_else_can_tell_the_headset_anything(headset):
    good, wrong = headset.code, "000000" if headset.code != "000000" else "111111"
    assert ask(headset, "GET", "/etc/passwd")[0] == 404 and ask(headset, path="/other", said=HERE)[0] == 404
    assert ask(headset, body="{}")[0] == 400 and ask(headset, said={**HERE, "shown": [["a", 1]]})[0] == 400
    for _ in range(headset._link.WRONG):
        assert ask(headset, said=HERE, code=wrong)[0] == 403
    assert ask(headset, said=HERE, code=good)[0] == 403 and headset.words()[0] == "error"
    headset.do("code")
    assert ask(headset, said=HERE)[0] == 200


def test_an_answer_to_a_wrong_address_ends_cleanly(headset):
    """What was sent has to be read first: else the connection is reset, and on Windows the answer can be lost with it."""
    import socket
    with ssl._create_unverified_context().wrap_socket(socket.create_connection(("127.0.0.1", headset.port), timeout=10)) as c:
        c.sendall(b"POST /other HTTP/1.1\r\nHost: x\r\nContent-Length: 90\r\n\r\n")
        c.sendall(b" " * 90)
        assert c.recv(4096).startswith(b"HTTP/1.1 404")
        time.sleep(0.3)
        assert socket.socket.recv(c, 1) == b""  # below the encryption, which does not tell a reset


# ------------------------------------------------------------------ with a recording
def recorded(tmp_path, s):
    cfg = eeg([f"EEG{k}" for k in range(1, 5)])
    cfg["hardware"].update(person_screen="simulated", person_sound="simulated")
    cfg.update(_simulate=True, save_folder=str(tmp_path / "raw"), records_folder=str(tmp_path / "rec"), test_stack_id_folder=str(tmp_path / "ids"), mouse_folder_local=str(tmp_path / "m"),
               person_stimuli=s)
    return EphysEngine(cfg)


def until(true, seconds=40):
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end
        time.sleep(0.02)


def test_a_recording_has_each_trial_and_ends_after_the_last_one(tmp_path):
    e = recorded(tmp_path, protocol("Left and right half", trials=6, first_after_s=0.5, gap_s=[0.2, 0.3], trial_s=[0.2, 0.2]))
    try:
        until(lambda: not (e.starting or e.person.starting))
        e.listen()
        time.sleep(1.5)  # the second before the start is recorded too
        e.record()
        until(lambda: e.recordings)
        e.settle()
        p = e.person
        assert e.recordings[0]["status"] == "Saved", e.recordings[0]["problems"]
        assert [k for k, *_ in p.shown] == list(range(6)) and not p.showing
        assert max(abs(at - p.start_at - p.plan["begins"][k]) for k, at, _ in p.shown) < 0.1
        with open(next((tmp_path / "rec").rglob("*_events.csv"))) as f:
            rows = [r for r in csv.DictReader(f) if r["kind"] == "marker" and r["unit"] == "Stimulus" and r["name"] in ("left", "right")]
        assert [r["name"] for r in rows] == [p.plan["names"][k] for k in p.plan["which"]]
        apart = np.diff([float(r["time_s"]) for r in rows]) - np.diff(p.plan["begins"])
        assert abs(apart).max() < 0.1
        assert json.loads(next((tmp_path / "rec").rglob("*_ephys.json")).read_text())["settings"]["person_stimuli"]["protocol"] == "Left and right half"
    finally:
        e.shutdown()
    assert not p.process.is_alive()


def test_the_recording_goes_on_without_stimuli_that_cannot_be_shown_or_were_stopped(tmp_path):
    e = recorded(tmp_path, protocol("Checkerboard", trials=50, first_after_s=0.1))
    p = e.person
    try:
        until(lambda: not (e.starting or p.starting))
        e.listen()
        time.sleep(1.5)  # the second before the start is recorded too
        e.record()
        until(lambda: p.shown)
        p.stop()
        until(lambda: not p.showing)
        time.sleep(0.3)
        assert e.state == "recording"
        p.process.kill()
        until(lambda: p.ended)
        assert e.state == "recording" and "goes on" in " ".join(str(line) for line in e.log)
        with pytest.raises(RuntimeError, match="Restart pyRIS"):
            p.start()
        e.end_recording()
        until(lambda: e.recordings)
        assert e.recordings[0]["status"] == "Saved", e.recordings[0]["problems"]
    finally:
        e.shutdown()


# ------------------------------------------------------------------ the page
@pytest.fixture
def page(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets
    from pyris.gui.ephys.person_page import PersonPage
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    said = []
    cfg = eeg(["EEG1"])
    cfg["hardware"].update(person_screen="simulated", person_sound="simulated")

    class Person(types.SimpleNamespace):
        settings = property(lambda self: self.cfg["person_stimuli"])
    person = Person(headset=False, world=False, starting=False, showing=False, ended=False, errors={}, problem="", plan={}, shown=[], numbers=[0, 0, 0], address={}, words=("idle", ""), cfg=cfg)

    def change(sections):
        try:
            s_.check(sections["person_stimuli"])
        except ValueError as error:
            said.append(str(error))
            return
        cfg.update(sections)
    w = PersonPage(types.SimpleNamespace(cfg=cfg, person=person), change, said.append)
    w.said = said
    yield w
    w.deleteLater()


def test_the_page_changes_the_settings(page):
    s = lambda: page.person.settings  # noqa: E731
    page.protocol.setCurrentIndex(page.protocol.findData("Gratings, contrast"))
    page.protocol.activated.emit(0)
    assert [c["name"] for c in s()["conditions"]] == ["5%", "10%", "20%", "40%", "80%"] and page.table.rowCount() == 5
    page.table.selectRow(2)
    page.lines.inputs["contrast"].setValue(30)
    assert s()["conditions"][2]["contrast"] == pytest.approx(0.3) and s()["conditions"][1]["contrast"] == 0.1
    page.add_btn.click()
    assert [c["name"] for c in s()["conditions"]][3] == "20% 2" and page.at == 3
    page.remove_btn.click()
    assert len(s()["conditions"]) == 5
    page.times.inputs["trial_s 0"].setValue(2.0)
    assert s()["trial_s"] == [2.0, 2.0]  # the longest goes along
    page.screen.inputs["distance_cm"].setValue(80)
    assert s()["screen"]["distance_cm"] == 80
    page.screen.inputs["distance_cm"].setValue(0)
    assert s()["screen"]["distance_cm"] is None
    page.look.inputs["grey"].setValue(90)
    assert page.said and "contrast can be" in page.said[-1] and page.look.inputs["grey"].value() == 50


def test_the_page_shows_only_what_counts(page):
    hidden = lambda f, key: f.cells[key].isHidden()  # noqa: E731
    assert hidden(page.lines, "cycles_per_deg") and not hidden(page.lines, "check_deg") and hidden(page.order, "rare") and hidden(page.tone, "level_db")
    page._set(**s_.with_protocol(page.person.settings, "Sound oddball"))
    assert page.lines.isHidden() and not hidden(page.order, "rare") and not hidden(page.tone, "level_db")
    page.person.headset, page.person.address = True, {"addresses": ["https://192.0.2.1:8443"], "port": 8443, "code": "012345"}
    page.update_state()
    assert page.screen_panel.isHidden() and not page.headset_panel.isHidden() and page.code.text() == "012345"
    page.person.showing = True
    page.update_state()
    assert not page.protocol.isEnabled() and page.stop_btn.isEnabled() and not page.start_btn.isEnabled()
