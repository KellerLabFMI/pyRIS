"""What is behind the page Quests: the questions and answers of the shared folder, and the process that makes new questions.

The page asks and is answered at once; everything that touches a disk, a server or a network runs in a thread (`_work`) or in a process of its own
(making.py). While `rests()` is true, because this computer records or a loop with the animal is closed, none of it runs: the thread waits, the
process is ended, not only held, so that its memory is free, too. A second thread does that (`_guard`), because the first one may just then wait for a
server that does not answer. Answers that were given before are kept until then and saved afterwards. Behind another page (`pause`) nothing is looked up
or made either, but answers are saved. No answer is lost if the shared folder cannot be used: it is tried again, and what is left when the program closes
waits on this computer (`sources.KEPT`).
"""

from __future__ import annotations

import multiprocessing as mp
import queue
import random
import shutil
import threading
import time
from collections import Counter
from dataclasses import replace
from pathlib import Path

from .. import helpers
from ..config import REPO_ROOT
from . import files, making, networks, own, own_making, sources, turns
from .files import NOT_ASKED, YES, Entry, Question

START = REPO_ROOT / "quests"  # the first images, which come with pyRIS
ROUND = 20  # images
READY = 3  # so many are read ahead
FEW = 2 * ROUND  # with fewer that nobody has answered, new ones are made
FEW_LONG = 6  # the same for longer pieces of dendrites, which are large files
LOOK_S = 60.0  # until the shared folder is looked through again
AGAIN_S = 15.0  # if it does not answer
OFTEN, CHECK = 5, 0.1  # a body part that so many images of a setup did not show is not asked about there, except in this share of the images
AT_ONCE = 200  # answers that are read for that between two other things
LOOKS_S = 0.05  # while new questions are made: until it is looked again whether another pyRIS has begun to record. One in this program says so itself
RESTS = "This computer records: Quests waits until it has ended."


