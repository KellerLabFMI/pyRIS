"""The log of the program, the same in every window."""

from __future__ import annotations

from PySide6 import QtWidgets

from labstyle import set_kind

from . import theme


class LogPanel(theme.Panel):
    def __init__(self, engine):
        super().__init__("Log")
        self.engine, self._n = engine, 0
        self.view = QtWidgets.QPlainTextEdit(readOnly=True)
        set_kind(self.view, "log")
        self.body.addWidget(self.view)

    def refresh(self) -> None:
        log = self.engine.log
        if len(log) == self._n:
            return
        for when, level, text in log[self._n:]:
            self.view.appendPlainText(f"{when}  {level:<5}  {text}")
        self._n = len(log)
        bar = self.view.verticalScrollBar()
        bar.setValue(bar.maximum())
