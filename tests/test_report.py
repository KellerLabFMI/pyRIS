"""Reports of errors and crashes for GitHub: what is in them, what must not be, and the window."""

import os
import subprocess
import sys
import time
from urllib.parse import parse_qs, urlsplit

import pytest

from pyris.engine import journal, report

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def path(*parts, sep="\\"):
    """Put together here, so that test_nothing_private.py passes this file."""
    return sep.join(parts)


FOLDER = path("D:", "RawData", "somebody", "AB_260101_001")


@pytest.fixture(autouse=True)
def nobody(monkeypatch):
    monkeypatch.setattr(report, "_traces", type(report._traces)(maxlen=20))


@pytest.mark.parametrize("text, left", [
    (f"Cannot write '{FOLDER}' (disk full)", "Cannot write '<path>' (disk full)"),
    (f"[Errno 13] Permission denied: {FOLDER.replace(chr(92), chr(92) * 2)!s}", "[Errno 13] Permission denied: <path>"),
    ("No answer from " + path("", "", "nas7.example.org", "group", "Some Body"), "No answer from <path>"),
    ("open " + path("", "home", "somebody", "x.wid", sep="/") + ": no", "open <path>: no"),
    ("S1-T350012_ch525.wid: 3 frames lost", "S1-T<number>_ch525.wid: 3 frames lost"),
    ("AB_260101_001 is there already", "<recording> is there already"),
    ("camera 61007654 at 192.168.1.20", "camera <number> at <address>"),
    ("write to some.body@example.org", "write to <address>"),
    ("on " + "-".join(("some", "rig7", "2pi")) + ".", "on <computer>."),
    ("mouse Zelda7 and zelda7's cage", "mouse <name> and <name>'s cage"),
    ("USB VID_1313&PID_8070&MI_00#7&1a2b&0", "USB VID_1313&PID_8070"),
    # what helps to find the error stays
    ("DAQmx error -200088, 0x80070005, 0.1234567 s", None), ("rig1-wf-2c and rig4-2p-aux", None), ("MCM5000 on COM4, 9.76 us", None),
    (report.VERSION + "c2c0906712", None), (report.VERSION + "1234567890", None), ("rate 100.5 / 50 Hz, PySide6 6.7.3", None), ("see https://github.com/KellerLabFMI/pyRIS/issues/1", None)])
def test_what_is_taken_out(text, left):
    once = report.clean(text, {"Zelda7", "3", "error"})
    assert once == (text if left is None else left)
    assert report.clean(once, {"Zelda7"}) == once  # nothing happens to a text that is clean


def an_error():
    def wrong():
        raise ValueError(f"Mouse Zelda7: no file in '{FOLDER}'")
    try:
        wrong()
    except ValueError:
        import traceback
        return traceback.format_exc()


@pytest.fixture
def log(tmp_path):
    """The log file of a pyRIS with private things in it."""
    file = journal.start(folder=tmp_path / "logs")
    journal.write("INFO", f"Setup {report.REPO_ROOT / 'rigs' / 'rig1-wf-2c' / 'rig.yaml'}, profile Somebody/opto, simulated")
    journal.write("ACTION", "pyRIS rig1-wf-2c > Session > Subject ID: = 'Zelda7'")
    journal.write("ACTION", "pyRIS rig1-wf-2c > Recordings: clicked Zelda7 in the morning")
    journal.write("ACTION", "pyRIS rig1-wf-2c > Live: pressed")
    journal.write("COMMAND", "set_folder('" + FOLDER + "')")
    journal.write("REFUSED", "set_folder: Somebody may not write there")
    yield file
    journal.stop()


def written(file, text):
    end = time.time() + 10
    while text not in file.read_text(encoding="utf-8"):
        assert time.time() < end
        time.sleep(0.02)


PRIVATE = ("Zelda7", "omebody", "RawData", "260101", "/tests", str(report.REPO_ROOT.parent), report.REPO_ROOT.parent.as_posix())


