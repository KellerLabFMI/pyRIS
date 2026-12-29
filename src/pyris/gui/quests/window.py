"""The window that Train models in the start window opens: the page Quests, and the page Training. It belongs to no setup and uses no device, so it can be
opened on any computer, best on one with a graphics card."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, set_kind

from ...engine import journal, users
from ...engine.quests.desk import Desk
from ...engine.quests.training import Training
from .. import theme
from ..detach import Detacher, FewPages, OwnPlace
from ..report_window import RequestButton
from .page import QuestsPage
from .training_page import TrainingPage


def _say(text: str, level: str = "INFO") -> None:
    journal.write(level, text)


class TrainWindow(FewPages, QtWidgets.QMainWindow):
    PAGES = ("Quests", "Training")

    def __init__(self, user: str = "", desk: Desk | None = None, work: Training | None = None):
        super().__init__()
        self.setWindowTitle("pyRIS: train models")
        self.resize(1500, 900)
        self.place = OwnPlace(self, "Train models", user, users.LOCAL)
        self.work = work or Training(say=_say)
        self.quests = QuestsPage(user, desk, say=_say)
        self.training = TrainingPage(self.work)
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        outer = QtWidgets.QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        bar = QtWidgets.QFrame()
        bar.setProperty("kind", "bar")
        row = QtWidgets.QHBoxLayout(bar)
        row.setContentsMargins(SIZE["padding"], 0, SIZE["padding"], 0)
        self.tabs = theme.Tabs()
        self.tabs.setAccessibleName("Pages")
        self.tabs.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)  # the arrow keys are for the answers
        row.addWidget(self.tabs)
        row.addStretch(1)
        row.addWidget(QtWidgets.QLabel("Train models"))
        self.request_btn = RequestButton()
        row.addWidget(self.request_btn)
        outer.addWidget(bar)
        self.pages = QtWidgets.QStackedWidget()
        outer.addWidget(self.pages, 1)
        around = QtWidgets.QWidget()  # the same margins as in the other windows
        lay = QtWidgets.QVBoxLayout(around)
        lay.setContentsMargins(*4 * (SIZE["gap"],))
        lay.addWidget(self.quests)
        for title, page in zip(self.PAGES, (around, self.training)):
            self.pages.addWidget(page)
            self.tabs.addTab(title)
        self.detach = Detacher(self, self.place.display)
        self.tabs.currentChanged.connect(self._page_chosen)
        QtCore.QTimer.singleShot(0, self.detach, self.detach.restore)

    def _page_chosen(self, i: int) -> None:
        self.pages.setCurrentIndex(i)
        self.detach.page_chosen(i)

    def open_place(self) -> None:
        self.place.open()

    def closeEvent(self, ev) -> None:
        if self.work.busy and not self._sure():
            ev.ignore()
            return
        self.detach.store()
        self.detach.end()
        self.place.keep()
        self.quests.end()
        self.training.timer.stop()
        self.work.close()
        super().closeEvent(ev)

    def _sure(self) -> bool:
        what = {"install": "installation", "label": "labelling of the folder", "export": "export", "import": "import"}.get(self.work.busy, "training")
        box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Warning, "Close", f"End the {what} and close?", parent=self)
        box.setInformativeText(f"The {what} runs only while this window is open. What it has done so far is lost; answers and earlier networks are kept.")
        go = box.addButton("End and close", QtWidgets.QMessageBox.ButtonRole.DestructiveRole)
        set_kind(go, "danger")
        keep = box.addButton("Keep open", QtWidgets.QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(keep)
        box.exec()
        return box.clickedButton() is go
