"""LEDs of a Main that are switched by the board of a Listener."""

import copy
import sys
import time
import types
from pathlib import Path

import numpy as np
import pytest
from test_camera_timed import brightness, config, plan, record, start  # noqa: F401

from pyris import drivers, rigs
from pyris.engine import ledswitch
from pyris.engine.config import DEFAULTS, complete, load_config
from pyris.engine.exposure_log import BLANK, FrameAssigner
from pyris.engine.ledswitch import LedLink, Light, Switcher, Watch
from pyris.engine.waveforms import OutputLines

LIGHT = Light(("LED 470", "LED 405"), 0.02, 0.006, 0.005)


def apart(tmp_path=None, **kw):
    cfg = config(tmp_path, **{"wired": "", **kw})
    cfg["board"]["leds_by"] = "listener"
    return cfg


def listener(tmp_path):
    return {"hardware": {"led_switch": "simulated"}, "current_stack_id_file": str(tmp_path / "now.json"),
            "led_switch": {"device": "Dev1", "exposure_in": "PFI2", "leds": {"LED 470": "PFI14", "LED 405": "PFI15"},
                           "watch": {"exposure": "port0/line6", "leds": {"LED 470": "port0/line2", "LED 405": "port0/line4"}}}}


def until(done, *steps, s=5.0):
    end = time.time() + s
    while not done():
        assert time.time() < end, "it takes too long"
        for step in steps:
            step()
        time.sleep(0.01)


# ---------------------------------------------------------------------------- the light of every exposure
def watched(starts, light=LIGHT, dark=(), turn=None):
    """Exposures at these times (s). The k-th pulse that the board sees lights LED k % 2, except those that are dark."""
    w, rate = Watch(light, 20000.0), 20000.0
    n = int((max(starts) + 0.1) * rate)
    rows = np.zeros((3, n), bool)
    for k, t in enumerate(starts):
        rows[0, int(t * rate):int((t + 0.002) * rate)] = True
        if k not in dark:
            a = t + light.delay_s
            rows[1 + (turn[k] if turn else k % 2), int(a * rate):int((a + light.width_s) * rate)] = True
    for i in range(0, n, 777):  # in pieces, as they come
        w.feed(rows[0, i:i + 777], rows[1:, i:i + 777])
    return w.report()


def test_watch_finds_nothing_when_the_leds_take_turns():
    r = watched([0.01 + 0.02003 * k for k in range(200)])
    assert (r["seen"], r["exposures"], r["wrong"], r["unseen"], r["extra"], r["first_wrong"]) == (200, 199, 0, 0, 0, None)
    assert ledswitch.problems({**r, "blind": ""}) == []


def test_watch_finds_an_exposure_that_the_board_did_not_see():
    starts = [0.01 + 0.02 * k for k in range(100)]
    del starts[31]  # from here on the LEDs are exchanged
    r = watched(starts)
    assert r["unseen"] == 1 and r["first_wrong"] == 31 and r["wrong"] == 99 - 31
    assert "exchanged" in ledswitch.problems(r)[0]


def test_watch_finds_a_dark_exposure_and_pulses_that_are_none():
    r = watched([0.01 + 0.02 * k for k in range(50)], dark=(7,))
    assert (r["wrong"], r["first_wrong"], r["unseen"]) == (1, 7, 0)
    r = watched([0.003, *(0.01 + 0.02 * k for k in range(50))])  # one before the camera ran: it took the first LED
    assert r["extra"] == 1 and r["first_wrong"] == 0 and r["wrong"] == r["exposures"]


def test_watch_of_an_led_that_stays_on():
    w = Watch(Light(("LED 405",), 0.02), 20000.0)
    for _ in range(10):
        w.feed(np.arange(400) < 40, np.ones((1, 400), bool))
    assert w.report()["wrong"] == 0 and w.seen == 10
    for _ in range(3):
        w.feed(np.arange(400) < 40, np.zeros((1, 400), bool))
    assert w.report()["wrong"] == 2 and w.report()["first_wrong"] == 10  # the last one is not over yet


@pytest.mark.parametrize("light, words", [
    (Light(("a", "a"), 0.02, 0.001, 0.001), "different"), (Light(("a", "b", "c"), 0.02, 0.001, 0.001), "different"), (Light(("a", "b"), 0.02), "stay on"),
    (Light(("a",), 0.02, 0.015, 0.006), "next exposure"), (Light(("a",), float("nan"), 0.0, 0.001), "numbers"), (Light(("a",), 0.02, 0.015, 0.004), "")])