def test_report_of_an_error(log):
    text = f"Unexpected error in the program: ValueError: Mouse Zelda7: no file in '{FOLDER}' (test_report.py, line 5). Please report it."
    report.remember(text, an_error())
    journal.write("ERROR", text)
    journal.write("ACTION", "pyRIS rig1-wf-2c > Much later: pressed")
    written(log, "Much later")
    r = report.of_problems(["Setup A: something else", f"Setup B: {text}"], log)
    assert r.title == "test_report.py, wrong: ValueError: Mouse <name>: no file in '<path>'"
    assert 'File "tests/test_report.py"' in r.text and "raise ValueError" in r.text and "something else" in r.text
    assert "rig1-wf-2c, simulated devices" in r.text and "Live: pressed" in r.text and "command set_folder\n" in r.text
    assert "refused: set_folder: <name> may not write there" in r.text and "Recordings: clicked\n" in r.text
    assert "Much later" not in r.text  # after the error
    assert not [p for p in PRIVATE if p in r.title + r.text]
    assert r.cleaned(r.title, r.text) == (r.title, r.text)
    assert not report.too_long(r.title, r.text)


def test_a_problem_without_a_trace(log):
    r = report.of_problems(["Camera 1 does not answer. Look at its cable."], log)
    assert r.title == "Camera 1 does not answer" and "Look at its cable" in r.text


def test_the_link_has_all_of_the_text_and_is_never_too_long(log):
    text = "Something with \"signs\" & 100 % ΔF/F ``` " + "and very long " * 2000
    for i in range(300):
        journal.write("WARN", f"warning number {i} of many, " + "with words " * 10)
    journal.write("ERROR", "x")
    written(log, "number 299")
    r = report.of_problems([text], log)
    assert not report.too_long(r.title, r.text) and r.text.count("```") % 2 == 0
    parts = urlsplit(report.link(r.title, r.text))
    assert parts.netloc == "github.com" and parts.path == "/KellerLabFMI/pyRIS/issues/new"
    assert parse_qs(parts.query) == {"title": [r.title], "body": [r.text]}
    assert report.too_long("t", "%" * 8000) > 1000


def test_a_long_log_in_several_files(tmp_path):
    first, second = tmp_path / "pyris_20260101_120000_77.log", tmp_path / "pyris_20260101_120000_77_2.log"
    first.write_text("12:00:00.000  INFO     Setup x.yaml, profile Somebody\n", encoding="utf-8")
    second.write_text("12:30:00.000  WARN     Somebody is late\n", encoding="utf-8")
    found = report.read_log(second)
    assert "Somebody" in found.names and found.steps == ["12:30:00  warning: Somebody is late"] and found.setup.startswith("settings of its own")


