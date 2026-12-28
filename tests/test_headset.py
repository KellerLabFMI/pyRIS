"""The hologram for a VR headset: the points that are sent, the connection, and the window. The page itself was tried in an emulated headset only."""

import base64
import gzip
import http.client
import json
import os
import ssl
import threading
import time
from dataclasses import replace

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pyris.engine.twophoton import headset, hologram, render
from pyris.engine.twophoton.hologram import Look
from test_hologram import ABOVE, GREEN, RED, balls, recording, viewer  # noqa: F401


def shown(*scenes, colors=(GREEN, RED), look=Look(), by_depth=None, **more):
    channels = (headset.Channel(f"ch{k}", f"PMT {k + 1}", scene, colors[k % len(colors)], (0.3, 1.0)) for k, scene in enumerate(scenes))
    return headset.Shown(tuple(channels), look, by_depth, ABOVE, "S1", **more)


def where(points) -> np.ndarray:
    """(x, y, z) of the middle of what is bright, as parts of the stack."""
    z, y, x = np.nonzero(points > 40)
    return (np.array([x.mean(), y.mean(), z.mean()]) + 0.5) / points.shape[::-1]


def test_the_points_are_where_the_channels_have_them():
    upper, lower = balls((8, 20, 60)), balls((32, 45, 20))
    (points,), _ = headset.points(shown(upper, lower))
    assert points.shape == (40, 60, 80, 2) and points.dtype == np.uint8
    assert np.allclose(where(points[..., 0]), (0.75, 1 / 3, 0.2), atol=0.03) and np.allclose(where(points[..., 1]), (0.25, 0.75, 0.8), atol=0.03)
    z, y, x = (upper.points[-1][::-1] + np.array(points.shape[:3]) / 2).astype(int)
    assert points[z, y, x, 0] == upper.values[-1]  # as they are: contrast comes in the headset
    # from the fifth channel on there is a second volume
    (one, two), blocks = headset.points(shown(*[upper] * 4, lower))
    assert [b.shape[3] for b in blocks] == [4, 1] and np.array_equal(one[..., 3], points[..., 0]) and np.array_equal(two[..., 0], points[..., 1])
    (three,), _ = headset.points(shown(upper, lower, upper))  # the graphics chip has no 3 at a time
    assert three.shape == (40, 60, 80, 4) and np.array_equal(three[..., :2], points) and not three[..., 3].any()
    assert headset.points(shown())[0][0].shape == (1, 1, 1, 1)  # no channel is ticked


def test_a_block_knows_the_brightest_point_in_and_right_beside_it():
    (points,), (blocks,) = headset.points(shown(balls((8, 20, 60))))
    b, padded = headset.BLOCK, np.pad(points, [(1, 1)] * 3 + [(0, 0)])
    assert blocks.shape == (10, 15, 20, 1) and blocks.flags.c_contiguous
    for z, y, x in np.ndindex(blocks.shape[:3]):
        assert np.array_equal(blocks[z, y, x], padded[z * b:z * b + b + 2, y * b:y * b + b + 2, x * b:x * b + b + 2].max(axis=(0, 1, 2)))


def test_a_large_stack_gets_coarser(monkeypatch):
    whole = shown(balls((8, 20, 60), (32, 45, 20)))
    monkeypatch.setattr(headset, "LONGEST", 40)
    (points,), _ = headset.points(whole)
    assert points.shape == (20, 30, 40, 1)
    monkeypatch.setattr(headset, "MOST", 3000)
    (small,), _ = headset.points(whole)
    assert small[..., 0].size <= 3000 and small.any()
    assert np.allclose(where(small[..., 0]), where(points[..., 0]), atol=0.05)


def test_new_points_only_for_other_channels():
    one = shown(balls((8, 20, 60)), balls((32, 45, 20)))
    other = replace(one, look=Look("solid"), turn=render.turned(10, 0), channels=tuple(replace(c, limits=(0.1, 0.5), colors=RED) for c in one.channels))
    assert one.same_points(other) and one.tables != other.tables
    assert not one.same_points(None) and not one.same_points(replace(one, channels=one.channels[:1]))
    ramp = np.zeros((256, 3))
    assert len(one.tables) == 2 * 768 and len(replace(one, by_depth=ramp).tables) == 3 * 768 and one.tables[255 * 3:768] == bytes(GREEN)
    bars = headset.histogram(one.channels[0].scene)
    assert len(bars) == headset.BARS and max(bars) == 100