def test_a_light_that_is_not_possible_is_refused(light, words):
    assert words in light.problem() and bool(words) == bool(light.problem())


# ---------------------------------------------------------------------------- both computers
@pytest.fixture
def both(tmp_path):
    made = []

    def make():
        s = Switcher(listener(tmp_path), lambda *a: said.append(a))
        made.append(s)
        return s
    said = []
    cfg = {"current_stack_id_file": str(tmp_path / "now.json"), "leds": [{"name": "LED 470"}, {"name": "LED 405"}]}
    link = LedLink(cfg)
    made.append(link)
    yield link, make, said
    for m in made:
        m.close()


def test_main_asks_and_the_camera_waits_for_the_answer(both):
    link, make, said = both
    assert "does not answer" in link.not_ready()
    s = make()
    until(lambda: not link.not_ready(), s.step)
    link.ask(LIGHT)
    assert not link.armed()
    until(link.armed, s.step)
    assert s.device.watch.light == LIGHT
    s.device.play([0.001 + 0.02 * k for k in range(100)], 2.1)
    until(lambda: link.report().get("seen") == 100, s.step)
    assert ledswitch.problems(link.report()) == [] and not link.lost()
    link.off()
    until(link.ended, s.step)
    assert link.report()["seen"] == 100 and s.state == "off" and [k for k, _ in said] == ["opened", "armed", "off"]
    link.ask(LIGHT)
    until(link.armed, s.step)
    s.device.play([0.001 + 0.02 * k for k in range(100) if k != 11], 2.1)
    until(lambda: link.report().get("unseen"), s.step)
    assert "exposure 11 on" in ledswitch.problems(link.report())[0]


def test_nothing_is_switched_on_for_an_old_request_and_a_restart_is_told(both):
    link, make, _ = both
    link.ask(Light(("LED 405",), 0.02))
    until(lambda: link._box._said is link._box._say)
    s = make()
    end = time.time() + 0.5
    while time.time() < end:
        s.step()
        time.sleep(0.01)
    assert s.state == "ready" and not s.device.on and "restarted" in link.lost()
    link.ask(Light(("LED 405",), 0.02))
    until(link.armed, s.step)
    assert s.device.on == {"LED 405"} and not link.lost()


def test_an_led_that_stays_on_goes_off_when_the_camera_is_gone_but_not_when_the_network_is(both, monkeypatch):
    link, make, _ = both
    monkeypatch.setattr(ledswitch, "DARK_S", 0.4)
    s = make()
    until(lambda: not link.not_ready(), s.step)
    link.ask(Light(("LED 405",), 0.02))
    until(link.armed, s.step)
    monkeypatch.setattr(s.box, "_run", None)
    link._box._end.set()  # nothing of the Main arrives any more
    end = time.time() + 1.0
    while time.time() < end:  # but its camera exposes
        s.device.play([0.001], 0.02)
        s.step()
        time.sleep(0.01)
    assert s.state == "armed" and s.device.on
    until(lambda: s.state == "off", s.step)
    assert not s.device.on and "no exposures" in s.why


def test_a_request_that_the_board_refuses_reaches_the_main(both, monkeypatch):
    link, make, _ = both
    s = make()
    until(lambda: not link.not_ready(), s.step)
    link.cfg["leds"].append({"name": "LED 565"})
    assert "LED 565" in link.not_ready()
    link.ask(Light(("LED 565",), 0.02))
    with pytest.raises(RuntimeError, match="LED 565 is not entered"):
        until(link.armed, s.step)
    monkeypatch.setattr(ledswitch, "SILENT_S", 0.2)
    time.sleep(0.4)
    assert "does not answer" in link.not_ready()


def test_without_a_common_folder_main_says_so():
    assert "no common folder" in LedLink({"current_stack_id_file": "", "leds": []}).not_ready()


