"""The two warnings before an output is switched on by hand that can damage a device or reach an animal (panel Test outputs)."""

from __future__ import annotations

from PySide6 import QtWidgets

from labstyle import set_kind

from . import theme


class RiskDialog(QtWidgets.QDialog):
    """One question. Enter, Escape and closing the window mean no."""

    WIDTH = 460  # of the text

    def __init__(self, parent, title: str, texts: list[str], go: str, tip: str, danger: bool = False):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        lay = QtWidgets.QVBoxLayout(self)
        for k, text in enumerate(texts):
            words = theme.label(text, "body" if k == 0 else "secondary", True)
            words.setFixedWidth(self.WIDTH)
            words.setMinimumHeight(words.heightForWidth(self.WIDTH) + words.fontMetrics().descent())  # or its last line is cut
            lay.addWidget(words)
        buttons = QtWidgets.QDialogButtonBox()
        self.go = buttons.addButton(go, QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        self.go.setAutoDefault(False)
        self.go.setToolTip(tip)
        if danger:
            set_kind(self.go, "danger")
        self.cancel = buttons.addButton(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        self.cancel.setToolTip(theme.LEAVE)
        self.cancel.setDefault(True)
        self.cancel.setFocus()
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)


def warning(parent, out: dict) -> RiskDialog:
    return RiskDialog(parent, "This can cause damage", [
        f"Switching {out['name']} ({out['line']}) by hand can damage the device at it, or give a stimulus that nobody expects.",
        out["risk"],
        f"Recommended: disconnect {out['line']} from everything that it is connected to, and measure at the open cable."],
        "I understand", "Goes on to the last question. Nothing is switched yet")


def last_question(parent, out: dict) -> RiskDialog:
    return RiskDialog(parent, "Switch on by hand", [
        "Are you sure you want to continue?", f"{out['name']} ({out['line']}) is switched on now, for 1 minute at most."],
        "Continue", "Switches the output on", danger=True)


def confirmed(parent, out: dict) -> bool:
    """Both warnings, one after the other. out: of Engine.outputs()."""
    return all(d(parent, out).exec() == QtWidgets.QDialog.DialogCode.Accepted for d in (warning, last_question))
