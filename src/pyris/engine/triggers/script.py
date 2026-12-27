"""A trigger that a user has written: a short Python script with a function trigger(...).

    def trigger(Running, time_s, new):
        return Running[-new:].max() > 2 and time_s[-1] > 10

The function names what it needs: the traces by their names (names_in_script), and what is in OTHERS. It is called whenever new samples were read, and the
trigger comes when its answer changes from False to True.

It runs in a process of its own. Whatever it does, the recorder goes on reading: samples are only laid ready for it, and a script that does not answer within LATE_S
is ended and told. If it is slower than the samples come, it gets several blocks at once.
"""

from __future__ import annotations

import ast
import difflib
import keyword
import multiprocessing as mp
import re
import threading
import traceback
from collections import deque
from dataclasses import dataclass
from functools import lru_cache

FILE = "trigger script"  # what Python calls it in an error
START_S = 60.0  # until the process is there; it may have to load large packages
LATE_S = 5.0  # for one answer
SECONDS, MOST_SECONDS = 1.0, 60.0  # of each trace that the function gets, unless the script says otherwise
TRY_S = 15.0  # a try takes no longer

# name -> (what it is, unit)
OTHERS = {
    "time_s": ("Time of each of these samples, from the start of the recording. Not a number (nan) while no recording runs", "s"),
    "new": ("How many of the samples are new since the last call", ""),
    "rate": ("Samples per second of each trace", "Hz"),
    "recording": ("True while a recording runs", ""),
    "given": ("How many times this trigger has come in this recording", ""),
    "memory": ("A dict of your own. It keeps what you put into it, and is empty again when a recording begins", "")}

TEMPLATE = '''# pyRIS calls trigger() whenever new samples were read. The trigger comes when its answer
# changes from False to True. Name in the brackets what you need from the list beside:
# each trace is an array with its last second, the newest sample last.
SECONDS = 1.0  # so much of each trace


def trigger({trace}, time_s, new):
    return {trace}[-new:].max() > 2.0 and time_s[-1] > 10
'''


class ScriptError(Exception):
    """In words for the user."""


@dataclass(frozen=True)
class Data:
    """One thing that a script can use."""
    name: str  # in the script
    what: str
    unit: str = ""
    trace: str = ""  # its name in the list of traces; empty: it is none
    group: str = ""  # where it comes from; empty: the auxiliary recorder, or pyRIS itself


@dataclass(frozen=True)
class Look:
    """What a script says before it runs."""
    problems: tuple[str, ...]
    uses: tuple[str, ...] = ()


# ---------------------------------------------------------------------- names
def names_in_script(traces) -> dict[str, str]:
    """name in the script -> trace. The same as in the recorder, where Python allows that."""
    out: dict[str, str] = {}
    for trace in traces:
        name = re.sub(r"\W+", "_", str(trace), flags=re.ASCII).strip("_") or "trace"
        name = f"trace_{name}" if name[0].isdigit() else name
        taken = {*out, *OTHERS, *keyword.kwlist, "trigger", "SECONDS"}
        out[name if name not in taken else next(n for k in range(2, 10000) if (n := f"{name}_{k}") not in taken)] = trace
    return out


def data_of(channels) -> list[Data]:
    """All that is recorded and what else a script can use. channels: those of the recorder, and the signals beside them (live.py)."""
    about = {c["name"]: c for c in channels}
    out = []
    for name, trace in names_in_script(about).items():
        c = about[trace]
        words = str(c.get("description") or "").strip()
        levels = str(c.get("key") or "").strip()
        if levels and levels != "analog":
            words = f"{words} {levels} at {c.get('values') or '?'} V".strip()
        out.append(Data(name, words or "No description (Channels page)", c.get("unit", "V"), trace, c.get("group") or ""))
    return out + [Data(name, words, unit) for name, (words, unit) in OTHERS.items()]


def needed(text: str, traces) -> list[int]:
    """The numbers of the traces that this script names, in its order."""
    known, all_of_them = names_in_script(traces), list(traces)
    return [all_of_them.index(known[name]) for name in look_at(text, tuple(traces)).uses if name in known]


