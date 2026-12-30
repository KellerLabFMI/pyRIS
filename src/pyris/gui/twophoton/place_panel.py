"""Where the stage is, and the way to a saved location, on the viewer page. Everything else about the stage is in the panels Stage and Saved locations, which a
button opens beside the images."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from .. import theme


class PlacePanel(theme.Panel):
    more_shown = QtCore.Signal(bool)

    def __init__(self, engine, stage, locations):
        """stage, locations: the panels whose numbers and buttons these are."""
        super().__init__("Place")
        self.engine, self.stage, self.locations = engine, stage, locations
        v = self.body
        v.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.values = {a: theme.label("–", "numbers") for a in ("x", "y", "z") if a in stage.values}
        v.addLayout(theme.side_by_side(*(theme.form_field(a, w) for a, w in self.values.items())))
        self.saved = theme.ShortCombo()
        self.saved.help = "The saved locations. The chosen one is also the reference, with which Find reference compares"
        self.saved.setAccessibleName("Saved location")
        self.saved.setPlaceholderText("Nothing saved yet")
        self.saved.activated.connect(lambda i: locations.table.selectRow(i))
        v.addWidget(self.saved)
        self.go, self.save = QtWidgets.QPushButton("Go to"), QtWidgets.QPushButton("Save here")
        self.twins = ((self.go, locations.go), (self.save, locations.save))
        for mine, other in self.twins:
            mine.setIcon(other.icon())
            mine.clicked.connect(other.click)
        v.addLayout(theme.side_by_side((self.go, 1), (self.save, 1)))
        self.stop = theme.stop_motion_button(stage.stop.text(), stage.stop.toolTip())  # Go to moves the stage: it can be stopped here too
        self.stop.clicked.connect(stage.stop.click)
        v.addWidget(self.stop)
        self.more = QtWidgets.QPushButton()
        self.more.setCheckable(True)
        self.more.setToolTip("Shows or hides, beside the images, everything about the stage: origin, arrows, map, Find reference, several locations")
        self.more.setChecked(bool(engine.cfg["display"]["places"]))
        self.more.toggled.connect(self._more)
        self._say_more()
        v.addWidget(self.more)
        self.update_state()

    def _say_more(self) -> None:
        self.more.setText("Hide stage and locations" if self.more.isChecked() else "Stage and locations")

    def _more(self, on: bool) -> None:
        self._say_more()
        self.update_state()
        self.engine.cfg["display"]["places"] = on
        self.more_shown.emit(on)

    def update_state(self) -> None:
        for a, w in self.values.items():
            text = self.stage.values[a].text()
            if w.text() != text:
                w.setText(text)
        names, chosen = [p.name for p in self.locations.map.locations], self.locations.selected()
        if names != [self.saved.itemText(i) for i in range(self.saved.count())]:
            self.saved.clear()
            self.saved.addItems(names)
        self.saved.setPlaceholderText("Choose a location" if names else "Nothing saved yet")
        self.saved.setCurrentIndex(-1 if chosen is None else chosen)
        self.saved.setEnabled(bool(names) and self.locations.list.isEnabled())
        for mine, other in self.twins:
            mine.setEnabled(other.isEnabled())
            mine.setText(other.text())
            mine.setToolTip(other.toolTip())
        self.stop.setVisible(not self.stage.stop.isHidden() and not self.more.isChecked())  # else the one of the panel Stage is in view
        self.stop.setEnabled(self.stage.stop.isEnabled())