# ---------------------------------------------------------------------------- frames to channels without a word from the Listener
def test_frames_go_to_their_channels_by_the_count_of_the_camera():
    a = FrameAssigner(2, 5, camera_timed=True)
    a.by_count()
    out = []
    for counter in (1, 2, 3, 5, 6, 7, 8, 9, 11, 12):  # images 4 and 10 are lost
        a.add_frame(f"f{counter}", counter, 0.0)
        out += a.ready(0.0)
    assert a.complete()
    out += a.pad_end()
    for slot, frames in ((0, ["f1", "f3", "f5", "f7", "f9"]), (1, ["f2", None, "f6", "f8", None])):
        got = [(f, row["frame"]) for k, f, row in out if k == slot]
        assert got == list(zip(frames, range(5)))
    assert a.blanks == [0, 2] and [r["status"] for _, f, r in out if f is None] == [BLANK] * 2


# ---------------------------------------------------------------------------- whole recordings
def test_a_board_without_a_clock_records_two_leds_with_the_listener(tmp_path, start):  # noqa: F811
    assert "no clock" in plan(config(wired=""), board_clock=False).errors[0]
    assert plan(apart(), board_clock=False).ok
    e = start(apart(tmp_path))  # the simulated board of the Main stands for that of the Listener
    names, meta, result = record(e, 2.0)
    a, b = brightness(names["wid0"]), brightness(names["wid1"])
    assert len(a) == len(b) == meta["frames_per_channel"] and not result["problems"]
    assert a.min() > 2 * b.max() and b.min() > 100.5
    assert meta["board"]["leds_by"] == "listener"
    with pytest.raises(RuntimeError, match="Listener"):
        e.set_static(leds={0: True})


def real_link(monkeypatch, tmp_path, e):
    """The engine talks to a Listener through the files, while its simulated board lights the LEDs."""
    link = LedLink({"current_stack_id_file": str(tmp_path / "now.json"), "leds": e.cfg["leds"]})
    e.led_link = link
    return link


def test_a_recording_waits_for_the_listener_and_is_refused_without_it(tmp_path, start, monkeypatch):  # noqa: F811
    import threading
    cfg = apart(tmp_path)
    e = start(cfg)
    link = real_link(monkeypatch, tmp_path, e)
    with pytest.raises(RuntimeError, match="does not answer"):
        e.start_recording(duration_s=1)
    with pytest.raises(RuntimeError, match="does not answer"):
        e.start_live()
    assert e.state == "idle" and not list(Path(tmp_path).rglob("*.wid"))
    other = listener(tmp_path)
    names = [x["name"] for x in cfg["leds"]]
    other["led_switch"].update(leds={n: f"PFI{12 + k}" for k, n in enumerate(names)})
    s, end, lights = Switcher(other), threading.Event(), []

    def run():
        while not end.wait(0.02):
            s.step()
            if s.state == "armed" and s.token not in [t for t, _ in lights]:
                lights.append((s.token, s.device.watch.light))
                s.device.play([0.001 + s.device.watch.light.period_s * k for k in range(20) if k != 7], 1.0)
    thread = threading.Thread(target=run)
    thread.start()
    try:
        until(lambda: not link.not_ready())
        files, meta, result = record(e, 1.5)
    finally:
        end.set()
        thread.join()
        s.close()
        link.close()
    (_, light), = lights
    sched = e.plan()
    assert light.leds == tuple(names[:2]) and light.width_s == pytest.approx(sched.light_s, abs=2e-5)
    assert light.period_s == pytest.approx(sched.cycle_s / 2, rel=0.01) and light.delay_s >= sched.readout_ticks / sched.sample_rate_hz
    a, b = brightness(files["wid0"]), brightness(files["wid1"])
    assert len(a) == len(b) == meta["frames_per_channel"]  # what the Listener says changes no frame
    assert any("exposure 7 on" in p for p in result["problems"]) and meta["board"]["leds_seen_by_listener"]["unseen"] == 1
    assert sum("exposure 7 on" in m for m in e.messages if "LEDs:" in m) == 1  # told once, during the recording


# ---------------------------------------------------------------------------- settings
def test_lines_of_the_listener_are_none_of_the_main():
    cfg = apart()
    assert None not in OutputLines.from_config(cfg).led  # the simulated board stands for both
    cfg["hardware"]["board"] = "ni-usb-6009"
    assert OutputLines.from_config(cfg).led == [None] * len(cfg["leds"])
    cfg["board"]["frames_started_by"] = "board"
    with pytest.raises(ValueError, match="own rate"):
        OutputLines.from_config(cfg)