def test_a_wish_is_looked_at_before_it_is_taken():
    def of(**what):
        return headset.wish_in(json.dumps(what).encode())
    assert of(done=3, way="solid", channels={"a": [0.2, 0.7, 1.5], "b": None}) == {"done": 3, "way": "solid", "channels": {"a": (0.2, 0.7, 1.5), "b": None}}
    assert of(done=3) == {"done": 3, "channels": {}}
    assert of(done=1, channels={"a": [0.9, 0.1, 1000]})["channels"]["a"] == pytest.approx((0.9, 0.92, 10))
    assert of(done=1, choices={"sharp": True})["choices"] == {"sharp": True}
    for bad in ({}, {"done": "1"}, {"done": 1, "choices": [1]}, {"done": 1, "choices": {"sharp": 1}}, {"done": 1, "way": "other"}, {"done": 1, "channels": [1]}, {"done": 1, "channels": {"a": [1, 2]}},
                {"done": 1, "channels": {"a": ["x", 1, 1]}}, {"done": 1, "channels": {"a": [float("nan"), 1, 1]}}):
        with pytest.raises(ValueError):
            of(**bad)
    for bad in (b"", b"[1]", b"\xff"):
        with pytest.raises(ValueError):
            headset.wish_in(bad)


# ---------------------------------------------------------------------- the connection
@pytest.fixture
def offer(tmp_path):
    o = headset.Offer({"text": "#010203"}, tmp_path, "127.0.0.1", 0)
    yield o
    o.close()


def ask(o, path, code=None, body=None):
    c = http.client.HTTPSConnection("127.0.0.1", o.port, timeout=20, context=ssl._create_unverified_context())
    c.request("GET" if body is None else "POST", path, body, headers={"X-Code": o.code if code is None else code})
    r = c.getresponse()
    try:
        return r, r.read()
    finally:
        c.close()