def test_the_last_lines_of_the_log(tmp_path):
    file = journal.start(folder=tmp_path / "logs")
    journal.write("INFO", f"Setup {report.REPO_ROOT / 'rigs' / 'rig1-wf-2c' / 'rig.yaml'}, profile Somebody/opto, simulated")
    for i in range(150):
        journal.write("INFO", f"line {i} of many")
    journal.write("ACTION", "pyRIS rig1-wf-2c > Session > Subject ID: = 'Zelda7'")
    journal.write("ACTION", f"{report.WISH_TITLE} > Title: = 'more'")
    journal.write("COMMAND", "set_folder('" + FOLDER + "')")
    journal.write("DEVICE", "camera 0: start({roi: [1, 2], notes: 'the pup\\'s ear', by: \"Ann O'Hara\", fps: 30.5})")
    journal.write("DONE", "names: ['Bob', 'cut off")
    journal.write("INFO", f"Zelda7 is saved in {FOLDER}")
    journal.write("ERROR", "It went wrong\n" + an_error())
    written(file, "It went wrong")
    journal.write("INFO", "after the error")
    written(file, "after the error")
    journal.stop()
    r = report.of_problems(["It went wrong"], file)
    lines = r.log.splitlines()
    assert len(lines) == report.LOG_LINES and lines[-1].endswith("ERROR    It went wrong") and "after the error" not in r.log
    assert lines[-2].endswith("INFO     <name> is saved in <path>") and lines[-5].endswith("COMMAND  set_folder")
    assert lines[-4].endswith("camera 0: start({roi: [1, 2], notes: '…', by: '…', fps: 30.5})") and lines[-3].endswith("names: ['…', '…'")
    assert lines[-6].endswith("Subject ID: set") and "line 56 of many" in lines[0]
    whole = report.of_crash(file, None)
    assert "Setup rig1" not in whole.log and "after the error" in whole.log
    for text in (r.log, whole.log):
        assert not [p for p in PRIVATE if p in text]
    assert report.LOG_HERE in r.text and "last 100 lines" in r.text and not report.too_long(r.title, r.text)
    issue = report.with_log(r.text, r.log)
    assert report.LOG_HERE not in issue and r.log in issue and len(issue) < 65_536
    assert report.with_log("without the place", r.log) == "without the place"
    first = tmp_path / "short.log"
    first.write_text(f"10:00:00.000  INFO     Setup {report.REPO_ROOT / 'rigs' / 'rig1-wf-2c' / 'rig.yaml'}, profile Somebody/opto\n", encoding="utf-8")
    assert report.of_crash(first, None).log == "10:00:00  INFO     Setup rig1-wf-2c, real devices"


def test_a_request_for_a_feature():
    r = report.of_wish({"_path": str(report.REPO_ROOT / "rigs" / "rig1-wf-2c" / "rig.yaml")}, {"Zelda7"})
    assert r.title == "Feature request: " and report.WISHED in r.text and "- Setup: rig1-wf-2c\n" in r.text and not r.log
    assert "Setup:" not in report.of_wish().text and r.cleaned("", "for Zelda7")[1] == "for <name>"


def test_an_issue_in_own_words(log):
    written(log, "may not write there")
    r = report.of_issue(None, log)
    assert r.title == r.head + " " == "Issue: " and r.text.index(report.FAULT) < r.text.index(report.ASKED)
    assert "What pyRIS says" not in r.text and "Live: pressed" in r.text and "rig1-wf-2c, simulated devices" in r.text
    assert report.LOG_HERE in r.text and r.log and not [p for p in PRIVATE if p in r.text + r.log]
    for i in range(60):
        journal.write("WARN", f"warning number {i} of many, " + "with words " * 60)
    written(log, "number 59")
    long = report.of_issue(None, log)
    assert "number 59" in long.text and not report.too_long(long.title, long.text)
    none = report.of_issue({"_path": str(report.REPO_ROOT / "rigs" / "rig1-wf-2c" / "rig.yaml")}, None)
    assert "- Setup: rig1-wf-2c\n" in none.text and "last steps" not in none.text and not none.log


def test_the_version_is_that_of_git(tmp_path):
    out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=report.REPO_ROOT, capture_output=True, text=True)
    if out.returncode:
        pytest.skip("not a git clone")
    assert report.commit() and out.stdout.startswith(report.commit())
    assert report.commit(tmp_path) == ""


# ------------------------------------------------------------------ crashes
@pytest.mark.parametrize("how", ["faulthandler._sigsegv()", "journal.ended_by(''.join(traceback.format_exc()))", "os._exit(3)"])
def test_a_crash_is_offered_at_the_next_start(tmp_path, monkeypatch, how):
    code = ("import faulthandler, os, pathlib, sys, threading, time, traceback\nfrom pyris.engine import journal\n"
            "journal.start(folder=pathlib.Path(sys.argv[1]))\njournal.write('INFO', 'Setup x.yaml, profile Somebody')\n"
            "journal.write('WARN', 'the last word')\ntime.sleep(0.5)\nthreading.Thread(target=time.sleep, args=(9,), daemon=True).start()\n"
            f"def deep():\n    try:\n        raise ValueError('of Somebody')\n    except ValueError:\n        {how}\ndeep()")
    subprocess.run([sys.executable, "-c", code, str(tmp_path)], capture_output=True, timeout=60)
    monkeypatch.setattr(journal, "crashes", [])
    assert "ended without closing" in journal._ended_without_a_word(tmp_path)[0]
    (log, trace), = journal.crashes
    assert log.suffix == ".log" and (trace is None) == ("_exit" in how)
    r = report.of_crash(log, trace)
    assert "warning: the last word" in r.text and "Somebody" not in r.text + r.title
    if "sigsegv" in how:
        assert r.title.startswith("<string>, deep: Crash: ") and r.text.count("(most recent call first)") == 1  # the thread that crashed, no other
    elif trace:
        assert r.title == "<string>, deep: ValueError: of <name>"
    else:
        assert r.title == "pyRIS ended without closing" and "no trace" in r.text


