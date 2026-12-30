"""Stack IDs: one small file per number in a folder that all setups share (on the NAS).

  <folder>/350/350000.json ... 350999.json
  <folder>/351/351000.json ...

Taking a number is creating its file with "create it, but fail if it exists". The file server does this in one step, so
only one program can get a number, whatever the others do at that moment; there is no lock that could stay behind. The
highest number in the folder is only the first guess. If it was out of date, creating fails and the next one is tried.

  - Never delete these files: their numbers could be given out again.
  - All setups use the same folder, not copies of it that are synchronised.
  - A number that was taken and not used stays unused.
"""

from __future__ import annotations

import datetime
import getpass
import json
import os
import socket
import threading
import time
from pathlib import Path

from .config import resolve_path
from .savefile import write_text

PER_FOLDER = 1000
ANSWER_S = 15  # a file server that is gone can otherwise hold a program for minutes


def _highest(folder: Path, suffix: str = "") -> int | None:
    names = [e.name for e in os.scandir(folder)]
    numbers = [int(n.removesuffix(suffix)) for n in names if n.endswith(suffix) and n.removesuffix(suffix).isdecimal()]
    return max(numbers, default=None)


def take(folder, first: int, info: dict | None = None) -> int:
    """The next free number, from now on taken. first: where an empty folder starts."""
    folder = Path(folder)
    if not folder.is_dir():  # never made here: it would start again at the first number
        raise RuntimeError(f"The folder with the stack IDs cannot be reached: {folder}")
    number, block = int(first), _highest(folder)
    if block is not None:
        last = _highest(folder / str(block), ".json")
        number = max(number, block * PER_FOLDER if last is None else last + 1)
    note = json.dumps({**(info or {}), "computer": socket.gethostname(), "user": getpass.getuser(),
                       "taken": datetime.datetime.now().astimezone().isoformat(timespec="seconds")}, indent=1)
    while True:
        file = folder / str(number // PER_FOLDER) / f"{number}.json"
        file.parent.mkdir(exist_ok=True)
        try:
            f = open(file, "x", encoding="utf-8")
        except FileExistsError:  # another program was faster
            number += 1
            continue
        try:
            with f:
                f.write(note)
        except OSError:
            pass  # the number is ours all the same; only the note about it is missing
        return number


def take_next(cfg: dict, test: bool, info: dict | None = None) -> int:
    """The next number for a program with these settings. test: not one of the lab's, for simulated devices."""
    if test:
        folder = resolve_path(cfg, cfg["test_stack_id_folder"])
        folder.mkdir(parents=True, exist_ok=True)
        return take(folder, 1, info)
    if not str(cfg["stack_id_folder"]).strip():
        raise RuntimeError("The folder with the stack IDs is not set.")
    return take(resolve_path(cfg, cfg["stack_id_folder"]), int(cfg["stack_id_first"]), info)


def in_time(do, seconds: float = ANSWER_S, what: str = "The folder with the stack IDs",
            meanwhile=None):
    """do() in a thread, so that a file server that does not answer cannot stop the program.
    meanwhile: called again and again until then, for recordings that run in the same program."""
    out = {}

    def run():
        try:
            out["value"] = do()
        except Exception as error:
            out["error"] = error
    t = threading.Thread(target=run, name="file server", daemon=True)
    t.start()
    end = time.monotonic() + seconds
    while meanwhile is not None and t.is_alive() and time.monotonic() < end:
        t.join(0.02)
        meanwhile()
    t.join(max(0.0, end - time.monotonic()))
    if "error" in out:
        raise out["error"]
    if "value" not in out:
        raise RuntimeError(f"{what} did not answer within {seconds:g} s.")
    return out["value"]


def write_current(file, recording: str, setup: str, stack_ids: list[int], file_min: float | None = None,
                  movements: list[int] | None = None) -> None:
    """For an auxiliary program that records along: the stack IDs of the running recording, one for each of its files so
    far. The first is there before the recording trigger rises for the first time, each next one before it rises again,
    so the n-th rise belongs to the n-th number. The file is always complete: it is replaced as a whole.
    file_min: the recording goes on in another file after so many minutes, 0: never; then the number of the next one is written a minute before it is
    needed, or half a file. None: this program does it in another way.
    movements: two-photon that goes on scanning between its files: how many movements of the frame galvo there are before each planned file (auxrec/movements.py)."""
    file = Path(file)
    file.parent.mkdir(parents=True, exist_ok=True)
    write_text(file, json.dumps({"stack_ids": stack_ids, "recording": recording, "setup": setup, **({} if file_min is None else {"file_min": file_min}),
                                 **({"movements": movements} if movements else {}),
                                 "written": datetime.datetime.now().astimezone().isoformat(timespec="milliseconds")},
                                indent=1), safe=False)


class Led:
    """A recording that another program has started, for a listener: the ephys on the other computer is main, and the imaging records along. If the main
    program divides its recording, the files of both are equally long and have the same stack IDs."""

    def __init__(self, read, first: int):
        """read: as read_current, for the file of the main program. first: the stack ID with which the recording began. Raises if that file cannot be read."""
        self._read, self.first = read, first
        self.minutes = float((self._told() or {}).get("file_min") or 0)  # length of its files. 0: it does not divide its recording
        self._left_out = 0  # numbers of files of the main program during which this program stayed in its own file
        self.shares = True  # the files here are as long as its files, so they have the same stack IDs

    @classmethod
    def of(cls, stack: int | None, read, say, meanwhile=None) -> "Led | None":
        """None: nobody else has started this recording (stack is None), or its main program does not divide it. Then this program does as it is set here."""
        if stack is None:
            return None
        try:
            led = in_time(lambda: cls(read, stack), meanwhile=meanwhile)
        except (OSError, RuntimeError) as error:
            say(f"The length of the files of the main program is not known, so it is the one of the settings here: {error}", "WARN")
            return None
        return led if led.minutes else None

    def _told(self) -> dict | None:
        """What its file says now, if that is still about this recording."""
        told = self._read()
        return told if told and told["stack_ids"][:1] == [self.first] else None

    def number(self, index: int, within: float, over=lambda: False) -> int | None:
        """The stack ID of its file with this index, from 0. The main program writes it a minute before that file begins, or half a file. None: it has not come
        in time, or the recording there has ended."""
        end = time.monotonic() + within
        while not over():
            try:
                told = self._told()
                if told is None:
                    return None
                if len(told["stack_ids"]) > index + self._left_out:
                    return told["stack_ids"][index + self._left_out]
            except (OSError, RuntimeError):  # the file server may come back
                pass
            if time.monotonic() > end:
                return None
            time.sleep(0.2)
        return None

    def stayed(self, files: int) -> None:
        """This program had no number for its next file and goes on in its file number `files`. If the main program has changed its file, the numbers that are
        there now belong to files that have begun, so they are left out here. If the main program stays in its file too, nothing is left out."""
        try:
            told = self._told()
        except (OSError, RuntimeError):
            return
        if told:
            self._left_out = max(self._left_out, len(told["stack_ids"]) - files)

    def may_tell(self) -> bool:
        """The numbers of this program may go into the file of the main program: it writes none any more, and its next recording is not there yet."""
        return self._told() is not None


def read_current(file) -> dict | None:
    """What write_current wrote, for a listener: {"stack_ids", "recording", ...}. None: the main program has not written it yet.
    A file with only a number in it, as the LabVIEW programs write it, is understood too."""
    file = Path(file)
    try:
        text = file.read_text(encoding="utf-8-sig").strip()
    except FileNotFoundError:
        if not file.parent.is_dir():
            raise RuntimeError(f"The folder {file.parent} cannot be reached") from None
        return None
    if text.isdecimal():
        return {"stack_ids": [int(text)], "recording": text}
    try:
        data = json.loads(text)
        return {**data, "stack_ids": [int(n) for n in data["stack_ids"]], "recording": str(data["recording"])}
    except (ValueError, KeyError, TypeError):
        raise RuntimeError(f"{file.name} cannot be understood") from None
