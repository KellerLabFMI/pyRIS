"""The hologram for a VR headset: the points that are sent, the connection, and the window. The page itself was tried in an emulated headset only."""

import gzip
import http.client
import json
import os
import ssl
import time
from dataclasses import replace

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pyris.engine.twophoton import headset, hologram, render
from pyris.engine.twophoton.hologram import Look
from test_hologram import ABOVE, GREEN, RED, balls, recording, viewer  # noqa: F401


def shown(*scenes, colors=None, limits=None, look=Look(), by_depth=None):
    return headset.Shown(scenes, look, tuple(colors or [GREEN, RED][:len(scenes)]), by_depth, tuple(limits or [(0.3, 1.0)] * len(scenes)), ABOVE, "S1")


def where(points, channel) -> np.ndarray:
    """(x, y, z) of the middle of what has this colour, as parts of the stack."""
    z, y, x = np.nonzero(points[..., channel] > 40)
    return (np.array([x.mean(), y.mean(), z.mean()]) + 0.5) / points.shape[2::-1]


def test_the_points_are_where_the_channels_have_them():
    two = shown(balls((8, 20, 60)), balls((32, 45, 20)))
    points, blocks = headset.volume(two)
    assert points.shape == (40, 60, 80, 4) and points.dtype == np.uint8
    assert np.allclose(where(points, 1), (0.75, 1 / 3, 0.2), atol=0.03) and np.allclose(where(points, 0), (0.25, 0.75, 0.8), atol=0.03)
    assert not points[..., 2].any() and np.array_equal(points[..., 3], points[..., :2].max(3))
    assert not headset.volume(replace(two, colors=(GREEN, None)))[0][..., 0].any()
    # by depth: the colour of the depth, in place of those of the channels
    ramp = np.stack([np.arange(256), 255 - np.arange(256), np.zeros(256)], 1)
    deep = headset.volume(replace(two, by_depth=ramp))[0].astype(int).sum(axis=(1, 2))
    assert deep[8, 1] > 2 * deep[8, 0] and deep[32, 0] > 2 * deep[32, 1]


def test_a_block_knows_the_brightest_point_in_and_right_beside_it():
    points, blocks = headset.volume(shown(balls((8, 20, 60))))
    b, padded = headset.BLOCK, np.pad(points, [(1, 1)] * 3 + [(0, 0)])
    assert blocks.shape == (5, 8, 10, 4) and blocks.flags.c_contiguous
    for z, y, x in np.ndindex(blocks.shape[:3]):
        assert np.array_equal(blocks[z, y, x], padded[z * b:z * b + b + 2, y * b:y * b + b + 2, x * b:x * b + b + 2].max(axis=(0, 1, 2)))


def test_a_large_stack_gets_coarser(monkeypatch):
    whole = balls((8, 20, 60), (32, 45, 20))
    monkeypatch.setattr(headset, "LONGEST", 40)
    points, _ = headset.volume(shown(whole))
    assert points.shape == (20, 30, 40, 4)
    monkeypatch.setattr(headset, "MOST", 3000)
    small, _ = headset.volume(shown(whole))
    assert small[..., 0].size <= 3000 and small.any()
    assert np.allclose(where(small, 1), where(points, 1), atol=0.05)


def test_new_points_only_when_they_change():
    one = shown(balls((8, 20, 60)))
    table = np.zeros((256, 3), np.uint8)
    assert one.same_volume(replace(one, look=Look("solid"), turn=render.turned(10, 0))) and not one.same_volume(None)
    assert not one.same_volume(replace(one, limits=((0.2, 1.0),))) and not one.same_volume(replace(one, colors=(None,)))
    assert replace(one, colors=(table,)).same_volume(replace(one, colors=(table.copy(),)))


# ---------------------------------------------------------------------- the connection
@pytest.fixture
def offer(tmp_path):
    o = headset.Offer({"text": "#010203"}, tmp_path, "127.0.0.1", 0)
    yield o
    o.close()


def ask(o, path, code=None, read=True):
    c = http.client.HTTPSConnection("127.0.0.1", o.port, timeout=20, context=ssl._create_unverified_context())
    c.request("GET", path, headers={"X-Code": o.code if code is None else code})
    r = c.getresponse()
    try:
        return r, r.read()
    finally:
        c.close()


def test_the_page_and_the_code(offer, tmp_path):
    r, page = ask(offer, "/", "")
    assert r.status == 200 and b"--text: #010203;" in page and b"/*" + b"text*/" not in page
    assert "connect-src 'self'" in r.headers["Content-Security-Policy"] and r.headers["Cache-Control"] == "no-store"
    offer.show(shown(balls((8, 20, 60))))
    wrong = f"{(int(offer.code) + 1) % 10 ** 6:06d}"
    for path in ("/state", "/points"):
        r, said = ask(offer, path, wrong)
        assert r.status == 403 and json.loads(said) == {"error": "code"}
    assert not offer.connected() and offer.wrong == 2 and ask(offer, "/../rig.yaml")[0].status == 404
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
    assert json.loads(ask(offer, "/state?-1")[1]) == {"waits": False}  # nothing is shown yet
    scene = balls((8, 20, 60))
    first = shown(scene, look=Look("through", depths=(0.0, 0.5), cut=(0.0, 0.0, 1.0, 3.0)))
    offer.show(first)
    state = json.loads(ask(offer, "/state?-1")[1])
    assert state["way"] == "through" and state["depths"] == [0, 0.5] and state["cut"] == [0, 0, 1, 3] and state["name"] == "S1" and state["box"] == [80, 60, 40]
    assert offer.connected() and not offer.loaded()
    r, data = ask(offer, "/points")
    about, points, data = json.loads(r.headers["X-About"]), headset.volume(first), gzip.decompress(data)
    assert about["number"] == state["number"] and about["size"] == [80, 60, 40] and about["blocks"] == [10, 8, 5] and about["name"] == ""
    assert data == points[0].tobytes() + points[1].tobytes()
    ask(offer, f"/state?{about['number']}")
    assert offer.loaded()
    offer.show(replace(first, look=Look("solid")))
    state = json.loads(ask(offer, f"/state?{about['number']}")[1])
    assert state["way"] == "solid" and state["number"] == about["number"] and offer.loaded()
    offer.show(replace(first, limits=((0.5, 1.0),)))
    assert json.loads(ask(offer, f"/state?{about['number']}")[1])["number"] == about["number"] + 1 and not offer.loaded()


def test_nothing_is_calculated_or_sent_while_something_is_recorded(offer, monkeypatch):
    offer.show(shown(balls((8, 20, 60))))
    offer.waits = True
    made = []
    monkeypatch.setattr(headset, "volume", lambda *what, whole=headset.volume: made.append(1) or whole(*what))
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

    def state(has=-1):
        return json.loads(ask(offer, f"/state?{has}")[1])
    number = state()["number"]
    pump(lambda: "loading" in h.status.text())
    data = gzip.decompress(ask(offer, "/points")[1])
    assert any(data)
    state(number)
    pump(lambda: "shows this stack" in h.status.text())
    w.way.setCurrentIndex(1)  # it has limits of its own
    pump(lambda: state()["way"] == "through" and state()["number"] > number)
    number = state()["number"]
    w.view.look(render.turned(10, 0))
    pump(lambda: np.allclose(state()["turn"], render.turned(10, 0).ravel()))
    assert state()["number"] == number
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
