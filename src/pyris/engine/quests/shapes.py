"""The four usual shapes of dendritic spines, and how large they usually are.

The sizes are those of Harris, Jensen and Tsao 1992 (doi.org/10.1523/JNEUROSCI.12-07-02685.1992) and others, as put together in table 1 of Alimohamadi et al.
2021 (doi.org/10.3389/fphys.2021.657074): mostly electron microscopy of the hippocampus (CA1) of rats, mean and spread. A head there has a volume but no width;
its diameter is that of a ball with this volume. Pyramidal cells in layer 2/3 of the visual cortex of mice: neck 0.66 ± 0.37 µm long and 0.20 ± 0.06 µm wide, volume
0.09 ± 0.07 µm³, all spines together (Arellano et al. 2007, doi.org/10.3389/neuro.01.1.1.010.2007). There, and in other large samples, the shapes run into each other.

They are to compare with, and no rule: nothing is measured here. Under a two-photon microscope a neck is thinner than the focus, and everything looks larger.
"""

from __future__ import annotations

from typing import NamedTuple

SIZES = ("Length (µm)", "Neck length (µm)", "Head diameter (µm)", "Volume (µm³)", "Surface (µm²)")


class SpineShape(NamedTuple):
    name: str
    key: str  # on the keyboard, a letter of its name
    looks: str
    usual: tuple[str, ...]  # as SIZES; "–": not known, or it has none
    more: tuple[str, ...]  # about each size: its spread, and what else there is to know


# Their places in this list are what the answers say (files.Answer.spine_shapes): add new ones at the end
SPINE_SHAPES = (
    SpineShape("Stubby", "B", "Short and thick, without a neck", ("0.44", "–", "0.32", "0.03", "0.45"),
               ("± 0.15", "", "± 0.13, of the whole spine: it has no head of its own", "± 0.01", "± 0.14")),
    SpineShape("Thin", "T", "A long thin neck with a small head", ("0.98", "0.51", "0.4", "0.04", "0.59"),
               ("± 0.42", "± 0.34. It is 0.10 ± 0.03 µm wide", "Calculated from its volume, as for a ball", "± 0.02", "± 0.29")),
    SpineShape("Mushroom", "M", "A large head on a neck", ("1.5", "0.43", "0.8", "0.29", "2.7"),
               ("± 0.25", "± 0.21. It is 0.20 ± 0.07 µm wide", "Calculated from its volume, as for a ball", "± 0.13", "± 0.93")),
    SpineShape("Filopodium", "F", "Long and thin, without a head", ("> 2", "–", "< 0.3", "–", "–"),
               ("Up to 20", "", "Of the whole: it has no head", "", "")),
)
