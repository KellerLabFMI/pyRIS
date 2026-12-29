"""The pinhole of a scan head, for confocal imaging with one photon."""

from __future__ import annotations

from ...engine.confocal.pinhole import OUT
from .. import theme


class PinholePanel(theme.Panel):
    def __init__(self, engine):
        super().__init__("Pinhole")
        self.engine = engine
        self.size = theme.ShortCombo()
        self.size.help = "Smaller: sharper in depth, but with less light. 1 Airy unit is a good start. Without a pinhole: no optical sections with one photon"
        self.size.activated.connect(self._choose)
        self.words = theme.StateDot("busy", "Connecting")
        self.body.addLayout(theme.side_by_side((theme.form_field("Diameter", self.size), 1), (self.words, 2)))
        self.status = theme.Status()
        self.status.hide()
        self.body.addWidget(self.status)

    def _choose(self, k):
        try:
            self.engine.set_pinhole(self.size.itemData(k))
            self.status.hide()
        except Exception as error:
            self.status.set("error", str(error))
            self.status.show()

    def update_state(self):
        link = self.engine.links["pinhole"]
        self.size.setEnabled(link.connected and self.engine.state != "recording")
        if not link.connected:
            self.words.set_status("error" if link.answered else "busy", "Not connected" if link.answered else "Connecting")
            return
        if not self.size.count():
            for um in link.driver.sizes:
                self.size.addItem("No pinhole" if um == OUT else f"{um:g} µm", um)
        um, airy = link.state.get("um"), link.state.get("airy")
        if not self.size.view().isVisible():
            self.size.setCurrentIndex(self.size.findData(um))
        self.words.set_status("warning" if um is None else "ok", "Size not known" if um is None else "Open" if um == OUT else "Airy units not known" if airy is None else
                              f"{airy:.2f} Airy units")