@lru_cache(maxsize=64)
def look_at(text: str, traces: tuple) -> Look:
    """What is wrong with it as far as can be said without running it."""
    if not text.strip():
        return Look(("Write the script of the trigger, or load a file.",))
    try:
        tree = ast.parse(text, FILE)
    except (SyntaxError, ValueError) as error:
        line = getattr(error, "lineno", None)
        return Look((f"{f'Line {line}: ' if line else ''}{getattr(error, 'msg', error)}.",))
    found = [f for f in tree.body if isinstance(f, ast.FunctionDef) and f.name == "trigger"]
    if not found:
        return Look(("The script needs a function trigger(...).",))
    a, known = found[-1].args, {**names_in_script(traces), **OTHERS}
    if a.vararg or a.kwarg:
        return Look((f"Line {found[-1].lineno}: name what trigger(...) needs, without *.",))
    places = [*a.posonlyargs, *a.args]
    free = {x.arg for x in places[len(places) - len(a.defaults):]} if a.defaults else set()
    free |= {x.arg for x, default in zip(a.kwonlyargs, a.kw_defaults) if default is not None}
    problems = []
    for x in (*places, *a.kwonlyargs):
        if x.arg not in known and x.arg not in free:
            near = difflib.get_close_matches(x.arg, known, 1) or [n for n in known if n.lower() == x.arg.lower()]
            problems.append(f"Line {x.lineno}: there is no data called {x.arg}." + (f" Did you mean {near[0]}?" if near else ""))
    own = {x.arg for x in ast.walk(tree) if isinstance(x, ast.arg)} | {x.id for x in ast.walk(tree) if isinstance(x, ast.Name) and not isinstance(x.ctx, ast.Load)} \
        | {(x.asname or x.name).split(".")[0] for x in ast.walk(tree) if isinstance(x, ast.alias)}
    for x in dict((x.id, x) for x in reversed(list(ast.walk(found[-1]))) if isinstance(x, ast.Name) and x.id in known and x.id not in own).values():
        problems.append(f"Line {x.lineno}: put {x.id} into the brackets of trigger(...).")
    if a.posonlyargs:
        problems.append(f"Line {found[-1].lineno}: leave out the / in trigger(...).")
    return Look(tuple(problems), tuple(x.arg for x in (*places, *a.kwonlyargs) if x.arg in known))


# ---------------------------------------------------------------------- in the process of the script
def _where(error: BaseException) -> str:
    """The error with the line of the script."""
    if isinstance(error, SyntaxError) and error.filename == FILE:
        return f"line {error.lineno}: {error.msg}"
    lines = [f.lineno for f in traceback.extract_tb(error.__traceback__) if f.filename == FILE]
    return (f"line {lines[-1]}: " if lines else "") + f"{type(error).__name__}: {error}"


class _Kept:
    """The last samples of one trace, always in one piece: so many as the script asked for, or all new ones if a slow script gets more at once."""

    def __init__(self, n: int):
        import numpy as np
        self.n, self.end, self._more = n, 0, None
        self._v = np.empty(3 * n)

    def add(self, new) -> None:
        self._more = new if len(new) > self.n else None
        new = new[-self.n:]
        if self.end + len(new) > len(self._v):
            rest = self._v[max(0, self.end - self.n + len(new)):self.end] if len(new) < self.n else self._v[:0]
            self._v[:len(rest)] = rest.copy()
            self.end = len(rest)
        self._v[self.end:self.end + len(new)] = new
        self.end += len(new)

    def now(self):
        return self._more if self._more is not None else self._v[max(0, self.end - self.n):self.end]


def _work(conn, text: str, traces: dict, uses: tuple, rate: float) -> None:
    """traces: name in the script -> column of the blocks."""
    parent = mp.parent_process()
    if parent is not None:  # pyRIS was ended by force: a script that never comes to its end would go on for ever
        import os
        threading.Thread(target=lambda: (parent.join(), os._exit(1)), daemon=True).start()
    try:
        import numpy as np
        space = {"__name__": FILE.replace(" ", "_"), "print": lambda *words, **_: conn.send(("said", " ".join(map(str, words))[:300]))}
        exec(compile(text, FILE, "exec"), space)  # the user's own script
        trigger, seconds = space["trigger"], float(space.get("SECONDS", SECONDS))
        if not 0 < seconds <= MOST_SECONDS:
            raise ValueError(f"SECONDS has to be above 0 and at most {MOST_SECONDS:g}")
        n = max(1, round(seconds * rate))
        kept = {name: _Kept(n) for name in traces}
        memory: dict = {}
        before, begun = False, None
        conn.send(("ready",))
        while (item := conn.recv()) is not None:
            first, start, given, block = item
            if start is not None and start != begun:
                begun = start
                memory.clear()
            for name, column in traces.items():
                kept[name].add(block[:, column])
            have = {name: k.now() for name, k in kept.items()}
            end = first + len(block)
            there = len(next(iter(have.values()))) if have else max(len(block), min(n, end))
            have.update(new=len(block), rate=rate, recording=start is not None, given=given, memory=memory)
            if "time_s" in uses:
                have["time_s"] = (np.arange(end - there, end) - start) / rate if start is not None else np.full(there, np.nan)
            answer = trigger(**{name: have[name] for name in uses})
            if not isinstance(answer, (bool, np.bool_)) and answer is not None:
                raise TypeError(f"trigger() has to answer True or False, not {type(answer).__name__}")
            conn.send(("done", end - 1 if answer and not before else None))
            before = bool(answer)
    except (EOFError, OSError):
        pass  # it is not needed any more
    except BaseException as error:  # also exit() in a script
        try:
            conn.send(("error", _where(error)))
        except OSError:
            pass