def test_rig2_main_and_listener_fit_together():
    known = rigs.rigs()
    main, aux = (load_config(known[n].config) if hasattr(known[n], "config") else None for n in ("rig2-wf-1c", "rig2-wf-1c-aux"))
    if main is None:
        main = load_config(rigs.RIG_FOLDER / "rig2-wf-1c" / "rig.yaml")
        aux = load_config(rigs.RIG_FOLDER / "rig2-wf-1c-aux" / "rig.yaml")
    s = aux["led_switch"]
    assert main["board"]["leds_by"] == "listener" and list(s["leds"]) == list(s["watch"]["leds"]) == [x["name"] for x in main["leds"]]
    assert not {s["exposure_in"], *s["leds"].values()} & {str(v).rsplit("/", 1)[-1] for v in aux["outputs"].values()}
    assert not {s["watch"]["exposure"], *s["watch"]["leds"].values()} & {str(v).split("/", 1)[-1] for v in aux["outputs"].values()}


# ---------------------------------------------------------------------------- the driver
class Board:
    """nidaqmx of an X Series board: which task was made with what, in which order they start, and the levels set by software."""

    def __init__(self, monkeypatch, product="PCIe-6363", counters=4):
        self.tasks, self.started, self.levels = {}, [], {}
        board = self

        class Task:
            def __init__(self, name=""):
                self.name, self.note, self.lines = name, {}, []
                if name:
                    board.tasks[name] = self.note
                self.co_channels = types.SimpleNamespace(add_co_pulse_chan_time=self.channel, add_co_pulse_chan_ticks=self.channel)
                self.do_channels = types.SimpleNamespace(add_do_chan=lambda n, **k: self.lines.append(n))
                self.di_channels = types.SimpleNamespace(add_di_chan=lambda n, **k: self.lines.append(n))
                self.timing = types.SimpleNamespace(cfg_implicit_timing=lambda **k: self.note.update(k), cfg_samp_clk_timing=lambda rate, **k: self.note.update(rate=rate))
                self.triggers = types.SimpleNamespace(start_trigger=types.SimpleNamespace(cfg_dig_edge_start_trig=lambda t, e: self.note.update(trigger=(t, e))))
                self.in_stream = types.SimpleNamespace(avail_samp_per_chan=0)

            def channel(self, counter, **k):
                self.note.update(counter=counter, **k, channel=types.SimpleNamespace())
                return self.note["channel"]

            def write(self, values, auto_start=False):
                board.levels.update(zip(self.lines, values if isinstance(values, list) else [values]))

            def start(self):
                self.note["lines"] = self.lines
                board.started.append(self.name)

            def close(self):
                board.started.append(f"-{self.name}")

            def __enter__(self):
                return self

            def __exit__(self, *_): ...
        mods = {n: types.ModuleType(n) for n in ("nidaqmx", "nidaqmx.constants", "nidaqmx.system")}
        mods["nidaqmx"].Task, mods["nidaqmx"].system = Task, mods["nidaqmx.system"]
        for kind, names in (("AcquisitionType", ("FINITE", "CONTINUOUS")), ("Edge", ("RISING", "FALLING")), ("Level", ("LOW",)), ("LineGrouping", ("CHAN_PER_LINE",))):
            setattr(mods["nidaqmx.constants"], kind, types.SimpleNamespace(**{n: n for n in names}))
        names = [f"Dev1/ctr{k}" for k in range(counters)] + ["Dev1/freqout"]
        mods["nidaqmx.system"].Device = lambda n: types.SimpleNamespace(product_type=product, co_physical_chans=types.SimpleNamespace(channel_names=names))
        for n, m in mods.items():
            monkeypatch.setitem(sys.modules, n, m)