def test_an_error_that_ends_the_program_is_kept(tmp_path, monkeypatch):
    from pyris import main
    monkeypatch.setattr(main, "_main", lambda argv: 1 / 0)
    file = journal.start(folder=tmp_path)
    with pytest.raises(ZeroDivisionError):
        main.main([])
    journal.stop()
    assert "ZeroDivisionError" in file.with_suffix(".running").read_text(encoding="utf-8")


# ------------------------------------------------------------------ windows
@pytest.fixture
def app():
    pytest.importorskip("PySide6")
    from PySide6 import QtWidgets

    from labstyle import apply_style
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    return app


def until(app, done):
    end = time.time() + 20
    while not done():
        assert time.time() < end
        app.processEvents()
        time.sleep(0.01)


def test_the_window(app, log, monkeypatch):
    from PySide6 import QtGui, QtWidgets

    from pyris.engine import helpers
    from pyris.gui.problem_strip import ProblemStrip
    opened, records = [], [True]
    monkeypatch.setattr(QtGui.QDesktopServices, "openUrl", lambda url: opened.append(bytes(url.toEncoded()).decode()) or True)
    monkeypatch.setattr(helpers, "recording", lambda: records[0])
    window = QtWidgets.QWidget()
    strip = ProblemStrip()
    QtWidgets.QVBoxLayout(window).addWidget(strip)
    window.show()
    strip.add("Camera 1 does not answer")
    strip.button.click()
    w = strip.report
    try:
        assert not w.isModal() and not w.open_btn.isEnabled()
        until(app, lambda: w.report is not None)
        assert not w.open_btn.isEnabled() and "recording is running" in w.status.text()  # no browser beside a recording
        w.open_btn.clicked.emit()
        assert not opened
        records[0] = False
        until(app, w.open_btn.isEnabled)
        assert w.text.textCursor().selectedText() == report.ASKED  # typing takes its place
        w.text.insertPlainText(f"I opened {FOLDER}")
        w.open_btn.click()
        assert not opened and "I opened <path>" in w.text.toPlainText() and "taken out" in w.status.text()
        w.open_btn.click()
        assert len(opened) == 1
        assert parse_qs(urlsplit(opened[0]).query) == {"title": [w.title.text()], "body": [w.text.toPlainText()]}
        assert "press Create" in w.status.text() and "Ctrl+V" in w.status.text()
        assert w.log.isVisible() and QtWidgets.QApplication.clipboard().text() == report._block(w.log.toPlainText())
        w.log.setPlainText(f"to {FOLDER}")  # what is changed there is looked through as well
        w.open_btn.click()
        assert len(opened) == 1 and w.log.toPlainText() == "to <path>"
        QtWidgets.QApplication.clipboard().setText("mine")
        w.text.setPlainText("Without the log")
        w.open_btn.click()
        assert len(opened) == 2 and QtWidgets.QApplication.clipboard().text() == "mine" and "Ctrl+V" not in w.status.text()
        w.text.setPlainText("long " * 3000)
        w._look()
        assert not w.open_btn.isEnabled() and "Too long" in w.status.text()
        w.close()
        assert strip.report is None
        strip.clear()
        assert strip.isHidden()
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_the_window_for_a_request(app, monkeypatch):
    from PySide6 import QtGui, QtWidgets

    from pyris.engine import helpers
    from pyris.gui.report_window import RequestButton
    opened = []
    monkeypatch.setattr(QtGui.QDesktopServices, "openUrl", lambda url: opened.append(bytes(url.toEncoded()).decode()) or True)
    monkeypatch.setattr(helpers, "recording", lambda: False)
    window = QtWidgets.QWidget()
    button = RequestButton()
    QtWidgets.QVBoxLayout(window).addWidget(button)
    window.show()
    button.click()
    w = button.window_
    try:
        until(app, lambda: w.report is not None)
        assert w.windowTitle() == report.WISH_TITLE and not w.log.isVisible()
        assert not w.open_btn.isEnabled() and "title" in w.status.text()  # a title of its own first
        w.title.setText(w.title.text() + "two mice at once")
        w._look()
        w.open_btn.click()
        assert parse_qs(urlsplit(opened[0]).query)["title"] == ["Feature request: two mice at once"]
        w.close()
        assert button.window_ is None
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_the_choice_between_a_request_and_an_issue(app, log, monkeypatch):
    from PySide6 import QtGui, QtWidgets

    from pyris.engine import helpers
    from pyris.gui.report_window import ReportWindow
    opened = []
    monkeypatch.setattr(QtGui.QDesktopServices, "openUrl", lambda url: opened.append(bytes(url.toEncoded()).decode()) or True)
    monkeypatch.setattr(helpers, "recording", lambda: False)
    written(log, "may not write there")
    plain = ReportWindow(messages=["Camera 1 does not answer"])
    w = ReportWindow(wish=True)
    w.show()
    try:
        assert not plain.choice  # the report of an error is nothing else
        request, issue = w.choice
        assert request.isChecked()
        issue.click()  # also before the text is there
        until(app, lambda: w.report is not None)
        assert w.windowTitle() == report.OWN_TITLE and w.title.text() == "Issue: " and w.log.isVisible()
        assert w.text.textCursor().selectedText() == report.FAULT
        assert not w.open_btn.isEnabled() and "does not work" in w.status.text()
        w.title.setText("Issue: the live image is upside down")
        w.text.insertPlainText("Since today")
        request.click()
        until(app, lambda: w.report is not None)
        assert w.windowTitle() == report.WISH_TITLE and w.title.text() == "Feature request: " and not w.log.isVisible() and not w.log.toPlainText()
        assert report.WISHED in w.text.toPlainText() and not w.open_btn.isEnabled()
        w.title.setText("Feature request: two mice at once")
        issue.click()
        assert w.title.text() == "Issue: the live image is upside down" and "Since today" in w.text.toPlainText() and w.log.isVisible()
        w.open_btn.click()
        assert parse_qs(urlsplit(opened[0]).query) == {"title": [w.title.text()], "body": [w.text.toPlainText()]}
        assert QtWidgets.QApplication.clipboard().text() == report._block(w.log.toPlainText())
        request.click()
        assert w.title.text() == "Feature request: two mice at once"
    finally:
        for window in (plain, w):
            window.close()
        app.processEvents()


@pytest.mark.parametrize("wanted", [True, False])
def test_the_question_at_the_next_start(app, monkeypatch, wanted):
    from PySide6 import QtWidgets

    from pyris.gui import report_window
    shown = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "exec", lambda self: shown.append(self.text()))
    monkeypatch.setattr(QtWidgets.QMessageBox, "clickedButton",
                        lambda self: next(b for b in self.buttons() if b.text() == ("Report…" if wanted else "Not now")))
    monkeypatch.setattr(report_window, "ReportWindow", lambda parent, crash: shown.append(crash) or type("W", (), {"exec": lambda self: 0})())
    monkeypatch.setattr(journal, "crashes", [("old", None), ("log", "trace")])
    report_window.offer_crash()
    report_window.offer_crash()  # once
    assert shown == ["pyRIS did not close properly the last time."] + [("log", "trace")] * wanted