class _Process:
    """The process with a script, and what is said to it and by it. Everything here waits, so it belongs into a thread of its own."""

    def __init__(self, text: str, traces, rate: float, said=lambda words: None):
        look = look_at(text, tuple(traces))
        if look.problems:
            raise ScriptError(" ".join(look.problems))
        known = names_in_script(traces)
        used = [name for name in look.uses if name in known]
        self.said = said
        context = mp.get_context("spawn")
        self._ours, theirs = context.Pipe()
        self._process = context.Process(target=_work, args=(theirs, text, {name: k for k, name in enumerate(used)}, look.uses, rate), name=FILE, daemon=True)
        self._process.start()
        theirs.close()

    def _hear(self, seconds: float):
        while True:
            try:
                if not self._ours.poll(seconds):
                    raise ScriptError(f"it gave no answer for {seconds:g} s and was ended.")
                what, *rest = self._ours.recv()
            except (EOFError, OSError):
                raise ScriptError("it has ended by itself.") from None
            if what == "error":
                raise ScriptError(rest[0])
            if what == "said":
                self.said(rest[0])
            else:
                return rest

    def wait_ready(self) -> None:
        self._hear(START_S)

    def ask(self, first: int, start: int | None, given: int, block) -> int | None:
        """block: only what the script needs, see needed(). The sample at which the trigger comes, or None."""
        try:
            self._ours.send((first, start, given, block))
        except (OSError, ValueError):
            pass  # _hear knows more
        return self._hear(LATE_S)[0]

    def end(self) -> None:
        self._process.kill()
        self._process.join(5)
        self._ours.close()


class Script:
    """A script that waits for its trigger. found(sample), failed(words) and said(words) are called in a thread of its own."""

    def __init__(self, text: str, traces, rate: float, found, failed, said=lambda words: None):
        self.ready = False
        self._found, self._failed, self._rate = found, failed, rate
        self._blocks: deque = deque()
        self._new, self._over = threading.Event(), False
        self._make = lambda: _Process(text, traces, rate, said)
        self._thread = threading.Thread(target=self._run, name=FILE, daemon=True)
        self._thread.start()

    def feed(self, block, first: int, start: int | None, given: int) -> None:
        """Returns at once. block: only what the script needs, see needed(). first: number of the first sample; start: sample at which the recording began, None: none runs."""
        self._blocks.append((first, start, given, block))
        if not self.ready:
            while len(self._blocks) > 1 and first + len(block) - self._blocks[1][0] > self._rate:  # the last second is enough to begin with
                self._blocks.popleft()
        self._new.set()

    def end(self) -> None:
        """Nothing is found any more. Returns at once."""
        self._over = True
        self._new.set()

    def _take(self) -> list[tuple]:
        """What has come since the last answer, in pieces of the same recording."""
        import numpy as np
        out: list[list] = []
        while self._blocks:
            first, start, given, block = self._blocks.popleft()
            if out and out[-1][1] == start:
                out[-1][2:] = given, [*out[-1][3], block]
            else:
                out.append([first, start, given, [block]])
        return [(first, start, given, np.concatenate(blocks)) for first, start, given, blocks in out]

    def _run(self) -> None:
        process = None
        try:
            process = self._make()
            process.wait_ready()
            self.ready = True
            while not self._over:
                self._new.wait()
                self._new.clear()
                for part in self._take():
                    at = process.ask(*part)
                    if self._over:
                        return
                    if at is not None:
                        self._found(at)
        except Exception as error:
            if not self._over:
                self._failed(str(error) or type(error).__name__)
        finally:
            self.ready = False
            if process is not None:
                process.end()


def tried(text: str, traces, rate: float, samples, block: int, start: int | None = 0, said=lambda words: None) -> list[int]:
    """The samples at which the trigger would have come, for recorded samples of what the script needs, see needed(), that are given block by block. ScriptError if it fails. It waits, up to TRY_S and START_S."""
    import time
    process = _Process(text, traces, rate, said)
    try:
        process.wait_ready()
        out, until = [], time.monotonic() + TRY_S
        for first in range(0, len(samples), block):
            if (at := process.ask(first, start, len(out), samples[first:first + block])) is not None:
                out.append(at)
            if time.monotonic() > until:
                raise ScriptError(f"it is too slow: {first / rate:.1f} s of data took {TRY_S:g} s.")
        return out
    finally:
        process.end()
