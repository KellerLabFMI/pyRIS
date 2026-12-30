"""What must not be lost of the auxiliary recorder, in a process of its own: it reads the board, cuts out the recordings and writes the .lvd files. No Qt.

    [process]  board -> reader -> memory that is shared -> program with the window: stimulation, training, live traces (engine.py)
                              \\-> queue -> writer (splitter.py, .lvd)

The photometry has its lights here as well: without them its recording is worth nothing. The stimulation lines and the valves stay with the window's program, because
nobody could stop them without it; they are set low when it has gone (last_resort.py).

The window's program is never waited for. If it stands still, the samples in the shared memory are written over and it has to begin anew, but the files are whole. If
it has gone (alone.py), a recording goes on until the start signal ends, with all its files, and is completed here: stack ID and .ach file. Then the lights are
switched off and the process ends; it does so at once if nothing is recorded.

board.py is the other side.
"""

from __future__ import annotations

import copy
import datetime
import queue
import socket
import sys
import threading
import time
from functools import partial
from multiprocessing import shared_memory
from pathlib import Path

import numpy as np

from ... import drivers
from .. import savefile, stackid
from ..alone import Alone
from ..config import resolve_path
from ..endings import raw_ending
from ..growing import Insist
from ..hangs import tell_alive
from ..resources import share_of_memory
from . import lvdfile
from .edges import TRIGGER, EdgeTeller, place
from .follower import Follower
from .settings import saves
from .splitter import Splitter
from .start_signal import Teller, name_for

FOLLOWS_S = 1.0  # the signal low for less: next file of the same recording (pyRIS makes a gap of 10 ms)
WRITTEN, ENDED, BLOCK, LED, HEAD = range(5)  # numbers that both sides see: samples in the shared memory; no more come; samples of a block, 0: as set; start signal, -1: none
SWITCH_S = 1e-4  # so long another thread may go on when the one that reads wants to
SAVED_EVERY_S = 0.1  # how much is saved is told so often
LIGHTS_EVERY_S = 0.2  # are they still played?
HANGS_S = 30.0  # the driver does not return
WITHOUT = "pyRIS ended during this recording: stimulation and training ended with it, and what they did is not written"


class _NoRoom(Exception):
    """The disk takes nothing, and the memory for what waits is nearly full."""


def claim(file: Path, also_empty: bool = False) -> bool:
    """Make the file if it is new. A second recorder that saves in the same folder may finish at the same moment. also_empty: it may have been made for this already."""
    try:
        file.open("x").close()
    except FileExistsError:
        return also_empty and file.stat().st_size == 0
    except OSError:
        pass  # renaming then says what is wrong
    return True


def give_name(file: Path, name: str, ending: str, again, also_empty: bool = False) -> str:
    """The recording gets the name with its stack ID. Why it did not, or an empty text."""
    folder = file.parent
    if (folder / f"{name}{ending}").exists() or not claim(folder / f"{name}.ach", also_empty):
        return f"there are files of {name} already, they were not touched"
    try:
        again(partial(savefile.replace, file, folder / f"{name}{ending}"))
    except OSError as error:
        (folder / f"{name}.ach").unlink(missing_ok=True)
        return f"could not be renamed to {name}: {error}"
    return ""


class _File:
    """One recording on its way to the disk."""

    def __init__(self, part, rate: float, cfg: dict):
        self.part, self.rate, self.cfg = part, rate, cfg
        columns = [k for k, c in enumerate(cfg["channels"]) if saves(cfg, c)]
        self.channels = [cfg["channels"][k] for k in columns]
        self.left_out = [c["name"] for c in cfg["channels"] if not saves(cfg, c)]
        self.columns = columns if self.left_out else None  # None: all, nothing has to be picked
        self.raw = raw_ending(cfg, ".lvd")
        self.writer = None
        self.problems: list[str] = []
        self.failed = False  # writing: the rest is not tried any more
        self.missing = 0  # samples that could not be written
        self.base = self.temporary = ""  # until it is completed they are the same
        self.started = datetime.datetime.now()
        self.number: int | None = None  # as the window's program tells it
        self.lit, self.photometry = {}, {}
        self.told = 0.0

    def facts(self) -> dict:
        p = self.part
        return {"rise": p.rise, "first": p.first, "follows": p.follows, "whole": p.whole, "fall": p.fall, "end": p.end, "base": self.base, "started": self.started,
                "path": str(self.writer.path) if self.writer else "", "samples": self.writer.samples if self.writer else 0, "missing": self.missing,
                "problems": list(self.problems)}


