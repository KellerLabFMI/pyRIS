"""The program that shows the stimuli to a person (engine/person/show.py), run here with imitated devices, and the object that talks to it: what it does when a device, a setting or the disk fails."""

import copy
import queue
import time
from types import SimpleNamespace

import numpy as np
import pytest

from pyris import drivers
from pyris.drivers import scalp
from pyris.engine.person import engine as person_engine
from pyris.engine.person import settings as s_
from pyris.engine.person import show as show_
from pyris.engine.person import world as w_
from pyris.engine.person.device import PersonScreen, PersonSound, RunsItself
from pyris.engine.person.walk import HEAD
from pyris.engine.person.way import CLOCK, WayFile, give_time


class Screen(PersonScreen):
    title, waits, period_s = "Imitated screen", False, 0.005

    def __init__(self, slow=(), fails_at=None):
        super().__init__({})
        self.pictures, self.slow, self.fails_at, self.closed = [], dict(slow), fails_at, False

    def show(self, picture):
        if self.fails_at == len(self.pictures):
            self.fails_at = None
            raise OSError("the cable is out")
        time.sleep(self.slow.get(len(self.pictures), 0))
        self.pictures.append((time.perf_counter(), picture))

    def close(self):
        self.closed = True


class Sound(PersonSound):
    title = "Imitated sound card"

    def __init__(self):
        super().__init__({})
        self.given, self.stops, self.says, self.trouble = [], 0, [], ""

    def give(self, sounds):
        self.given += sounds

    def stop(self):
        self.stops += 1

    def told(self):
        says, self.says = self.says, []
        return says

    def problem(self):
        text, self.trouble = self.trouble, ""
        return text


class Glasses(RunsItself):
    title = "Imitated headset"
    LEAD_S = 0.3

    def __init__(self):
        super().__init__({})
        self.plan, self.says, self.ways, self.done, self.seen = None, [], [], [], None

    def words(self):
        return "ok", "worn"

    def give(self, plan, starts_at):
        self.plan = plan

    def stop(self):
        self.plan = None

    def told(self):
        says, self.says = self.says, []
        return says

    def walked(self):
        ways, self.ways = self.ways, []
        return ways

    def look(self):
        return self.seen

    def address(self):
        return {"code": "1"}

    def do(self, what):
        self.done.append(what)
        return "A new code." if what == "code" else ""


def quick(**more):
    """Eight short pictures, one after the other."""
    c = {**s_.CONDITION, "name": "checks"}
    return {**copy.deepcopy(s_.PERSON_STIMULI), "conditions": [c], "trials": 8, "trial_s": [0.03, 0.03], "gap_s": [0.03, 0.03], "first_after_s": 0.0, "order": s_.BLOCKS, "seed": 3, **more}


TONES = [{**s_.CONDITION, "name": n, "pattern": s_.NOTHING, "tone_hz": hz, "tone_ms": 20.0, "level_db": 60.0} for n, hz in (("low", 500.0), ("high", 900.0))]
CARD = {**s_.PERSON_STIMULI["sound"], "full_scale_db": 80.0}


@pytest.fixture
def make(monkeypatch):
    """make(screen=, sound=) gives the program, with these devices or the errors that they open with."""
    def make(settings=None, simulated=True, **devices):
        there = {f"person_{k}": v for k, v in devices.items()}
        cfg = {"hardware": dict.fromkeys(there, "simulated" if simulated else "real"), "person_stimuli": settings or quick(), "simulation": {}}

        def connect(cfg, kind):
            if isinstance(there[kind], Exception):
                raise there[kind]
            return there[kind], there[kind].title, []
        monkeypatch.setattr(drivers, "connect", connect)
        monkeypatch.setattr(drivers, "is_simulated", lambda cfg, kind: simulated)
        values = SimpleNamespace(all=[])
        values.put = values.all.append
        d = show_.Show(cfg, queue.Queue(), queue.Queue(), [0.0] * 3, values)
        d.there = there
        return d
    return make