def test_many_wrong_codes_at_the_same_time(offer, monkeypatch):
    """Each is counted before the next one is looked at."""
    looked, real = [], headset.secrets.compare_digest
    monkeypatch.setattr(headset.secrets, "compare_digest", lambda a, b: looked.append(a) or time.sleep(0.05) or real(a, b))
    wrong = f"{(int(offer.code) + 1) % 10 ** 6:06d}"
    threads = [threading.Thread(target=ask, args=(offer, "/state", wrong)) for _ in range(3 * headset.WRONG)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(looked) == offer.wrong == headset.WRONG and offer.blocked()


def test_the_page_and_the_code(offer, tmp_path):
    r, page = ask(offer, "/", "")
    assert r.status == 200 and b"--text: #010203;" in page and b"/*" + b"text*/" not in page
    assert "connect-src 'self'" in r.headers["Content-Security-Policy"] and r.headers["Cache-Control"] == "no-store"
    offer.show(shown(balls((8, 20, 60))))
    wrong = f"{(int(offer.code) + 1) % 10 ** 6:06d}"
    for path in ("/state", "/points"):
        r, said = ask(offer, path, wrong)
        assert r.status == 403 and json.loads(said) == {"error": "code"}
    assert ask(offer, "/wish", wrong, '{"done": 1}')[0].status == 403 and offer.take_wishes() is None
    assert not offer.connected() and offer.wrong == 3 and ask(offer, "/../rig.yaml")[0].status == 404
    for _ in range(headset.WRONG):
        ask(offer, "/state", wrong)
    assert offer.blocked() and ask(offer, "/state")[0].status == 403  # the right one does not help any more
    again = headset.Offer({}, tmp_path, "127.0.0.1", 0)
    try:
        assert ask(again, "/state")[0].status == 200
        assert ssl.get_server_certificate(("127.0.0.1", again.port)) == ssl.get_server_certificate(("127.0.0.1", offer.port))  # the headset need not ask again
    finally:
        again.close()


def test_the_points_arrive_and_the_look_follows(offer):
    def state(has):
        return json.loads(ask(offer, f"/state?{has}")[1])
    assert state("-1.-1") == {"waits": False}  # nothing is shown yet
    first = shown(balls((8, 20, 60)), look=Look("through", depths=(0.0, 0.5), cut=(0.0, 0.0, 1.0, 3.0)))
    offer.show(first)
    now = state("-1.-1")
    assert now["way"] == "through" and now["depths"] == [0, 0.5] and now["cut"] == [0, 0, 1, 3] and now["name"] == "S1" and now["box"] == [80, 60, 40]
    assert now["channels"] == [{"key": "ch0", "name": "PMT 1", "low": 0.3, "high": 1, "gamma": 1, "auto": True}] and base64.b64decode(now["tables"]) == first.tables
    assert offer.connected() and not offer.loaded()
    r, data = ask(offer, "/points")
    about, (points, blocks), data = json.loads(r.headers["X-About"]), headset.points(first), gzip.decompress(data)
    assert about["number"] == now["number"] and about["size"] == [80, 60, 40] and about["blocks"] == [20, 15, 10] and about["parts"] == [1] and about["name"] == ""
    assert data == points[0].tobytes() + blocks[0].tobytes() and len(about["histograms"][0]) == headset.BARS
    has = f"{now['number']}.{now['look']}"
    assert "tables" not in state(has) and offer.loaded()
    offer.show(replace(first, look=Look("solid"), channels=(replace(first.channels[0], limits=(0.5, 0.9)),), done=7))
    now = state(has)
    assert now["way"] == "solid" and now["channels"][0]["low"] == 0.5 and now["done"] == 7 and "tables" not in now and offer.loaded()  # no new points
    offer.show(replace(first, channels=(replace(first.channels[0], colors=RED),)))
    assert "tables" in state(has) and offer.loaded()
    offer.show(shown(balls((8, 20, 60))))
    assert state(has)["number"] == about["number"] + 1 and not offer.loaded()


def test_what_is_set_in_the_headset_comes_back(offer):
    def wish(**what):
        return ask(offer, "/wish", body=json.dumps(what))[0].status
    assert wish(done=1, way="solid", channels={"a": [0.2, 0.7, 1]}) == 200 and wish(done=2, channels={"b": None, "a": [0.3, 0.7, 1]}) == 200
    assert offer.take_wishes() == {"done": 2, "way": "solid", "channels": {"a": (0.3, 0.7, 1), "b": None}} and offer.take_wishes() is None
    assert wish(done=1, way="other") == 400
    try:
        assert ask(offer, "/wish", body="x" * (headset.WISH + 1))[0].status == 404
    except ConnectionError:
        pass  # closed before all of it was sent
    assert offer.take_wishes() is None
    offer.waits = True
    assert wish(done=3) == 503 and offer.take_wishes() is None  # the headset asks again


def test_nothing_is_calculated_or_sent_while_something_is_recorded(offer, monkeypatch):
    offer.show(shown(balls((8, 20, 60))))
    offer.waits = True
    made = []
    monkeypatch.setattr(headset, "points", lambda *what, whole=headset.points: made.append(1) or whole(*what))
    assert json.loads(ask(offer, "/state?-1")[1]) == {"waits": True} and ask(offer, "/points")[0].status == 503 and not made
    offer.waits = False
    # it begins during the calculation
    monkeypatch.setattr(headset, "_blocks", lambda out, go_on, blocks=headset._blocks: setattr(offer, "waits", True) or blocks(out, go_on))
    assert ask(offer, "/points")[0].status == 503 and offer._made is None
    monkeypatch.undo()
    offer.waits = False
    # it begins while the points are sent
    monkeypatch.setattr(headset, "SENT", 100)
    send = offer._points

    def then_recorded():
        what = send()
        offer.waits = True
        return what
    monkeypatch.setattr(offer, "_points", then_recorded)
    with pytest.raises(http.client.IncompleteRead):
        ask(offer, "/points")


def test_the_cable(monkeypatch):
    from types import SimpleNamespace
    asked = []

    def adb(listed, code=0):
        def run(command, **_):
            asked.append(command[1:])
            return SimpleNamespace(stdout="List of devices attached\n" + listed if command[1] == "devices" else "", stderr="no", returncode=code)
        monkeypatch.setattr(headset.subprocess, "run", run)
    adb("1WMH\tdevice\n")
    assert headset.by_cable(8443) == "" and asked[-1] == ["-s", "1WMH", "reverse", "tcp:8443", "tcp:8443"]
    for listed, word in (("", "No headset"), ("1WMH\tunauthorized\n", "Allow USB debugging"), ("A\tdevice\nB\tdevice\n", "More than one")):
        adb(listed)
        assert word in headset.by_cable(8443)
    adb("1WMH\tdevice\n", code=1)
    assert "refused" in headset.by_cable(8443)
    monkeypatch.undo()
    monkeypatch.setenv("PATH", "")
    assert "adb is missing" in headset.by_cable(8443)


# ---------------------------------------------------------------------- the window
def test_the_window_offers_what_the_hologram_shows(tmp_path, viewer, monkeypatch):  # noqa: F811
    monkeypatch.setattr(headset, "own_folder", lambda: tmp_path / "key")
    monkeypatch.setattr(headset, "addresses", lambda: ["127.0.0.1", "192.0.2.7"])
    monkeypatch.setattr(headset, "PORT", 0)
    monkeypatch.setattr(headset.Offer.__init__, "__defaults__", (None, None, "127.0.0.1", 0))
    monkeypatch.setattr(headset, "by_cable", lambda port: "")
    w, pump = viewer.open(recording(tmp_path / "data")[0]), lambda done: viewer.pump(done, 30)
    pump(lambda: w.view._image is not None and not w.jobs)
    assert w.headset_window is None  # nothing is offered before somebody asks for it
    w.headset_btn.click()
    h = w.headset_window
    pump(lambda: h.offer._shown is not None and h.status.text() == "Waiting for the headset.")
    offer = h.offer
    assert h.address.text() == f"https://127.0.0.1:{offer.port}" and h.others.isVisible() and h.code.text() == offer.code
    h.cable.click()
    pump(lambda: "https://localhost" in h.cable_says.text() and h.cable.isEnabled())

    def state(has="-1.-1"):
        return json.loads(ask(offer, f"/state?{has}")[1])
    number = state()["number"]
    pump(lambda: "loading" in h.status.text())
    assert any(gzip.decompress(ask(offer, "/points")[1]))
    state(number)
    pump(lambda: "shows this stack" in h.status.text())
    w.way.setCurrentIndex(1)  # it has limits of its own
    pump(lambda: state()["way"] == "through" and state()["channels"][0]["low"] == pytest.approx(0.2))
    w.view.look(render.turned(10, 0))
    pump(lambda: np.allclose(state()["turn"], render.turned(10, 0).ravel()))
    # what is set in the headset is set here too, and kept as if it had been set here
    strip = w.luts[0]
    ask(offer, "/wish", body=json.dumps({"done": 5, "way": "solid", "channels": {strip.channel: [0.5, 0.75, 2]}}))
    pump(lambda: state()["done"] == 5)
    now = state()
    assert now["way"] == w.way.currentData() == "solid" and strip.levels() == pytest.approx((127.5, 191.25)) and strip.curve.gamma == 2 and not strip.auto.isChecked()
    assert now["channels"][0] == {"key": strip.channel, "name": w.channels[0].text(), "low": 0.5, "high": 0.75, "gamma": 2, "auto": False}
    assert viewer.engine.cfg["hologram"]["own"] == {f"{strip.channel}, solid": [False, 127.5, 191.2, 2]}
    ask(offer, "/wish", body=json.dumps({"done": 6, "channels": {strip.channel: None}}))
    pump(lambda: state()["done"] == 6)
    assert strip.auto.isChecked() and state()["channels"][0]["low"] == pytest.approx(0.4) and state()["number"] == number  # the points were never sent again
    # how the images are made: ticks on the panel there. The present stack stays until the others are there
    assert state()["choices"] == [["corrected", "Movement corrected", True], ["sharp", "Deconvolved", False], ["short", w.short_z.text(), False]]
    ask(offer, "/wish", body=json.dumps({"done": 7, "choices": {"sharp": True}}))
    ask(offer, "/wish", body=json.dumps({"done": 8, "choices": {"short": True}}))
    pump(lambda: state()["done"] == 8 and state()["words"].startswith("Deconvolving"))
    assert w.sharp.isChecked() and w.short_z.isChecked() and [on for *_, on in state()["choices"]] == [True] * 3
    pump(lambda: not w.jobs and not state()["words"])
    assert w._plan.sharpened and state()["number"] > number and state()["z_drawn"] == pytest.approx(render.Z_DRAWN)
    viewer.held[0] = True
    pump(lambda: h.status.text().startswith("Waits"))
    assert state() == {"waits": True} and not h.cable.isEnabled()
    viewer.held[0] = False
    pump(lambda: "number" in state())
    h.new.click()
    assert h.offer is not offer and h.offer.code == h.code.text()
    pump(lambda: h.offer._shown is not None)  # the new one shows the stack too
    offer = h.offer
    w.close()
    assert h.offer is None and not h.isVisible()
    end = time.time() + 5
    with pytest.raises(OSError):
        while time.time() < end:
            ask(offer, "/")
            time.sleep(0.05)
