<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/logo/pyris-dark-background.svg">
    <img src="docs/logo/pyris-light-background.svg" alt="pyRIS" width="355">
  </picture>
</h1>

Acquisition and control software across all lab setups: two-photon, widefield, ePhys, fibre photometry and everything else.

[![Tests of the last night](https://raw.githubusercontent.com/KellerLabFMI/pyRIS/coverage/tests.svg)](https://github.com/KellerLabFMI/pyRIS/tree/coverage#night-by-night)
[![Test coverage](https://raw.githubusercontent.com/KellerLabFMI/pyRIS/coverage/coverage.svg)](https://github.com/KellerLabFMI/pyRIS/tree/coverage)
[![license: GPL-3.0](docs/badges/license.svg)](LICENSE)
[![python: 3.12](docs/badges/python.svg)](#try-it)
[![platform: Windows | Linux (simulated devices)](docs/badges/platform.svg)](docs/setups-and-devices.md#installing-and-starting)
[![NWB: opens in the data viewer](docs/badges/nwb.svg)](docs/window.md#files-of-other-microscopes-and-nwb)
[![documentation: read](docs/badges/documentation.svg)](#read-more)

One program for all of them. It recognises the setup it runs on and the hardware that is there.

> **State:** two-photon and widefield imaging, the auxiliary recorder, the VR controller, patch clamp, EEG and fiber photometry work
> with simulated devices. Nothing has run on a real setup yet.

## Try it

You need [uv](https://docs.astral.sh/uv/). No hardware is needed: any PC can run every finished setup with simulated devices.

```
uv sync
uv run pyris
```

The program asks which setup to open. To go straight to one: `uv run pyris --rig rig2-2p --simulate`.

To look at recordings in any folder, no setup is needed: press [Data viewer](docs/window.md#data-viewer-for-any-folder) in the start window.

## On the PC of a setup

1. Install the drivers of the devices: NI-DAQmx on every setup, and those of the cameras
   ([list](docs/setups-and-devices.md#installing-and-starting)).
2. Install pyRIS with what the setup needs:

   | Setup | Command |
   |---|---|
   | pco cameras | `uv sync --extra hardware` |
   | Photometrics camera | `uv sync --extra photometrics` |
   | two-photon | `uv sync --extra twophoton` |
   | behaviour camera | `uv sync --extra behaviour` |

3. Clone the lab's private settings, [lab-config](https://github.com/KellerLabFMI/lab-config), beside the pyRIS folder.
   Without them only simulated devices are used.
   Or choose one folder on the file server for all computers in the start window (*Choose lab-config*), where a lab without one can also make it.
4. Start it with `uv run pyris`.

Until the wiring of a setup has been checked (`ready: true` in its `rig.yaml`), it runs with simulated devices only.

If something goes wrong, send the newest file in `logs/` along.

## Setups

Each imaging setup is followed by its auxiliary computer (`-aux`), if it has one, and by what else belongs to it.

| Setup | What it is | To do |
|---|---|---|
| rig1-wf-2c | widefield, two cameras | [list](rigs/rig1-wf-2c/TODO.md) |
| rig1-wf-2c-aux | auxiliary computer beside rig1-wf-2c: auxiliary recorder, VR controller | [recorder](rigs/rig1-wf-2c-aux/TODO.md), [VR controller](rigs/rig1-wf-2c-aux/vrcontrol/TODO.md) |
| rig1-wf-optostim | widefield with opto stimulation, VR controller and fibre photometry on one PC | [imaging](rigs/rig1-wf-optostim/TODO.md), [VR controller](rigs/rig1-wf-optostim/vrcontrol/TODO.md), [photometry](rigs/rig1-wf-optostim/photometry/TODO.md) |
| rig1-wf-1c-4x | four widefield setups on one PC, each with a VR controller and displays | [imaging](rigs/rig1-wf-1c-4x/TODO.md), [VR controllers](rigs/rig1-wf-1c-4x/vrcontrol/TODO.md), [displays](rigs/rig1-wf-1c-4x/vr/TODO.md) |
| rig2-wf-1c | widefield, one camera, with EEG | [imaging](rigs/rig2-wf-1c/TODO.md), [EEG](rigs/rig2-wf-1c/eeg/TODO.md) |
| rig2-wf-1c-aux | auxiliary computer beside rig2-wf-1c: EEG, auxiliary recorder, VR controller | [recorder](rigs/rig2-wf-1c-aux/TODO.md), [VR controller](rigs/rig2-wf-1c-aux/vrcontrol/TODO.md) |
| rig2-2p | two-photon | [list](rigs/rig2-2p/TODO.md) |
| rig2-2p-aux | auxiliary computer beside rig2-2p: VR controller | [list](rigs/rig2-2p-aux/TODO.md) |
| rig4-2p | two-photon | [list](rigs/rig4-2p/TODO.md) |
| rig4-2p-aux | auxiliary computer beside rig4-2p: auxiliary recorder, VR controller, dome display | [recorder](rigs/rig4-2p-aux/TODO.md), [VR controller](rigs/rig4-2p-aux/vrcontrol/TODO.md), [display](rigs/rig4-2p-aux/vr/TODO.md) |
| rig4-ephys | patch clamp with closed loop beside rig4-2p, planned, not installed yet | [list](rigs/rig4-ephys/TODO.md) |
| rig8-wf-2c | widefield, two channels on one camera (planned) | [list](rigs/rig8-wf-2c/TODO.md) |
| rig8-wf-2c-aux | auxiliary computer beside rig8-wf-2c, with the XDAQ: electrodes, auxiliary recorder (planned) | [list](rigs/rig8-wf-2c-aux/TODO.md) |
| xdaq-lfp | electrodes with an XDAQ, on rig8-wf-2c-aux (planned) | [list](rigs/xdaq-lfp/TODO.md) |
| rig8-fiber | fiber photometry | [list](rigs/rig8-fiber/TODO.md) |
| behaviour-camera | camera at the eye, face or body of the mouse | [list](rigs/behaviour-camera/TODO.md) |

## Read more

| Page | What is in it |
|---|---|
| [Two-photon](docs/two-photon.md) | the two-photon window: scanning, stage, saved locations, opto stimulation, laser power, PSF |
| [Training](docs/training.md) | water and air puffs for licks: the Training page of the auxiliary recorder |
| [Stimulation](docs/stimulation.md) | the Stimulation page: opto, ECT, TMS, DBS, transcranial, tTIS and tDCS stimulation, the page Sensory stimuli with sound and air puffs, and which computer gives the pulses |
| [Triggers and behaviour events](docs/triggers.md) | start a stimulation, an air puff, water or your own event by any recorded trace, or by a script of your own |
| [Widefield](docs/widefield.md) | the widefield window: imaging modes, opto stimulation, optics, several setups in one window |
| [Fiber photometry](docs/fiber.md) | the fiber window: fibers, fiber scan, stimulation protocols |
| [The window](docs/window.md) | what all share: contrast, profiles, data viewer, settings, detached windows |
| [Auxiliary recorder and VR controller](docs/auxiliary-and-vr.md) | the two programs that run beside the imaging |
| [Fibre photometry with a detector](docs/photometry.md) | lights in turn through one fibre, one trace for each |
| [ePhys](docs/ephys.md) | patch clamp, EEG and other electrodes, detection of events, spike sorting, closed loop |
| [Behaviour camera](docs/behaviour-camera.md) | record the mouse and follow body parts live with DeepLabCut |
| [Quests](docs/quests.md) | labelling spines, cells and body parts as short games, and the networks that learn from the answers |
| [Files](docs/files.md) | every output file, compression, stack IDs |
| [Setups and devices](docs/setups-and-devices.md) | hardware of each setup, private settings, how to add or swap a device |
| [Hardware of the lab](docs/lab-hardware.md) | what the lab has, on which setup, and what pyRIS can use of it |
| [NI DAQ cards](docs/ni-cards.md) | to-do list: every NI card of the setups, its model and its limits |
| [Specification](docs/specification.md) | design and the reasons for it |
| [Screenshot library](https://claude.ai/artifact/5m3kWZwCQPbDZN8vHnHeM8) | pictures of every page and feature |

## Contributing

Read [CLAUDE.md](CLAUDE.md) first: the rules there hold for people and for Claude. The open issues and draft pull requests are the
work plan. `uv run pytest` runs the tests.
[How much of the code they run](https://github.com/KellerLabFMI/pyRIS/tree/coverage) is measured every night.

## Licence

Copyright (C) 2026 Keller Lab, FMI. All of pyRIS is free software under the GNU General Public License, version 3 only
([LICENSE](LICENSE)), without any warranty. Versions up to pull request 117 (December 2026) were published under the MIT licence.
This holds for this repository only: others of the lab, also those from which files were copied (`labstyle/`), keep the licence they have.

Parts of other projects keep their own licence: in `labstyle/` the fonts Source Sans 3 and JetBrains Mono (SIL Open Font License 1.1) and the icons
of Phosphor (MIT), with their licences beside them. A file with code from elsewhere names its source, copyright and licence at its top. PySide6
(LGPL v3) and the drivers of the devices are not part of this repository.