def events(d):
    out = []
    while not d.events.empty():
        out.append(d.events.get())
    return out


def of(all_, name):
    return [e[1:] for e in all_ if e[0] == name]


def go(d, *commands, until="over"):
    """Runs its loop with these commands until this event has come, and then ends it."""
    for c in commands:
        d.commands.put(c)
    seen, end = [], time.monotonic() + 15

    def gone():
        seen.extend(events(d))
        return time.monotonic() > end
    put = d.events.put

    def heard(e):
        put(e)
        if e[0] == until:
            d.commands.put(("end",))
    d.events.put = heard
    d.loop(gone)
    seen += events(d)
    assert of(seen, until), seen
    return seen


# ------------------------------------------------------------------ pictures
def test_each_trial_is_shown_at_its_time_and_told(make, monkeypatch):
    sent = []
    outlet = SimpleNamespace(send=lambda name, at: sent.append((name, at)), close=lambda: sent.append("closed"))
    monkeypatch.setattr(scalp, "Outlet", lambda name: outlet if name == "marks" else pytest.fail(name))
    screen, s = Screen(), quick(stream=" marks ", trial_s=[0.1, 0.1], gap_s=[0.06, 0.06])
    d = make(s, screen=screen)
    seen = go(d, ("start", s))
    (plan, start), = of(seen, "started")
    shown = [row for rows, in of(seen, "shown") for row in rows]
    assert [k for k, *_ in shown] == list(range(8)) and {name for *_, name in shown} == {"checks"}
    late = np.array([at for _, at, _ in shown]) - start - plan["begins"]
    assert abs(np.median(late)) < 0.015 and of(seen, "over") == [(True,)]
    assert sent == [(name, at) for _, at, name in shown]
    # the pictures that were given have the pattern during the trials only, and grey at the end
    at = shown[3][1]
    first = next(p for t, p in screen.pictures if t > at - 0.004 and p["pattern"])
    assert first["contrast"] == 1.0 and first["grey"] == 0.5
    assert d.close() == "" and screen.closed and sent[-1] == "closed"


def test_what_was_too_slow_is_told(make):
    """One picture takes 0.2 s: the trials meanwhile were not seen by anybody, and that is said."""
    d = make(screen=(screen := Screen()))
    give = d._start

    def start(settings):
        give(settings)
        screen.slow[len(screen.pictures) + 15] = 0.2
    d._start = start
    seen = go(d, ("start", quick()))
    said = [text for text, _ in of(seen, "log")]
    assert any(t.startswith("Trials ") and "were not shown: the computer was too slow" in t for t in said) and any(t.startswith("Pictures came late") for t in said)
    shown = [k for rows, in of(seen, "shown") for k, *_ in rows]
    assert 0 < len(shown) < 8 and len(set(shown)) == len(shown) and d.numbers[1] >= 20


def test_a_screen_that_fails_ends_the_stimuli_and_not_the_program(make):
    d = make(screen=(screen := Screen()))
    start = d._start

    def fails(settings):
        start(settings)
        screen.fails_at = len(screen.pictures) + 3
    d._start = fails
    seen = go(d, ("start", quick()), until="failed")
    assert of(seen, "failed") == [("the cable is out",)] and d.plan is None
    d = make(screen=Screen(fails_at=0))  # without stimuli it is the end, with the reason
    with pytest.raises(OSError, match="cable"):
        d.loop()


def test_settings_count_when_nothing_is_shown(make):
    d = make(screen=(screen := Screen()))
    d.open()
    d._command("start", quick())
    d._command("settings", quick(grey=0.2))
    d._picture(screen)
    assert screen.pictures[-1][1]["grey"] == 0.5
    d._command("stop")
    d._picture(screen)
    assert screen.pictures[-1][1]["grey"] == 0.2 and screen.pictures[-1][1]["pattern"] == 0 and of(events(d), "over") == [(False,)]