class Core:
    def __init__(self, cfg: dict, tell, head, bell, lights=None, hosted: bool = False):
        """tell(kind, ...): a message to the window's program, never waits. head: the numbers of both sides. bell: rung with every block. lights: ../photometry/lights.py.
        hosted: this recorder is a page of the program that starts the recordings."""
        self.cfg, self.tell, self.head, self.bell, self.lights, self.hosted = cfg, tell, head, bell, lights, hosted
        self.device = None
        self.alone = False
        self.lit: dict = {}  # what the lights are set to
        self.lit_with: dict = {}  # and the settings that they had then
        self.dark = ""  # why they were found off
        self._memory = None
        self._halt = threading.Event()
        self._threads: list[threading.Thread] = []
        self._read_at = None  # monotonic time of the last samples, while it reads
        self._busy = False  # a recording runs, or its next file may come
        self._rest: queue.SimpleQueue | None = None  # for the answer of the reader, while rest() waits for it
        self._ended: dict[str, _File] = {}  # temporary name -> not completed yet by the window's program
        self._files: dict = {}
        self._pre, self._post = 0.0, 0.0
        self._follower: Follower | None = None
        self._rises: dict | None = None

    def _log(self, text: str, level: str = "INFO") -> None:
        self.tell("log", text, level)

    # ------------------------------------------------------------------ commands: from here on, each has an answer
    def open(self, cfg: dict) -> dict:
        """cfg: the settings as they are now, they may have been changed since the last try."""
        self.cfg.update(cfg)
        if self.device is None:
            links = {"wires": self.lights.wires} if self.lights is not None else {}
            self.device, self._label, _ = drivers.connect(self.cfg, "analog_in", **links)
        return self._about()

    def _about(self) -> dict:
        d = self.device
        return {"label": self._label, "limits": d.limits, "inputs": tuple(d.inputs), "rate": d.rate, "block": d.block, "simulated": d.simulated}

    def reopen(self) -> dict:
        """It may have been without its cable."""
        self.device.close()
        self.device.open()
        return self._about()

    def use(self, sections: dict) -> None:
        self.cfg.update(copy.deepcopy(sections))
        if self.device is not None:
            self.device.use(sections)

    def leader(self) -> dict | None:
        """Of a simulated board, which plays the main program as well."""
        return self.device.leader()

    def light(self, name: str, sections: dict, *args):
        """A method of the lights, with the settings as they are in the window now."""
        self.lights.cfg.update(sections)
        out = getattr(self.lights, name)(*args)
        if name == "on":
            self.dark, self.lit, self.lit_with = "", out, copy.deepcopy(sections.get("photometry") or self.lights.cfg["photometry"])
        elif name in ("off", "close"):
            self.lit = {}
        lights = self.lights
        return out, {"label": lights.label, "error": lights.error, "is_on": lights.is_on, "late": lights.late, "limits": {e["name"]: lights.limit(e["name"]) for e in lights.entries()}}

    def start(self, cfg: dict, folder: str, memory: str, rows: int, room: tuple) -> dict:
        """memory: name of the shared memory. room: (s, bytes) that may wait for the disk, and how long it is tried after the end."""
        self.join(5)
        self.cfg.update(cfg)
        d, a, r = self.device, self.cfg["analog_in"], self.cfg["recorder"]
        self._take_memory(memory, rows, len(self.cfg["channels"]))
        d.start()
        rate, self._block = d.rate, d.block  # as it is written; read() can give smaller ones
        self._pre, self._post = float(r["pre_s"]), float(r["post_s"])
        self._folder = Path(folder)
        self._quick = max(1, min(d.block, round(rate * float(a["trigger_block_ms"]) / 1000)))
        seconds, most, self._last_s = room
        waits = int(min(most, share_of_memory()) / (8 * self._block * len(self.cfg["channels"])))
        blocks: queue.Queue = queue.Queue(maxsize=max(10, round(seconds * rate / self._block), waits))
        self._halt, self._read_at, self._rises, self._busy = threading.Event(), time.monotonic(), None, False
        self._blocks = blocks
        self._threads = [threading.Thread(target=self._read, args=(self._halt, blocks), name="read board", daemon=True),
                         threading.Thread(target=self._write_loop, args=(self._halt, blocks, rate), name="write", daemon=True)]
        for t in self._threads:
            t.start()
        return self._about()

    def _take_memory(self, memory, rows, columns) -> None:
        self._leave_memory()
        self._memory = shared_memory.SharedMemory(name=memory)
        self._ring = np.ndarray((rows, columns), np.float64, self._memory.buf)

    def _leave_memory(self) -> None:
        self._ring, memory, self._memory = None, self._memory, None
        if memory is not None:
            memory.close()

    def stop(self) -> None:
        """No more samples. What was read is still written."""
        self._halt.set()
        if self._threads:
            self._threads[0].join(15)
            if self._threads[0].is_alive():
                raise RuntimeError("The board does not answer.")

    def rest(self) -> bool:
        """Stop reading, but only between two recordings. False: one runs, and it goes on. The thread that reads decides it, so that no recording can begin meanwhile."""
        if self._halt.is_set() or not self._threads:
            return True
        self._rest = answer = queue.SimpleQueue()
        end = time.monotonic() + 15
        while self._threads[0].is_alive():
            try:
                return answer.get(timeout=0.05)
            except queue.Empty:
                if time.monotonic() > end:
                    self._rest = None
                    raise RuntimeError("The board does not answer.") from None
        return True

    def join(self, seconds: float) -> None:
        for t in self._threads:
            t.join(seconds)

    def close(self) -> None:
        """The files first: they are complete when this returns."""
        try:
            self.stop()
            self.join(self._last_s + 10 if self._threads else 0)
        finally:
            self._leave_memory()
            device, self.device = self.device, None
            try:
                if self.lights is not None:
                    self.lights.close()
            finally:
                if device is not None:
                    device.close()

    # ------------------------------------------------------------------ told by the window's program, without an answer
    def times(self, pre_s: float, post_s: float) -> None:
        self._pre, self._post = pre_s, post_s

    def _known(self, name: str) -> _File | None:
        return next((f for f in (*list(self._files.values()), *list(self._ended.values())) if f.temporary == name), None)

    def number(self, name: str, number: int | None) -> None:
        """name: the temporary one of the recording."""
        if f := self._known(name):
            f.number = number

    def rises(self, name: str, state: dict) -> None:
        """What the window's program knows about the stack IDs, with the start signal of this recording as the last one."""
        if f := self._known(name):
            self._rises = {**state, "rise": f.part.rise}

    def completed(self, name: str) -> None:
        self._ended.pop(name, None)

    # ------------------------------------------------------------------ reading
    def _tellers(self, trigger: dict) -> list:
        """For the other programs on this computer: (what is told, feed(block), end()). Whatever happens there, the recording goes on."""
        if not (name := name_for(self.cfg, drivers.is_simulated(self.cfg, "analog_in"))):
            return []
        d, out, volts, channels = self.device, [], float(trigger["threshold_v"]), self.cfg["channels"]
        k = [c["name"] for c in channels].index(trigger["channel"])
        digital = [n for n, c in enumerate(channels) if n == k or "analog" not in str(c.get("key", ""))]
        for what, make, columns in (("The start signal is not told to the behaviour camera", lambda: Teller(name), k),
                                    ("Pulses of a behaviour camera are not told to its program",
                                     lambda: EdgeTeller([place(name, TRIGGER if n == k else channels[n]["name"]) for n in digital]), digital)):
            try:
                tells = make()
                tells.begin(d.rate, d.block / d.rate)
                out.append((what, tells, lambda block, tells=tells, columns=columns: tells.feed(block[:, columns] > volts)))
            except Exception as error:
                self._log(f"{what}: {error}", "WARN")
        return out

    def _read(self, halt, blocks) -> None:
        d, head, ring, reason, at = self.device, self.head, self._ring, "", 0
        parts: list = []  # of the next block for the disk
        trigger, last_high = self.cfg["trigger"], None  # last_high: number of the last sample with the start signal
        k, volts = [c["name"] for c in self.cfg["channels"]].index(trigger["channel"]), float(trigger["threshold_v"])

        def pass_on():
            block = parts[0] if len(parts) == 1 else np.concatenate(parts)
            parts.clear()
            blocks.put(block, timeout=5)
        tellers = self._tellers(trigger)
        try:
            while not halt.is_set():
                if head[LED] >= 0:
                    d.led = bool(head[LED])  # a simulated board has no wire
                d.block = self._quick if head[BLOCK] else self._block
                block = d.read()
                self._read_at = time.monotonic()
                n, size = len(block), len(ring)
                last, begin = block[-size:], (at + max(0, n - size)) % size
                first = min(len(last), size - begin)  # the stimulation waits for these, so they go before all else
                ring[begin:begin + first] = last[:first]
                ring[:len(last) - first] = last[first:]
                at += n
                head[WRITTEN] = at
                self.bell.release()
                for told in list(tellers):
                    try:
                        told[2](block)
                    except Exception as error:
                        tellers.remove(told)
                        self._log(f"{told[0]} any more: {error}", "WARN")
                parts.append(block)
                if sum(map(len, parts)) >= self._block:
                    pass_on()
                if len(high := np.flatnonzero(block[:, k] > volts)):
                    last_high = at - n + int(high[-1])
                if self._rest is not None:
                    answer, self._rest = self._rest, None
                    if rests := last_high is None or at - last_high > round(self._post * d.rate) + 1:
                        halt.set()  # not one more sample is read
                    answer.put(rests)
        except queue.Full:
            reason = "The disk does not keep up with writing"
        except Exception as error:
            reason = str(error) or type(error).__name__
        finally:
            for _, tells, _ in tellers:
                tells.end()
            if parts and not reason.startswith("The disk"):
                try:
                    pass_on()
                except queue.Full:
                    reason = reason or "The disk does not keep up with writing"
            d.block = self._block
            try:
                d.stop()
            except Exception as error:
                reason = reason or f"The board could not be stopped: {error}"
            halt.set()
            self._read_at = None
            self._lights_off()
            self.tell("ended", reason)
            head[ENDED] = 1
            self.bell.release()
            blocks.put(reason)  # what was read before is still written

    def _lights_off(self) -> None:
        """They never stay on when nothing is read any more. The window's program says so, and asks again if it did not work."""
        if self.lights is not None and self.lights.is_on:
            try:
                self.lights.off()
            except Exception as error:
                self._log(str(error), "ERROR")

    def look_at_lights(self) -> None:
        if self.lights is not None and self.lights.is_on and not self.dark:
            try:
                self.lights.check()
            except Exception as error:
                self.dark = str(error) or type(error).__name__
                self.tell("dark", self.dark)
                if self.alone:
                    self._lights_off()

    # ------------------------------------------------------------------ writing
    def _write_loop(self, halt, blocks, rate) -> None:
        trigger = self.cfg["trigger"]
        insist = Insist(lambda text: self._log(text, "WARN"), halt.is_set, "The samples", give_up_s=self._last_s)

        def again(do):
            """Until it works, as long as there is room for what comes in meanwhile."""
            def once():
                try:
                    return do()
                except FileExistsError:
                    raise
                except OSError as error:
                    if blocks.qsize() > 0.9 * blocks.maxsize:
                        raise _NoRoom(str(error)) from error
                    raise
            return insist(once, self._folder)
        self._again, files, why = again, self._files, ""
        cut = Splitter([c["name"] for c in self.cfg["channels"]].index(trigger["channel"]), float(trigger["threshold_v"]), 0, 0, round(FOLLOWS_S * rate))
        try:
            while not isinstance(block := blocks.get(), str):
                cut.pre, cut.post = round(self._pre * rate), round(self._post * rate)
                for what, part, *data in cut.feed(block):
                    if what == "start":
                        self._begin(part, rate)
                    elif what == "data":
                        self._write(files[part], data[0])
                    elif what == "fall":
                        self.tell("fall", part.rise, part.fall, part.end)
                    else:
                        self._end(part)
                self._busy = cut.waits
            why = block
            for part in list(files):
                because = why or "listening was stopped"
                files[part].problems.append(f"{'ended before the signal went low' if part.fall is None else 'less than the set time after the signal'}: {because}")
                self._end(part)
        except Exception as error:  # not expected
            why = f"{type(error).__name__}: {error}"
            self._log(f"Recording has failed: {why}", "ERROR")
            halt.set()
            for part in list(files):
                files[part].problems.append(f"incomplete: {error}")
                self._end(part)
            while not isinstance(blocks.get(), str):  # the reader must not wait for room in the queue
                pass
        finally:
            self._busy = False
            self.tell("over", why)

    def _begin(self, part, rate) -> None:
        f = self._files[part] = _File(part, rate, copy.deepcopy({k: v for k, v in self.cfg.items() if not k.startswith("_")}))
        f.lit, f.photometry = self.lit, self.lit_with
        if not part.whole:
            f.problems.append("the signal was high already when listening started")
        elif (short := round(self._pre * rate) - (part.rise - part.first)) > 0:
            f.problems.append(f"{short} samples fewer before the signal than set: listening had only just started")
        name, n = f"aux_{f.started:%Y%m%d_%H%M%S}", 1
        while f.writer is None and not f.failed:
            f.base = name if n == 1 else f"{name}_{n}"
            n += 1
            if (self._folder / f"{f.base}.ach").exists():
                continue
            try:
                f.writer = self._again(partial(lvdfile.LvdWriter, self._folder / f"{f.base}{f.raw}", rate, len(f.channels), f.started,
                                               float(self.cfg["analog_in"]["range_v"])))
            except FileExistsError:
                continue
            except (OSError, _NoRoom) as error:
                self._failed(f, error)
        f.temporary = f.base
        self.tell("begin", f.facts())
        if self.alone:
            self._look_up(f)

    def _failed(self, f, error) -> None:
        f.failed = True
        f.problems.append(f"writing failed: {error}")
        self._log(f"{f.base} cannot be written, data are being lost: {error}", "ERROR")

    def _write(self, f, data) -> None:
        if not f.failed:
            try:
                self._again(partial(f.writer.write, data if f.columns is None else data[:, f.columns]))
            except (OSError, _NoRoom) as error:
                self._failed(f, error)
        if f.failed:
            f.missing += len(data)
        elif (now := time.monotonic()) - f.told >= SAVED_EVERY_S:
            f.told = now
            self.tell("saved", f.part.rise, f.writer.samples)

    def _end(self, part) -> None:
        f = self._files.pop(part)
        if f.writer is not None:
            try:
                self._again(f.writer.close)
            except (OSError, _NoRoom) as error:
                f.problems.append(f"the file could not be completed: {error}")
        self._ended[f.temporary] = f
        self.tell("end", f.facts())
        if self.alone:
            self._complete(f)

    # ------------------------------------------------------------------ without the window's program
    @property
    def records(self) -> bool:
        """A recording runs, or its next file may begin at any moment."""
        return self._read_at is not None and (self._busy or not self._blocks.empty())

    def goes_alone(self) -> None:
        """The window's program has gone."""
        self.alone = True
        if self.hosted and self.head[LED] >= 0:
            self.head[LED] = 0  # nobody follows the simulated start signal any more
        for f in list(self._files.values()):
            if f.number is None:
                self._look_up(f)

    def _look_up(self, f) -> None:
        """The stack ID, if the Main is another program."""
        if self._follower is None:
            file = str(self.cfg.get("current_stack_id_file") or "").strip()
            simulated = drivers.is_simulated(self.cfg, "analog_in")
            if self.hosted or not (file or simulated) or self._rises is None:
                return
            path = None if simulated else resolve_path(self.cfg, file)
            self._follower = Follower(self.device.leader if simulated else lambda: stackid.read_current(path))
            self._follower.resume(self._rises, f.part.rise > self._rises["rise"])
        f.look = self._follower.rise(True)

    def complete_all(self) -> None:
        """What has ended before, and was not completed by the program that has gone."""
        for f in list(self._ended.values()):
            self._complete(f)

    def _complete(self, f) -> None:
        if self._ended.pop(f.temporary, None) is None or f.writer is None:
            return
        again, folder = Insist(lambda text: None, lambda: True, give_up_s=self._last_s), f.writer.path.parent
        if (look := getattr(f, "look", None)) is not None:
            look.fell.set()
            look.done.wait(2 * Follower.READ_S + 1)
            f.number = look.number
        if f.missing:
            f.problems.append(f"{f.missing} samples were not saved")
        if f.number is None:
            f.problems.append(f"no stack ID: {look.why if look is not None and look.why else 'pyRIS had ended'}")
        else:
            name = f"{f.cfg['file_prefix']}{f.number}"
            if not f.writer.path.exists():  # it has its name already
                text = folder / f"{name}.ach"
                if not text.exists() or text.stat().st_size:
                    return  # nothing is missing
                f.base = name
            elif why := give_name(f.writer.path, name, f.raw, again, also_empty=True):
                f.problems.append(why)
            else:
                f.base = name
        f.problems.append(WITHOUT)
        more = {}
        if self.lights is not None:
            from ..photometry.tracefile import write_traces
            try:
                more = write_traces(folder / f.base, f)
            except Exception as error:
                f.problems.append(f"it is saved, but could not be worked on: {error}")
        try:
            again(partial(lvdfile.write_ach, folder / f"{f.base}.ach", {**f.cfg, "channels": f.channels}, f.rate, f.number, socket.gethostname().lower(),
                          {**lvdfile.about(f, f.writer.samples, f.temporary), **more}))
        except OSError as error:
            f.problems.append(f"the .ach file could not be written: {error}")
        from ..journal import note_after
        note_after([f"{f.base}: recorded on after the end of the program, {f.writer.samples / f.rate:.1f} s: {'; '.join(f.problems)}"])