class Desk:
    def __init__(self, folder=None, start=START, rests=helpers.recording, say=lambda text, level="INFO": None, networks_here=None, kept=None):
        """folder: that all setups share. rests: this computer has something more important to do. say(text, level): into the log. networks_here, kept: other
        folders of this computer for the copies of the networks, and for answers that cannot be saved."""
        dummy = False
        if folder is None:
            folder, dummy = sources.shared_folder()
        self.folder, self.dummy = folder, dummy
        self.start_folder, self.rests, self.say, self.networks_here = Path(start), rests, say, Path(networks_here or networks.COPIES)
        self.kept = Path(kept or sources.KEPT)
        self.scales: dict | None = None  # settings with the sizes of a pixel that were entered or found, for files that do not say it (zlayout.um_for)
        self.shelf = own.Shelf(folder, rests)  # quests of the lab itself
        self.quest: own.Quest | None = None  # the one that is open, if it is one of them
        self.game, self.me, self.own_folder = "spines", "", ""
        self.long = False  # spines: longer pieces of dendrites are wanted, for the headset
        self.error = ""
        self.missing = ""  # why there are no images to make questions of, in words
        self._away = ""  # why the shared folder cannot be used, as it was found the last time
        self._told = ""  # what the log says about it
        self._shown = False  # somebody looks at the page
        self.resting = False
        self.entries: dict[tuple, Entry] = {}  # of the game that is open
        self.network: tuple | None = None  # (file, about) of this game
        self.training = ""  # when the next network comes, in words
        self._parts: dict[tuple, list[int]] = {}  # {(setup, body part): [images in which it was asked about, in which it was seen]}
        self._counted: set = set()  # answers that are in there
        self.made = 0  # questions, since the page is open
        self.making = ""  # what the process does, in words
        self._no_more: set = set()  # recordings that gave no new question
        self._warned: set = set()  # what was said about files and code that cannot be used
        self._listed: tuple = (None, 0.0, [])  # (game and own folder, when, recordings)
        self._tasks: queue.Queue = queue.Queue()
        self._ready: list[tuple[int, Question]] = []  # (number of the choice of a game, question)
        self._taken: set = set()  # (setup, question) that this person has got or answered since the start
        self._wants = 0
        self._unsaved = 0
        self._waiting: list[tuple] = []  # (question, answer) that the thread has taken, but not saved yet
        self._lock = threading.Lock()
        self._over = False
        self._thread: threading.Thread | None = None
        self._process = self._news = None
        self._made_for: tuple = ()  # (game, own folder, longer ones) for which it was started
        self._begins = threading.Event()  # set if a recording in this program may have begun
        self._stopped = False  # the process was ended because of a recording
        self._scratch: list[str] = []  # folders of these processes; the last one may be in use
        self._looked = 0.0
        self.looked = False  # the folder was looked through at least once for this game

    # ------------------------------------------------------------------ the page asks; nothing here waits
    def use(self, game: str, me: str, own_folder: str = "", long: bool = False) -> None:
        """Which game, who plays, and the folder with the recordings that are wanted (empty: those of all setups). long: spines, longer pieces of dendrites."""
        me, self._shown, quest = files.person_name(me), True, self.shelf.quests.get(game)
        if (game, me, own_folder, long, quest) == (self.game, self.me, self.own_folder, self.long, self.quest) and self._thread is not None:
            self._wake()
            return
        with self._lock:
            self.game, self.me, self.own_folder, self.long, self.quest, self.missing = game, me, own_folder, long, quest, ""
            self._wants += 1
            self._ready.clear()
            self._taken.clear()
            self.entries, self.network, self.training, self.error, self.looked = {}, None, "", "", False
        self._looked = 0.0
        self._start()

    def pause(self) -> None:
        """Nobody looks at the page any more: until use(), only what was answered is still saved."""
        self._shown = False
        self._wake()

    def _start(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._work, name="quests", daemon=True)
            self._thread.start()
            helpers.no_longer(self._wake)
            helpers.when_one_begins(self._wake)
        self._wake()

    def _wake(self) -> None:
        self._begins.set()
        self._tasks.put(None)

    def next(self) -> Question | None:
        """An image that is read already. None: not yet; ask again."""
        with self._lock:
            q = self._ready.pop(0)[1] if self._ready else None
        self._tasks.put(None)
        return q

    def holds(self, q: Question) -> None:
        """It is still answered, although use() was called for something else."""
        with self._lock:
            self._taken.add((q.setup, q.name))

    def leave(self, q: Question) -> None:
        """It was not answered, and may come again."""
        with self._lock:
            self._taken.discard((q.setup, q.name))

    def give(self, q: Question, answer: files.Answer) -> None:
        key = q.setup, q.name
        with self._lock:
            self._unsaved += 1
            if key in self.entries and q.game == self.game:
                e = self.entries[key]
                self.entries[key] = e._replace(by=e.by | {files.person_name(answer.by)})
        self._tasks.put((q, answer))

    def needless(self, q: Question) -> tuple:
        """Body parts that the camera of this setup never shows."""
        if q.like != "pose" or random.random() < CHECK:
            return ()
        out = tuple(p for p in q.parts if (n := self._parts.get((q.setup, p))) and n[0] >= OFTEN and not n[1])
        return out if len(out) < len(q.parts) else ()

    @property
    def unsaved(self) -> int:
        return self._unsaved

    def proposed_by(self) -> str:
        if self.quest and "propose" in self.quest.does:
            return "Proposals by the code of this quest"
        network = self.network
        if network:
            return f"Proposals by the network of {network[1].get('at') or 'the lab'}"
        if own := networks.at_hand(self.networks_here, self.game):
            return f"Proposals by the network {own.stem} on this computer"
        return "Proposals by the networks that come with pyRIS" if networks.WITH_PYRIS.get(self.game) else "No network yet: nothing is proposed"

    def shares(self) -> dict:
        with self._lock:
            return turns.shares(self.entries.values())

    def people(self) -> Counter:
        with self._lock:
            return turns.by_person(self.entries.values())

    def open_for_me(self) -> int:
        with self._lock:
            return sum(self.me not in e.by for e in self.entries.values())

    def state(self) -> tuple[str, str]:
        """(status kind, words) for the page."""
        if self.resting:
            return "idle", RESTS
        if self.error:
            return "error", self.error
        if self.making:
            return "busy", self.making
        if not self.looked:
            return "busy", "Looking for images"
        n = self.open_for_me()
        if not n and self.missing:
            return "warning", self.missing
        return "ok", f"{n} image{'s are' if n != 1 else ' is'} waiting for you"

    def close(self) -> None:
        """At the end of the program: what was answered is saved first."""
        helpers.no_longer(self._wake)
        self._over = True
        self._tasks.put(None)
        if self._thread is not None:
            self._thread.join(timeout=5)
        self._end_making()  # the thread did it, if it does not wait for a server
        if self._unsaved:
            self._keep()

    def _keep(self) -> None:
        """The shared folder cannot be used now: what was answered waits on this computer until the page is used again."""
        self._take()
        n = len(self._waiting)
        try:
            for q, answer in tuple(self._waiting):
                files.write_answer(self.kept, q, answer)
            self.say(f"Quests: the shared folder cannot be used. Answers that wait on this computer until the page is open again: {n}", "WARN")
        except OSError as error:
            self.say(f"Quests: {n} answers are lost. Neither the shared folder nor this computer could save them: {error}", "ERROR")

    # ------------------------------------------------------------------ the thread
    def _take(self, wait_s: float = 0.0) -> None:
        """What was answered, out of the queue. It waits so long for the first entry, which may be a mere call to look again (None)."""
        try:
            while True:
                if (task := self._tasks.get(timeout=wait_s)) is not None:
                    self._waiting.append(task)
                wait_s = 0.0
        except queue.Empty:
            pass

    def _work(self) -> None:
        waiting = self._waiting
        while True:
            self._take(LOOKS_S if self._process else 1.0 if self._shown or waiting else LOOK_S)
            if self.rests() and not self._over:
                self.resting = True
                self._end_making()
                time.sleep(0.05)
                continue
            self.resting = False
            if self._over or not self._shown:
                self._end_making()
            self._tidy()
            try:
                while waiting:
                    if self.folder is None:
                        raise OSError("no folder for the answers is entered (quest_folder in rigs/lab.yaml)")
                    files.write_answer(self.folder, *waiting[0])
                    waiting.pop(0)
                    with self._lock:
                        self._unsaved -= 1
                if self._over:
                    return
                if not self._shown:
                    continue
                self._look()
                if self.folder is not None and not self._away and files.hand_in(self.kept, self.folder, self.rests):
                    self._looked = 0.0
                    self._look()
                self._read_ahead()
                self._make()
                self.error = self._away
            except InterruptedError:  # a recording has begun
                pass
            except (OSError, ValueError) as error:
                if self._over:
                    return
                self.error, self._looked = self._cannot(error), time.monotonic() - LOOK_S + AGAIN_S
                time.sleep(0.5)

    def _cannot(self, error) -> str:
        words = f"The folder for Quests cannot be used: {error}"
        if words != self._told:
            self.say(words, "WARN")
        self._told = words
        return words

    def _look(self) -> None:
        if self._looked and time.monotonic() - self._looked < LOOK_S:
            return
        number, game, long = self._wants, self.game, self.long
        entries, network, training, away = files.look(self.start_folder, game), None, "", ""
        if self.folder is not None:
            try:
                self.folder.mkdir(parents=True, exist_ok=True)  # nobody may have used it yet. If its server is away, this says so
                entries.update(files.look(self.folder, game))
                network = networks.fetch(self.folder, game, self.networks_here, self.rests)
                training = networks.in_words(networks.state(self.folder, game), sum(bool(e.by) for e in entries.values()), networks.enough(self.folder))
            except InterruptedError:
                raise
            except OSError as error:  # the first images can still be answered
                away = self._cannot(error)
        if files.like(game) == "pose":
            self._count_parts(entries.values())
        if game == "spines":
            entries = {k: e for k, e in entries.items() if e.long == long}
        if self.own_folder:
            wanted = {files.name_for(s.base, 0).rpartition("__")[0] for s in self._recordings()}
            entries = {k: e for k, e in entries.items() if e.recording in wanted}
        with self._lock:
            if number == self._wants:
                for key in self._taken & entries.keys():  # answered, but perhaps not seen in the folder yet
                    if key in self.entries:
                        entries[key] = entries[key]._replace(by=entries[key].by | self.entries[key].by)
                self.entries, self.network, self.training, self.looked = entries, network, training, True
                self._looked = time.monotonic() - (LOOK_S - AGAIN_S if away else 0)
                self._away = away
                if not away:
                    self._told = ""

    def _count_parts(self, entries) -> None:
        new = [(e, who) for e in entries for who in e.by if (e.setup, e.name, who) not in self._counted]
        for e, who in new[:AT_ONCE]:
            self._counted.add((e.setup, e.name, who))
            try:
                a = files.read_answer(e.answer_of(who))
            except (OSError, ValueError):
                continue
            for part, said in zip(a.parts, a.said.tolist()):
                if said != NOT_ASKED:
                    n = self._parts.setdefault((e.setup, part), [0, 0])
                    n[0] += 1
                    n[1] += said == YES

    def _read_ahead(self) -> None:
        while len(self._ready) < READY and not self.rests():
            with self._lock:
                number, before = self._wants, sum(self.me in e.by for e in self.entries.values())
                chosen = turns.choose(self.entries.values(), self.me, 1, before + len(self._ready), self._taken)
            if not chosen:
                return
            e = chosen[0]
            try:
                q = files.read(e.file)
                q.setup = e.setup
                q.look_from_the_side()  # here, so that the page does not wait for it
            except (OSError, ValueError) as error:
                self.say(str(error), "WARN")
                q = None
            with self._lock:
                if number != self._wants:
                    return
                self._taken.add((e.setup, e.name))
                if q is not None:
                    self._ready.append((number, q))

    # ------------------------------------------------------------------ new questions, in a process
    def _recordings(self) -> list[sources.Source]:
        """Of which images can be made. Looked up once a minute at most: that may take a while."""
        what = self.game, self.own_folder, self.quest
        if self._listed[0] != what or time.monotonic() - self._listed[1] > LOOK_S:
            if self.quest is not None:
                found = self._of_quest(replace(self.quest, images=self.own_folder) if self.own_folder else self.quest)
            elif self.game not in files.GAMES:  # its quest.yaml is not there any more, or cannot be used: what was made can still be answered
                found = []
            else:
                found = sources.in_folder(self.own_folder, self.game, self.rests) if self.own_folder else sources.shared(self.folder, self.game, self.rests)
            self._listed = what, time.monotonic(), found
        return self._listed[2]

    def _of_quest(self, quest) -> list[sources.Source]:
        self.missing = ""
        try:
            found = own_making.of_quest(self.folder, quest, self.rests)
        except FileNotFoundError as error:
            self.missing = str(error)
            return []
        if not found:
            self.missing = f"No images were found: {quest.images}"
        return found

    def _make(self) -> None:
        what = self.game, self.own_folder, self.long, self.quest
        if self._process is not None and self._made_for != what:  # somebody waits for those of another game now
            self._end_making()
        if self._process is not None:
            self._hear()
            return
        if self.folder is None or self._away or not self.looked:
            return
        with self._lock:
            unanswered = sum(not e.by for e in self.entries.values())
            count = Counter((e.setup, e.recording) for e in self.entries.values())
        if unanswered >= (FEW_LONG if self.long else FEW):
            return
        if what[3] is not None and not own.is_allowed(what[3]):  # exactly the one that would run
            self.missing = "No new images: the code of this quest was not allowed on this computer"
            return
        of_setup = Counter()
        for (setup, _), n in count.items():
            of_setup[setup] += n
        found = [s for s in self._recordings() if (s, *what[2:]) not in self._no_more]
        if not found or self.rests():  # to look them up may have taken long
            return
        s = min(reversed(found), key=lambda s: (count[s.setup, files.recording_of(files.name_for(s.base, 0))], of_setup[s.setup]))
        proposing = networks.with_those_of_pyris(self.network[0] if self.network else networks.at_hand(self.networks_here, self.game), self.game)
        context = mp.get_context("spawn")
        self._news = context.Queue()
        self._source = s
        self._scratch.append(helpers.scratch("quests"))
        process = context.Process(target=making.run, args=(s, str(self.folder), proposing, self._news, self._scratch[-1], self.scales, self.long, what[3]),
                                  name="new questions", daemon=True)
        self._stopped = False
        process.start()
        self._process, self._made_for = process, what
        threading.Thread(target=self._guard, args=(process,), name="quests give way", daemon=True).start()
        self.making = f"Making questions from {s.base}"

    def _guard(self, process) -> None:
        """Ends it when a recording begins, whatever the other thread waits for."""
        while process.is_alive():
            if self.rests():
                self._stopped = True
                process.kill()
                return
            self._begins.wait(LOOKS_S)
            self._begins.clear()

    def _hear(self) -> None:
        gone = not self._process.is_alive()  # asked first: then nothing more can come
        while True:
            try:
                kind, what = self._news.get(timeout=0.2) if gone else self._news.get_nowait()
            except queue.Empty:
                break
            if kind == "made":
                self.made += 1
                self._looked = 0.0
            elif kind == "step":
                self.making = f"{what} ({self._source.base})"
            elif kind == "warn":
                if what not in self._warned:  # once, not with each round of images
                    self._warned.add(what)
                    self.say(f"{self._source.base}: {what}", "WARN")
            else:  # done | failed
                if kind == "failed" or not what:
                    self._no_more.add((self._source, *self._made_for[2:]))
                if kind == "failed":
                    self.say(f"No questions from {self._source.base}: {what}", "WARN")
                self._end_making()
                return
        if gone and self._stopped:  # by a recording that is over already: it is made again
            self._end_making()
        elif gone:
            self._no_more.add((self._source, *self._made_for[2:]))
            self.say(f"No questions from {self._source.base}: the calculation ended unexpectedly", "WARN")
            self._end_making()

    def _end_making(self) -> None:
        process, self._process, self.making = self._process, None, ""
        if process is not None:
            process.kill()  # what it has written is whole
            process.join(timeout=2)
            self._news.close()

    def _tidy(self) -> None:
        """What such a process has left behind. Later, if something is recorded now."""
        while len(self._scratch) > (self._process is not None):
            shutil.rmtree(self._scratch.pop(0), ignore_errors=True)