def test_the_program_ends_with_the_one_that_began_it(make):
    d, began = make(screen=Screen()), time.monotonic()
    d.loop(lambda: True)
    assert 0.9 < time.monotonic() - began < 5


# ------------------------------------------------------------------ what is refused
def refused(d, settings) -> str:
    d._command("start", settings)
    return of(events(d), "failed")[0][0]


def test_what_cannot_be_shown_is_refused_with_the_reason(make, monkeypatch):
    d = make()
    d.open()
    assert "no screen, headset or sound card" in refused(d, quick())
    d = make(screen=Screen(), simulated=False)
    d.open()
    assert "Not entered yet: width of the picture" in refused(d, quick())
    measured = {**s_.PERSON_STIMULI["screen"], **s_.SIMULATED_SCREEN}
    assert "no sound card for the sounds" in refused(d, quick(conditions=TONES, sound=CARD, screen=measured))
    vr = quick(show=s_.WORLD_, screen=measured)
    vr["world"].update(stimulus="tunnel", by=w_.WALK)
    assert refused(d, vr) == w_.refused(vr["world"], False) != ""
    vr["world"].update(stimulus="tunnel_2d", by=w_.STEADY)
    vr["world"]["reward"].update(tone_hz=1000.0, level_db=60.0)
    assert "no sound card for the sound at the target" in refused(d, vr)
    d = make(sound=Sound(), simulated=False)
    d.open()
    assert "no screen for the pictures" in refused(d, quick()) and "no screen or headset for the virtual reality" in refused(d, vr)
    assert "Measure it at the ear" in refused(d, quick(conditions=TONES)) and not d.there["person_sound"].given
    # after a refusal it can be started
    d._command("start", quick(conditions=TONES, sound=CARD))
    assert of(events(d), "started") and len(d.there["person_sound"].given) == 8


def test_devices_that_do_not_open_are_told_and_tried_again(make):
    d = make(screen=RuntimeError("no screen 2"), sound=(sound := Sound()))
    d.open()
    assert events(d) == [("opened", {"person_sound": "Imitated sound card"}, {"person_screen": "no screen 2"}, {})]
    d.there["person_screen"] = Screen()
    d._command("open")
    labels, errors, _ = of(events(d), "opened")[0]
    assert set(labels) == {"person_screen", "person_sound"} and not errors and d.devices["person_sound"] is sound

    def close():
        raise OSError("is stuck")
    sound.close = close
    assert d.close() == "person_sound: is stuck" and d.there["person_screen"].closed


def test_the_program_tells_how_it_ended(make, monkeypatch):
    from pyris.engine import workers
    monkeypatch.setattr(workers, "_high_priority", lambda: None)
    for screen, problem in ((Screen(fails_at=0), "the cable is out"), (Screen(), "")):
        d = make(screen=screen)
        if not problem:
            d.commands.put(("end",))
        show_.run(d.cfg, d.commands, d.events, d.numbers)
        assert events(d)[-1] == ("ended", problem) and screen.closed


# ------------------------------------------------------------------ sounds
def test_sounds_count_when_they_have_left_the_card(make):
    d = make(sound=(sound := Sound()))
    d.open()
    d._command("start", quick(conditions=TONES, sound=CARD))
    (plan, start), = of(events(d), "started")
    assert [at - start for _, at, _ in sound.given] == pytest.approx(plan["begins"])
    a = max(abs(sound.given[0][2]).ravel())
    assert a == pytest.approx(0.1, rel=0.02)  # 60 dB of 80 dB
    sound.says, sound.trouble = [(0, start + 0.01), (1, start + 0.07)], "The sound came late."
    d._listen()
    seen = events(d)
    names = [plan["names"][w] for w in d.plan.which[:2]]
    assert of(seen, "shown") == [([(0, start + 0.01, names[0]), (1, start + 0.07, names[1])],)] and of(seen, "log") == [("The sound came late.", "ERROR")]
    # a sound with a picture: the picture counts, not the sound
    both = [{**c, "pattern": s_.CHECKERBOARD} for c in TONES]
    d.devices["person_screen"] = Screen()
    d._command("start", quick(conditions=both, sound=CARD))
    sound.says = [(0, d.start)]
    d._listen()
    assert not of(events(d), "shown")
    before = sound.stops
    d._command("stop")
    assert sound.stops > before


