"""Yokogawa CSU-X1. See drivers/yokogawa.py. The basic model turns with 1800 rpm only: it tells its highest speed when it opens."""

from ..yokogawa import WIRING, Yokogawa


class CsuX1(Yokogawa):
    driver, title = "yokogawa_x1", "Yokogawa CSU-X1"
    wiring = WIRING
    SET = {"emission": "FW_POS, 1", "emission_2": "FW_POS, 2", "dichroic": "DM_POS"}
    POSITIONS = {"emission": 6, "emission_2": 6, "dichroic": 3}

