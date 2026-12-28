"""A piezo for the focus whose controller follows a voltage of the scanner's board: under the objective, or under the sample.

There is nothing to open: the scanner driver plays the voltage with the lines (../scanner/ni_resonant.py), keeps it inside piezo.limit_v and brings it slowly to
another place. So this module says only that the setup has a piezo, and what has to be known of it. If it is taken out of the setup, its output is emptied,
nothing is sent there, and the motorized z of the stage is what moves the focus (settings.with_piezo).

No value is suggested for the distance and the direction: the objective could touch the sample if one of them were wrong."""

from ...engine.device import Driver, Need, Wire


def _known(cfg, beside=()) -> bool:
    return bool(cfg["piezo"]["um_per_v"]) and bool(cfg["piezo"]["more_volts"])


class VoltagePiezo(Driver):
    driver, title = "voltage", "Piezo that follows a voltage"
    note = "Leave its controller off until its lowest and highest voltage are entered. The output has 0 V before pyRIS uses it."
    # not asked for by the wires: a setup from before there was this module works without them
    needs = (Need("How far and in which direction 1 V moves the focus: enter it on the next page. Without it the piezo does not count against the travel of the stage, and Find focus does not move.", _known),)
    wiring = (Wire("piezo.um_per_v", "The focus moves for 1 V by (µm)", "number", needed=False, hint="From the data sheet of the piezo and its controller, better measured"),
              Wire("piezo.more_volts", "With more volts the focus goes", "choice", needed=False, options=(("deeper", "deeper into the sample"), ("higher", "higher, out of the sample"))),
              Wire("piezo.limit_v.*", "voltage that it may get (V)", "number", start=True,
                   hint="What its controller bears, and less if the objective could touch the sample. Refused outside"))
