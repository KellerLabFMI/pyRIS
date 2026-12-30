"""Settings, Pages: which of the pages that can be on several machines of a setup this one shows (engine/page_switch.py)."""

from __future__ import annotations

from PySide6 import QtWidgets

from ..engine import page_switch
from . import theme

# as a section of the Settings page. It has no fields: a choice counts at once
SECTION = ("Pages", (), "These pages need no device, so every machine of a setup can have them. The choice is for all users of this machine and counts at once. "
           "Quests waits while this computer records.", [])


class PagesPart(QtWidgets.QWidget):
    def __init__(self, win):
        super().__init__()
        self.win, self.boxes = win, {}
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        for page in page_switch.PAGES:
            if page not in win.PAGES:
                continue
            box = self.boxes[page] = QtWidgets.QCheckBox(f"{page} on this machine")
            box.setToolTip("Without the tick this page is not shown on this computer. Nothing is deleted")
            box.setChecked(page_switch.is_on(win.cfg, page))
            box.toggled.connect(lambda on, page=page: self._switch(page, on))
            lay.addWidget(box)
        self.note = theme.Status()
        lay.addWidget(self.note)

    def _switch(self, page: str, on: bool) -> None:
        try:
            page_switch.switch(self.win.cfg, page, on)
        except OSError as error:
            self.note.set("error", f"It could not be saved: {error}")
            return
        self.note.clear()
        if not on:
            for name, part in zip(self.win.PAGES, tuple(self.win.detach.page_parts)):
                if name == page:
                    self.win.detach.put_back(part)  # if it is in a window of its own
        self.win.page_list.hide_page(page, not on, "switch")
