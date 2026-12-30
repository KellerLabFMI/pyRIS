# Share setups with another lab

A lab that has, or wants, the same hardware can use your setups directly. pyRIS writes them into a zip file without your private details, and the other lab imports it.

| I want to | |
|---|---|
| give setups to another lab | [Write the file](#write-the-file) |
| use setups that I was given | [Import the file](#import-the-file) |
| build the same as a setup in the list | [Without a file](#without-a-file) |

## Write the file

1. In the start window, beside the list of setups, press *Share setups*, then *Share setups with another lab*. (*Share with another lab* in *Choose lab-config* opens the same window.)
2. Tick all setups, a room, or a single setup. A setup goes with all its machines. Those that your lab has entered are ticked.
3. Read *In the file*, which shows the whole text, and *Stays here*. If the name of your lab or another word should not be in it, enter it below the list.
4. *Save as zip* writes the file. pyRIS sends nothing.

| In the file | Stays here |
|---|---|
| devices, how they are wired, NI boards and lines | names of computers, users and servers, addresses, folders |
| which machine has which module | COM ports, serial numbers, device files such as bitfiles |
| cameras, lights, channels, start values, most limits | what was measured at your devices: laser power, ball, piezo, stage limits, limits of a stimulator |
| filters and dyes of the Optics page | notes, comments, `TODO.md`, stimulation scripts, imported spectra |
| with all setups: your device list and file formats in `lab.yaml` | everything else in lab-config, its admins and keys, user profiles |

> **Look through the free texts**, such as the name of an LED: they are shared. What a user changed only in a profile is not in the file.

## Import the file

1. Press *Share setups*, then *Import setups from another lab*.
2. Give each setup a name and a room, or untick it.
3. Read *To enter here*. It lists what only your lab knows: names of the computers, folders, COM ports, serial numbers, and what has to be measured at your devices.

Each becomes a new setup, with simulated devices. None that is there is changed, and nothing goes into lab-config unless you tick the box for the device list.

**Before your hardware is used**, enter your own ports in *Change setup* and confirm the wiring there, as for [every new setup](new-setup.md#use-the-real-devices). `TODO.md` in the folder of the setup lists what is missing. Computer names, folders and serial numbers go into your [private settings](lab-config.md).

## Without a file

Your lab has the hardware of a setup that is in the list already, for example [one that came with pyRIS](setups-and-devices.md)?

1. Choose it, press *Share setups*, then *Use this setup for your lab*.
2. Go on as after an import, with *To enter here*.

You get a setup of your own with the same devices and wiring. The setup it came from stays as it is.

## Good to know

- A limit in the file counts only if it is stricter than that of a new setup.
- A setup with several units (A to D) is changed by hand in its `rig.yaml`.
- Both labs need a pyRIS that has this function. Settings or devices that the pyRIS there does not know are left out, and the window says which.
- A new group of settings in a later pyRIS stays out of the file until pyRIS says that it may be shared.