# ------------------------------------------------------------------ headset and virtual reality
def test_the_headset_is_heard(make):
    d = make(screen=(glasses := Glasses()), simulated=False)
    d.open()
    assert of(events(d), "opened")[0][2] == {"code": "1"}
    d._command("do", "code"), d._command("do", "cable")
    seen = events(d)
    assert glasses.done == ["code", "cable"] and of(seen, "log") == [("A new code.", "INFO")]
    d._command("start", quick())  # no measures of a screen are needed
    assert glasses.plan is d.plan and d.plan.begins[0] >= 0.3
    glasses.says = [(0, 5.0), (99, 6.0)]
    d._listen(), d._listen()
    seen = events(d)
    assert of(seen, "words") == [("ok", "worn")] and of(seen, "shown") == [([(0, 5.0, "checks")],)]  # there is no trial 99
    d.start -= 100  # all is over
    d._listen()
    assert of(events(d), "over") == [(True,)] and glasses.plan is None
    # a level that cannot be given is refused before anything is sent
    assert "Measure it at the ear" in refused(d, quick(conditions=TONES)) and glasses.plan is None


def world(kind, by, **more):
    s = quick(show=s_.WORLD_)
    s["world"].update(stimulus=kind, by=by, minutes=0.05)
    s["world"].update(more)
    return s


def test_the_headset_in_the_virtual_reality(make):
    d = make(screen=(glasses := Glasses()), simulated=False)
    d.open()
    d._command("start", world("tunnel", w_.WALK))
    assert glasses.plan is d.plan and of(events(d), "started")[0][0]["title"] == "Tunnel"
    row = [1.0] * len(HEAD)
    glasses.says, glasses.ways = [(0, 5.0, "Tunnel begins")], [row]
    glasses.seen = {"scene": 1, "position": 0.5, "tunnel": (6.0, 12.0, 5.0, 4.0)}
    d._listen()
    seen = events(d)
    assert of(seen, "shown") == [([(0, 5.0, "Tunnel begins")],)] and of(seen, "walked") == [([row],)]
    assert d.values.all[-1]["scene"] == 1 and d.values.all[-1]["position"] == 0.5


def test_a_world_on_the_screen_tells_its_events_and_sounds_at_the_target(make):
    s = world("tunnel_2d", w_.STICK, speed_m_s=60.0)
    s["world"]["reward"].update(tone_hz=1000.0, tone_ms=20.0, level_db=60.0)
    d = make(screen=(screen := Screen()), sound=(sound := Sound()))
    d._who = None
    begin = d._start

    def start(settings):
        begin(settings)
        d._who = lambda t: (0.0, 0.0, 0.0, 0.0, 1.0)  # straight ahead
    d._start = start
    seen = go(d, ("start", s))
    shown = [row for rows, in of(seen, "shown") for row in rows]
    reached = [at for _, at, name in shown if name == "target reached"]
    assert shown[0][2] == "2D tunnel begins" and [k for k, *_ in shown] == list(range(len(shown)))
    assert reached and [at for _, at, _ in sound.given] == pytest.approx(reached) and abs(sound.given[0][2]).max() == pytest.approx(0.01, rel=0.02)  # 60 of 100 dB
    rows = [r for rows, in of(seen, "walked") for r in rows]
    assert len(rows) > 100 and len(rows[0]) == len(HEAD) and (np.diff([r[0] for r in rows]) > 0).all()
    assert len(d.values.all) == len([p for _, p in screen.pictures if "scene" in p])