def test_ni_counters_switch_two_leds_from_exposure_to_exposure(monkeypatch, tmp_path):
    ni = Board(monkeypatch)
    cfg = {**listener(tmp_path), "hardware": {"led_switch": "ni-pcie-6363-leds"}}
    d, label, _ = drivers.connect(cfg, "led_switch")
    assert label == "NI PCIe-6363 (Dev1)" and ni.levels == {"Dev1/port2/line6": False, "Dev1/port2/line7": False}
    d.start(LIGHT)
    assert ni.started[0] == "pyris_led_watch" and ni.started[-2:] == ["pyris_turn", "pyris_twice"]  # nothing counts before all are ready
    assert ni.tasks["pyris_led_watch"]["lines"] == ["Dev1/port0/line6", "Dev1/port0/line2", "Dev1/port0/line4"]
    twice, turn, a, b = (ni.tasks[k] for k in ("pyris_twice", "pyris_turn", "pyris_led2", "pyris_led3"))
    assert twice["trigger"] == ("/Dev1/PFI2", "RISING") and twice["samps_per_chan"] == 2
    assert turn["source_terminal"] == "/Dev1/Ctr0InternalOutput" and turn["initial_delay"] == turn["low_ticks"] == turn["high_ticks"] == 2
    assert (a["trigger"], b["trigger"]) == (("/Dev1/Ctr1InternalOutput", "RISING"), ("/Dev1/Ctr1InternalOutput", "FALLING"))
    assert (a["channel"].co_pulse_term, b["channel"].co_pulse_term) == ("/Dev1/PFI14", "/Dev1/PFI15")
    second_pulse = twice["initial_delay"] + twice["high_time"] + twice["low_time"]
    for led in (a, b):
        assert second_pulse + led["initial_delay"] == pytest.approx(LIGHT.delay_s) and led["high_time"] == LIGHT.width_s
        assert led["channel"].co_enable_initial_delay_on_retrigger
    d.start(Light(("LED 405",), 0.02))
    assert ni.levels == {"Dev1/port2/line6": False, "Dev1/port2/line7": True} and ni.started[-1] == "pyris_led_watch"
    d.close()
    assert not any(ni.levels.values())


def test_two_pulses_for_each_exposure_turn_the_output_once():
    """The arithmetic of the counters: with two ticks low and two high after a first delay of two, exposure 0 makes it rise, exposure 1 fall, and so on."""
    level, left, changes = False, 2, []
    for exposure in range(6):
        for _ in range(2):
            left -= 1
            if left == 0:
                level, left = not level, 2
                changes.append((exposure, level))
    assert changes == [(k, k % 2 == 0) for k in range(6)]


@pytest.mark.parametrize("what, change", [
    ("four are needed", {"counters": 2}), ("not all entered", {"lines": {"exposure_in": ""}}), ("not all entered", {"lines": {"exposure_in": "port0/line6"}}),
    ("same line", {"lines": {"exposure_in": "PFI14"}}), ("not PCIe-6363", {"product": "USB-6001"})])
def test_ni_board_that_does_not_fit_is_refused(monkeypatch, tmp_path, what, change):
    ni = Board(monkeypatch, change.get("product", "PCIe-6363"), change.get("counters", 4))
    cfg = {**listener(tmp_path), "hardware": {"led_switch": "ni-pcie-6363-leds"}}
    cfg["led_switch"].update(change.get("lines", {}))
    with pytest.raises(RuntimeError, match=what):
        drivers.connect(cfg, "led_switch")
    assert not ni.levels  # nothing was touched


def test_an_error_of_the_check_leaves_the_light_alone(tmp_path):
    d, _, _ = drivers.connect(listener(tmp_path), "led_switch")
    d.start(Light(("LED 470",), 0.02))
    d._samples = lambda: 1 / 0
    d.look()
    assert d.on == {"LED 470"} and "division" in d.report()["blind"] and "not checked" in ledswitch.problems(d.report())[0]


def test_the_process_of_the_listener(tmp_path):
    told = []
    host = ledswitch.LedSwitchHost(listener(tmp_path), lambda text, level: told.append((level, text)))
    link = LedLink({"current_stack_id_file": str(tmp_path / "now.json"), "leds": [{"name": "LED 470"}]})
    try:
        until(lambda: not link.not_ready(), host.poll, s=30)
        link.ask(Light(("LED 470",), 0.02))
        until(link.armed, host.poll)
        until(lambda: host.busy, host.poll)
    finally:
        host.close()
        assert host.process is None
    until(lambda: "closed on the Listener" in link.lost())
    link.close()
    assert [level for level, _ in told] == ["INFO", "INFO"]
    assert not ledswitch.switches(listener(tmp_path)) and ledswitch.switches({"hardware": {"led_switch": "ni"}})


def test_defaults_have_no_led_switch():
    assert complete(copy.deepcopy(DEFAULTS))["board"]["leds_by"] == "board"
    for engine in ("auxrec", "vrcontrol"):
        from pyris.engine.config import defaults
        assert defaults(engine)["hardware"]["led_switch"] == "none"