# ---------------------------------------------------------------------- the process
def run(cfg: dict, pipe, head, bell, lights=None, hosted: bool = False, seen=lambda core: None) -> None:
    """The commands: (number, name of a method of Core, arguments); 0: nobody waits for the answer. seen(core): for a core in a thread of the same program."""
    out: queue.SimpleQueue = queue.SimpleQueue()

    def send():  # the window may be slow to fetch the messages
        while (message := out.get()) is not None:
            try:
                pipe.send(message)
            except (OSError, ValueError):
                return
    sender = threading.Thread(target=send, name="tell", daemon=True)
    sender.start()
    core, over = Core(cfg, lambda *message: out.put(message), head, bell, lights, hosted), threading.Event()
    seen(core)
    in_thread = threading.current_thread() is not threading.main_thread()
    alone = None if in_thread else Alone("Auxiliary recorder" if lights is None else "Photometry", light=lights is not None, shows=not hosted)

    def alive():
        if (at := core._read_at) is None or time.monotonic() - at < HANGS_S:
            core.tell("alive")
    tell_alive(alive, over)
    looked, cut_off = 0.0, None
    try:
        while True:
            now = time.monotonic()
            if now - looked > LIGHTS_EVERY_S:
                looked = now
                core.look_at_lights()
            if alone is not None and alone.look():
                if not core.alone:
                    core.goes_alone()
                    core.complete_all()
                if not core.records or alone.stop_asked:
                    return
                alone.goes_on()
                time.sleep(0.1)
                continue
            if cut_off is not None:  # the pipe is broken: the program has gone, which is seen in a moment
                if alone is None or now - cut_off > 5:
                    return
                time.sleep(0.05)
                continue
            try:
                if not pipe.poll(LIGHTS_EVERY_S):
                    continue
                number, name, args = pipe.recv()
            except (EOFError, OSError):
                cut_off = now
                continue
            if name == "finish":
                return
            try:
                value, error = getattr(core, name)(*args), None
            except Exception as problem:
                value, error = None, (isinstance(problem, ValueError), str(problem) or type(problem).__name__)
            if number:
                out.put(("done", number, value, error))
    finally:
        try:
            core.close()
        except Exception as error:
            core._log(f"Closing the board: {error}", "ERROR")
        over.set()
        if core.alone:
            core.complete_all()
        out.put(None)
        sender.join(timeout=5)
        pipe.close()
        if alone is not None:
            alone.end()


def process(cfg: dict, pipe, head, bell, with_lights: bool, hosted: bool) -> None:
    from ..workers import _high_priority
    _high_priority()  # raw data
    sys.setswitchinterval(SWITCH_S)
    lights = None
    if with_lights:
        from ..photometry.lights import Lights
        lights = Lights(cfg)
    run(cfg, pipe, head, bell, lights, hosted)
