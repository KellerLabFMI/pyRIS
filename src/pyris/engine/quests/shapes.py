"""The four usual shapes of dendritic spines, and how large they are in the cortex.

The sizes are medians of 3,738 spines of mouse somatosensory cortex, measured for pyRIS in the open electron microscopy of Kasthuri et al. 2015
(doi.org/10.1016/j.cell.2015.06.054): one volume of tissue of one young adult mouse. Nobody has said there which shape a spine has, and no paper that could be read
gives sizes per shape for the cortex, so usual rules decide: a neck shorter than 0.25 µm is stubby; a head of 0.6 µm or more is a mushroom (Harris et al. 1992,
doi.org/10.1523/JNEUROSCI.12-07-02685.1992), a smaller one thin; more than 3 times as long as wide, and nowhere 1.5 times as wide as its neck, is a filopodium (close to Vardalaki et al. 2022,
doi.org/10.1038/s41586-022-05483-6). Length and neck: along the middle. Head diameter: that of a ball with the volume of the head. How it was measured, and compared
with sizes that were published for spines of the same data (Ofer et al. 2021, doi.org/10.1002/dneu.22829), is in
tools/quests/cortex_spines.py of commit 38d9d144.

They are to compare with, and no rule: nothing is measured here, and in the cortex the shapes run into each other. Under a two-photon microscope a neck is
thinner than the focus, and everything looks larger.
"""

from __future__ import annotations

from typing import NamedTuple

SIZES = ("Length (µm)", "Neck length (µm)", "Head diameter (µm)", "Volume (µm³)", "Surface (µm²)")


class SpineShape(NamedTuple):
    name: str
    key: str  # on the keyboard: side by side, above F (none) and D (cannot tell)
    looks: str
    usual: tuple[str, ...]  # as SIZES; "–": not known, or it has none
    more: tuple[str, ...]  # half of them are in this range


# Their places in this list are what the answers say (files.Answer.spine_shapes): add new ones at the end
SPINE_SHAPES = (
    SpineShape("Stubby", "Q", "Short and thick, almost without a neck", ("0.85", "0.15", "0.44", "0.05", "0.77"),
               ("0.61 to 1.32", "0.10 to 0.20", "0.35 to 0.56", "0.02 to 0.10", "0.46 to 1.44")),
    SpineShape("Thin", "W", "A long thin neck with a small head", ("2.0", "1.3", "0.44", "0.06", "1.1"),
               ("1.5 to 2.5", "0.9 to 1.8", "0.39 to 0.49", "0.04 to 0.08", "0.9 to 1.4")),
    SpineShape("Mushroom", "E", "A large head on a neck", ("2.3", "1.2", "0.70", "0.21", "2.5"),
               ("2.0 to 2.7", "0.8 to 1.6", "0.64 to 0.78", "0.17 to 0.29", "2.1 to 3.0")),
    SpineShape("Filopodium", "R", "Long and thin, without a head", ("1.7", "–", "–", "0.04", "0.84"),
               ("1.1 to 2.1. Only 44 were found", "", "", "0.02 to 0.05", "0.54 to 1.0")),
)
