"""Settings of what a spinning disk setup has besides cameras, lights and board. A setup without them has the kinds `none` and never reads this."""

DISK: dict = {
    "name": "Spinning disk",
    "com_port": "",
    "baud": 115200,
    "min_rpm": None,  # what can be set; None: not known
    "max_rpm": None,
    "images_per_turn": None,  # how often the pinholes cover the whole image in one turn. None: the exposure is not compared with the disk
    "rpm": None,  # of a disk that is set by hand, at the start
    "tolerance_percent": 2.0,  # the disk is at its speed when it is this close
    "positions": {},  # part -> number of its positions, for units that do not tell it
    "has_shutter": False,  # CrestOptics commands: only the CARV II has one
    "settle_s": 0.0,  # after each order, for a unit that does not say when a part has arrived
}

PINHOLE: dict = {
    "name": "Pinhole",
    "library_folder": "",
    "sizes_um": [],  # in the order of the positions
    "emission_nm": None,
    "magnification": None,  # between the sample and the pinhole
    "na": None,  # of the objective
}

LASER: dict = {
    "name": "Imaging laser",
    "com_port": "",
    "baud": 9600,
    "address": "",  # of a laser that is reached over the network: the computer with its maker's program. Empty: this one
    "serial": "",  # and its serial number, which that program shows
    "channel": 1,  # and which of its outputs
    "fixed_nm": None,  # wavelength of a laser that pyRIS does not talk to
    "min_nm": None,
    "max_nm": None,
    "shutter_line": "",  # a shutter in the beam of such a laser. Empty: pyRIS can neither move nor see its shutter
    "dispersion": False,  # True: its dispersion compensation is set here
}

POWER: dict = {
    "name": "Laser power",
    "com_port": "",
    "max_percent": 100.0,  # of the light that the modulator lets through at most; refused above
    # At the sample, of all beamlets together; refused above, once mw_at_full is entered. In one study with a disk 160 mW did no visible harm and 190 mW did
    # (doi.org/10.1364/BOE.514826): what a preparation bears has to be found out for each setup
    "max_power_mw": 150.0,
    "mw_at_full": {},  # {wavelength in nm: mW at the sample at 100 %}, measured
    "zero_deg": None,
    "counts_per_deg": None,
    "motor": 1,
    "analog_line": "",
    "zero_v": None,
    "full_v": None,
    "limit_v": [0.0, 2.0],
    "tolerance_percent": 0.5,
}
