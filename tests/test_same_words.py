"""The same words in every window: main and listener for who starts a recording, Data viewer for the page that is Playback in the code."""

import ast
import re
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "src" / "pyris"
OLD = {r"\b[Ll]eader\b|\b[Ff]ollower\b": "the program that starts the recordings is main, the others are listeners",
       r"\bPlayback\b": "the page is called Data viewer",
       r"\bePhys\b": "it is ephys, or Ephys at the start",
       r"\b(EEG|recordings|fMRI|videos?) (of|from) (people|a person)\b|\b[Ss]timuli for (people|a person)\b|\bamplifiers? for people\b":
           "it is human EEG and human recordings, and who is recorded is the participant"}
REPLAY = ("vrcontrol", "analog_out")  # the VR controller plays visual flow again: that is a playback


def texts(file: Path):
    """(line, text) of all strings with more than one word, without the descriptions of modules, classes and functions."""
    tree = ast.parse(file.read_text(encoding="utf-8"))
    about = {id(n.body[0].value) for n in ast.walk(tree)
             if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef)) and n.body and isinstance(n.body[0], ast.Expr)}
    return [(n.lineno, n.value) for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in about and " " in n.value.strip()]


def test_old_words_are_in_no_window_and_no_message():
    found = [f"{file.relative_to(SOURCE).as_posix()}, line {line}: {text!r}: {why}" for file in sorted(SOURCE.rglob("*.py"))
             for line, text in texts(file) for old, why in OLD.items()
             if re.search(old, text) and not ("Data" in why and set(REPLAY) & set(file.parts))]
    assert not found, "\n".join(found)


def test_the_words_of_a_choice():
    from pyris.gui.ephys.starter import roles
    assert roles("Imaging", ["EEG"]) == "Main: Imaging, Listener: EEG"
    assert roles("EEG", ["Imaging", "Patch clamp"]) == "Main: EEG, Listeners: Imaging and Patch clamp"
    assert roles("Imaging", ["EEG", "Patch clamp", "LFP"]) == "Main: Imaging, Listeners: EEG, Patch clamp and LFP"


def test_the_page_keeps_its_name_in_the_settings():
    """The order of the pages, detached windows and widths of the columns are kept under these names: old profiles are read as before."""
    from pyris.gui import fiber, main_window, page_list, twophoton
    from pyris.gui.fiber import window as fiber_window
    from pyris.gui.twophoton import window as twophoton_window
    assert fiber and twophoton and page_list.page_title("Playback") == "Data viewer"
    for module in (main_window, twophoton_window, fiber_window):
        assert "Playback" in module.PAGES
