"""Yokogawa CSU-W1. See drivers/yokogawa.py. With two disks (50 and 25 µm pinholes) "disk" chooses one."""

from ..yokogawa import WIRING, Yokogawa


class CsuW1(Yokogawa):
    driver, title = "yokogawa_w1", "Yokogawa CSU-W1"
    wiring = WIRING
    SET = {"emission": "FW_POS, 1", "emission_2": "FW_POS, 2", "dichroic": "DMM_POS, 1", "disk": "DC_SLCT", "port": "PT_POS, 1", "aperture": "AP_WIDTH, 1",
           "frap": "PB_POS, 1", "magnifier": "EOS_POS, 1"}
    POSITIONS = {"emission": 10, "emission_2": 10, "dichroic": 3, "disk": 2, "port": 3, "aperture": 10, "frap": 3, "magnifier": 2}

    def status(self):
        s = super().status()
        if s["parts"].get("disk") == -1:  # how the unit says that no disk is in the beam
            s["in_beam"], s["parts"]["disk"] = False, None
        return s