# ------------------------------------------------------------------ the object that talks to it
class Program:
    """In place of the process."""
    alive = True

    def __init__(self, **_):
        pass

    def start(self):
        pass

    def is_alive(self):
        return self.alive


@pytest.fixture
def person(monkeypatch):
    log, marks = [], []
    recorder = SimpleNamespace(state="listening", writes_to=None, ended=0)

    def end():
        if recorder.ended is None:
            raise RuntimeError("no")
        recorder.ended += 1
        recorder.state = "saving"
    recorder.end_recording = end
    monkeypatch.setattr(person_engine.mp, "get_context", lambda how: SimpleNamespace(Queue=queue.Queue, Array=lambda *a, **k: [0.0] * 3, Process=Program))
    monkeypatch.setattr(person_engine, "Replica", lambda *a: SimpleNamespace(values=None, close=lambda: None))
    monkeypatch.setattr(person_engine, "end_process", lambda p, s: not getattr(p, "stuck", False))
    cfg = {"hardware": {"person_screen": "simulated"}, "person_stimuli": quick(), "simulation": {}, "_name": "x"}
    p = person_engine.PersonStimuli(cfg, lambda text, level="INFO": log.append((text, level)), marks.extend, recorder)
    p.LOOK_S = 0.01
    p.log, p.put_marks = log, marks

    def wait(true):
        end = time.monotonic() + 10
        while not true():
            assert time.monotonic() < end, log
            time.sleep(0.005)
    p.wait = wait
    yield p
    p.process.alive = True
    p._events.put(("ended", ""))
    p.close()


OPENED = ("opened", {"person_screen": "Screen A"}, {}, {})


def test_it_goes_with_a_recording_and_ends_it(person):
    p, sent = person, person._commands
    with pytest.raises(RuntimeError, match="not connected yet"):
        p.start()
    p._events.put(OPENED)
    p.wait(lambda: not p.starting)
    assert ("Screen A is ready for the stimuli.", "INFO") in p.log
    p.recorder.state = "recording"
    assert sent.get(timeout=5)[0] == "start" and p.showing
    p._events.put(("started", {"seed": 7, "lasts_s": 60.0, "trials": 8}, 100.0))
    p._events.put(("shown", [(0, 101.0, "a"), (1, 102.0, "b")]))
    p._events.put(("over", True))
    p.wait(lambda: p.recorder.ended)
    assert p.put_marks == p.marks == [(101.0, "a"), (102.0, "b")] and p.about() == {"number_of_the_order": 7, "lasts_s": 60.0}
    assert ("All trials were shown. 2 of 8.", "INFO") in p.log and not p.showing and p.recorder.ended == 1
    # the next recording ends before the stimuli: they stop too
    p.recorder.state = "recording"
    assert sent.get(timeout=5)[0] == "start"
    p.recorder.state = "saving"
    assert sent.get(timeout=5) == ("stop",)
    p._events.put(("over", False))
    p.wait(lambda: not p.showing)
    assert p.recorder.ended == 1


def test_stimuli_that_were_started_by_hand_do_not_end_a_recording(person):
    p = person
    p.settings["with_recording"] = False
    p._events.put(OPENED)
    p.wait(lambda: not p.starting)
    p.recorder.state = "recording"
    p.start()
    p._events.put(("over", True))
    p.wait(lambda: not p.showing)
    assert p.recorder.ended == 0
    # one that cannot be ended is told
    p.settings["with_recording"], p.recorder.state = True, "listening"
    time.sleep(0.1)
    p.recorder.state, p.recorder.ended = "recording", None
    p.wait(lambda: p.showing)
    p.wait(lambda: p._with)
    p._events.put(("over", True))
    p.wait(lambda: ("The recording could not be ended after the stimuli: no", "ERROR") in p.log)


