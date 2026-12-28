# The setups of the Keller lab

How the imaging setups of the [Keller lab](https://www.fmi.ch) are made up, kept apart from the rest of pyRIS. They are examples as well: on any computer they can be chosen in the start
window and open with simulated devices, so that you can look at every page and setting without any hardware. Their hardware is used only on their own computers.

| Folder | What is in it |
|---|---|
| `rigs/<setup>/` | `rig.yaml`: its devices, wiring and start values. `TODO.md`: what is still to be entered or checked |
| `rigs/lab.yaml` | the names of the rooms |
| `devices/` | the signals that our auxiliary recorders save, with the names that our analysis looks for |
| `brain-map/` | our usual imaging places, "14 regions" |

**For another lab.** Nothing in pyRIS depends on this folder: delete it, and only your own setups are offered. Make them with "New setup" in the start window, which writes them to `rigs/`.
Signals, rooms and regions of your own go into your lab-config, in folders with the same names ([private settings](../docs/setups-and-devices.md#private-settings)).

**How pyRIS reads it.** As if the files were in `rigs/`: a setup is called `rigs/<setup>/rig.yaml` in the lab-config, in profiles and in messages. What a computer saves (last values, settings,
calibrations, profiles) is written to `rigs/<setup>/`, never here. A file that is in `rigs/` itself comes in place of the one here,
so put your changes there: each update of an installed pyRIS writes this folder anew, also if it was deleted.

**Nothing private here.** No computer names, network addresses, paths, serial numbers or passwords: they are in the lab's private repository, and `tests/test_nothing_private.py` looks for them.
