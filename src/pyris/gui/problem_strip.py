"""The red strip for problems of the lab style, with a button that reports them (report_window.py)."""

from __future__ import annotations

from PySide6 import QtWidgets

import labstyle


class ProblemStrip(labstyle.ProblemStrip):
    def __init__(self):
        super().__init__()
        self.report = None  # the window with the report, while it is open
        self.button = QtWidgets.QPushButton("Report…")
        self.button.setToolTip("Make an issue for pyRIS on GitHub from this. You see and change the text first")
        self.button.clicked.connect(self._report)
        self.layout().insertWidget(1, self.button)
        for b in self.findChildren(QtWidgets.QPushButton):
            if b is not self.button:
                b.setToolTip("You have seen this: takes the strip away. It does not solve the problem")

    def _report(self) -> None:
        from .report_window import ReportWindow
        if self.report is None:
            self.report = ReportWindow(self.window(), messages=self._messages)
            self.report.finished.connect(self._closed)
        self.report.show()
        self.report.raise_()
        self.report.activateWindow()

    def _closed(self, _result) -> None:
        self.report = None