def test_what_goes_wrong_leaves_the_recording_alone(person):
    p = person
    p._events.put(("opened", {}, {"person_screen": "no screen 2"}, {}))
    p.wait(lambda: not p.starting)
    p.recorder.state = "recording"
    p.wait(lambda: any(t.startswith("The recording runs without stimuli: The screen for the participant cannot be used: no screen 2") for t, _ in p.log))
    p.connect()
    assert p._commands.get(timeout=5) == ("open",) and p.starting
    p._events.put(OPENED)
    p.wait(lambda: not p.starting)
    p.start()
    p._events.put(("failed", "the cable is out"))
    p.wait(lambda: not p.showing)
    assert p.problem == "the cable is out" and p.recorder.ended == 0
    # the program crashes
    p.process.alive = False
    p.wait(lambda: p.ended)
    assert any("it has crashed or was ended from outside. The recording goes on." in t for t, _ in p.log) and p.recorder.state == "recording"
    with pytest.raises(RuntimeError, match="has ended. Restart pyRIS"):
        p.start()
    p.process.stuck = True
    assert p.close() == "The program for the stimuli had to be ended."


# ------------------------------------------------------------------ where the person was
def test_a_way_that_cannot_be_written_is_told_once(tmp_path):
    said = []
    way = WayFile(lambda *a: said.append(a))
    row = [100.0, *[0.5] * (len(HEAD) - 1)]
    way.add([row], None)
    way.add([row, row], (tmp_path, "a"))
    way.close("b")
    way.add([row], (tmp_path, "a"))
    way.close("a")
    lines = (tmp_path / "a_walk.csv").read_text().splitlines()
    assert lines[0].split(",") == [CLOCK, *HEAD[1:]] and len(lines) == 4 and lines[1].startswith("100.000000,0.5,")
    way.add([row], (tmp_path / "none", "c"))
    way.add([row], (tmp_path / "none", "c"))
    assert len(said) == 1 and "cannot be saved" in said[0][0] and said[0][1] == "ERROR"

    class Full:
        def write(self, _):
            raise OSError("disk full")

        def close(self):
            raise OSError("disk full")
    way.add([row], (tmp_path, "d"))
    way._file.close()
    way._file = Full()
    way.add([row], (tmp_path, "d"))
    way.add([row], (tmp_path, "d"))
    assert len(said) == 2 and "disk full" in said[1][0]
    assert "keeps the clock of the computer" in give_time(tmp_path / "nothing.csv", tmp_path / "no.csv", [(1.0, "a")])


# ------------------------------------------------------------------ settings that are refused
@pytest.mark.parametrize("change, words", [
    ({"show": "nothing"}, "there is no 'nothing'"), ({"trial_s": 3.0}, "a shortest and a longest"), ({"trials": 2.5}, "whole number"), ({"seed": True}, "whole number"), ({"grey": float("nan")}, "The grey"),
    ({"dot": "purple"}, "Fixation dot"), ({"order": s_.RANDOM, "conditions": [{**s_.CONDITION, "name": "a", "share": 0.0}]}, "All shares are 0"),
    ({"order": s_.ODDBALL, "conditions": TONES, "rare": 0.5, "standards_between": 5}, "at most 17%"),
    ({"conditions": [{**TONES[0], "tone_ms": 5.0}]}, "too short to rise"), ({"conditions": [{**TONES[0], "tone_ms": 500.0}]}, "before the sound ends"),
    ({"screen": {**s_.PERSON_STIMULI["screen"], "distance_cm": 1.0}}, "viewing distance"), ({"sound": {**CARD, "full_scale_db": 500.0}}, "level at the largest value")])
def test_more_that_cannot_be_used(change, words):
    s_.check(quick())
    with pytest.raises(ValueError, match=words):
        s_.check(quick(**change))


def test_the_tone_at_the_target_has_the_same_limit():
    s = world("tunnel_2d", w_.STEADY)
    s["world"]["reward"].update(tone_hz=1000.0, level_db=90.0)
    with pytest.raises(ValueError, match="above the limit of 85 dB"):
        s_.check(s)
