"""The page Behaviour camera of an imaging program and of the auxiliary recorder, for setups whose camera is on that computer.

It holds the window of the behaviour camera (window.py) with its own engine, whose camera and tracking are processes of their own: neither the
images nor the auxiliary inputs wait for them. On the other computer the page is locked and says where the camera is (engine/streams.py)."""

from __future__ import annotations

from ..auxrec.page import AuxRecPage


class BehaviourPage(AuxRecPage):
    STREAM, WORDS = "behaviour", "Behaviour camera"
