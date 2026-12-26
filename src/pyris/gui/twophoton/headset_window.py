"""The hologram in a VR headset: address and code for its browser, and whether it is there. Opened from the hologram, whose look it follows. Engine: headset.py.

The headset can come only while this window is open."""

from __future__ import annotations

import threading

from PySide6 import QtCore, QtWidgets

from labstyle import COLOR, SIZE

from ...engine.twophoton import headset
from .. import theme

BUTTON = "VR headset"
TIP = "Look at this stack in a VR headset (Meta Quest 3): walk around it, hold it in your hands, lean into it. The browser of the headset shows it, no app is needed"
STEPS = ("Connect the headset: to the same network as this computer, or by a USB cable with the button below.",
         "Open the address in the browser of the headset. It warns that it does not know this computer: choose Advanced, then Proceed. It asks only the first time.",
         "Enter the code, then choose Show it on black. Contrast and colours can be set here, and in the headset on the panel to the right of the stack.")
FIREWALL = ("If the address does not open: Windows asks once whether Python may be reached from the network, and somebody with administrator rights has to allow it. "
            "Some networks keep Wi-Fi and cable apart; then use a router of your own.")
CABLE_TIP = ("Without any network. The headset has to be in developer mode, and the program adb has to be on this computer. Press it again when the cable was unplugged")
COLORS = ("window", "panel", "control", "border", "text", "text_secondary", "accent", "on_accent", "error", "ok", "warning")


class HeadsetWindow(QtWidgets.QDialog):
    def __init__(self, parent, title: str = "Hologram in a VR headset", steps=STEPS, shows: str = "The headset shows this stack. What you change here is seen there too."):
        """shows: what is said while the headset has everything."""
        super().__init__(parent)
        self.setWindowTitle(title)
        self._shows = shows
        self.offer, self.error = None, ""
        self._cable = None  # (the offer, what is missing), written by the thread that looks for the headset
        lay = QtWidgets.QVBoxLayout(self)
        lay.setSpacing(SIZE["gap"])
        self.status = theme.Status()
        lay.addWidget(self.status)
        p = theme.Panel("In the browser of the headset")
        form = theme.body_layout(p, QtWidgets.QFormLayout)
        self.address, self.code, self.others = (theme.label("", "numbers") for _ in range(3))
        for w, name in ((self.address, "Address"), (self.code, "Code"), (self.others, "Other addresses")):
            w.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
            w.setAccessibleName(name)
            form.addRow(name, w)
        self.others.setToolTip("This computer is in several networks. Use the address that begins like that of the headset")
        self.form = form
        lay.addWidget(p)
        p = theme.Panel("How to")
        for k, words in enumerate(steps):
            p.body.addWidget(theme.label(f"{k + 1}. {words}", wrap=True, whole=True))
        p.body.addWidget(theme.label(FIREWALL, wrap=True, whole=True))
        lay.addWidget(p)
        self.cable_says = theme.Status()
        self.cable_says.hide()
        lay.addWidget(self.cable_says)
        lay.addStretch(1)
        row = QtWidgets.QHBoxLayout()
        self.new = QtWidgets.QPushButton("New code")
        self.new.setToolTip("The present one no longer works, and a headset that is there has to enter the new one")
        self.new.clicked.connect(self._again)
        self.cable = QtWidgets.QPushButton("Connect by USB cable")
        self.cable.setToolTip(CABLE_TIP)
        self.cable.clicked.connect(self._by_cable)
        close = QtWidgets.QPushButton("Close")
        close.setToolTip("Nobody can load the stack any more. A headset keeps what it already shows until its page is closed")
        close.clicked.connect(self.close)
        row.addWidget(self.cable)
        row.addWidget(self.new)
        row.addStretch(1)
        for w in (self.cable, self.new, close):
            w.setAutoDefault(False)
        row.addWidget(close)
        lay.addLayout(row)
        self.setMinimumWidth(560)

    def open(self):
        """Offers the page, if it does not yet."""
        if self.offer is None:
            self._begin()
        self.show()
        self._make_room()
        self.raise_()
        self.activateWindow()

    def _make_room(self):
        """A window with texts that wrap opens too low for them."""
        self.layout().activate()
        self.resize(self.width(), max(self.height(), self.layout().totalHeightForWidth(self.width())))

    def _begin(self):
        self.error = ""
        self.cable_says.hide()
        try:
            self.offer = headset.Offer({name: COLOR[name] for name in COLORS})
        except (OSError, ImportError) as error:
            self.error = f"The page for the headset cannot be offered: {error}"
        found = headset.addresses() if self.offer is not None else []
        if self.offer is not None and not found:
            self.error = "This computer is in no network. Use a cable, or connect it to the network of the headset and press New code."
        shown = [f"https://{a}:{self.offer.port}" for a in found]
        self.address.setText(shown[0] if shown else "-")
        self.others.setText("\n".join(shown[1:]))
        self.form.setRowVisible(self.others, len(shown) > 1)
        self.code.setText(self.offer.code if self.offer is not None else "-")

    def _by_cable(self):
        offer = self.offer
        if offer is None:
            return
        self.cable.setEnabled(False)
        self.cable_says.show()
        self.cable_says.set("active", "Looking for the headset at the cable", busy=True)
        self._make_room()

        def look():
            self._cable = offer, headset.by_cable(offer.port)
        threading.Thread(target=look, name="headset cable", daemon=True).start()

    def _cable_found(self):
        (offer, missing), self._cable = self._cable, None
        if offer is self.offer:
            self.cable_says.set(*(("warning", missing) if missing else ("ok", f"Connected by cable. Open https://localhost:{offer.port} in the headset.")))

    def _again(self):
        self.stop()
        self._begin()

    def stop(self):
        """Also from another thread, when the program closes."""
        offer, self.offer = self.offer, None
        if offer is not None:
            offer.close()

    def reject(self):
        """However it is closed: Qt calls this for the button, for Esc and for the x of the window."""
        self.stop()
        super().reject()

    def follow(self, waits: bool, shown: headset.Shown | None):
        """From the timer of the hologram. shown: only when something has changed."""
        if self._cable is not None:
            self._cable_found()
        offer = self.offer
        self.cable.setEnabled(offer is not None and not waits and not self.cable_says.busy())
        if offer is not None:
            offer.waits = waits
            if shown is not None:
                offer.show(shown)
        self.status.set(*self.state(waits))

    def state(self, waits: bool) -> tuple[str, str]:
        """How it stands with the headset, for theme.Status."""
        offer = self.offer
        if self.error or offer is None:
            return "error", self.error or "The page for the headset is not offered."
        if offer.blocked():
            return "warning", "Too many wrong codes were entered. Press New code."
        if waits:
            return "idle", "Waits: something is being recorded. A headset keeps what it already shows."
        if offer.loaded():
            return "ok", self._shows
        if offer.connected():
            return "busy", "The headset is loading the stack"
        return "idle", "Waiting for the headset."
