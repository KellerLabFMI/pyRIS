<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/logo/pyris-dark-background.svg">
    <img src="docs/logo/pyris-light-background.svg" alt="pyRIS" width="355">
  </picture>
</h1>

Acquisition and control software across all lab setups: two-photon, widefield, ePhys, fibre photometry and everything else.

One program for all of them. It recognises the setup it runs on and the hardware that is there.

> **State:** two-photon and widefield imaging, the auxiliary recorder, the VR controller, patch clamp and EEG work with simulated devices.
> Nothing has run on a real setup yet. Fibre photometry, electrodes and EEG are not written yet.

## Try it

You need [uv](https://docs.astral.sh/uv/). No hardware is needed: any PC can run every finished setup with simulated devices.

```
uv sync
uv run pyris
```

The program asks which setup to open. To go straight to one: `uv run pyris --rig rig2-2p --simulate`.

## On the PC of a setup

1. Install the drivers of the devices: NI-DAQmx on every setup, and those of the cameras
   ([list](docs/setups-and-devices.md#installing-and-starting)).
2. Install pyRIS with what the setup needs:

   | Setup | Command |
   |---|---|
   | pco cameras | `uv sync --extra hardware` |
   | Photometrics camera | `uv sync --extra photometrics` |
   | two-photon | `uv sync --extra twophoton` |

3. Clone the lab's private settings, [lab-config](https://github.com/KellerLabFMI/lab-config), beside the pyRIS folder.
   Without them only simulated devices are used.
4. Start it with `uv run pyris`.

Until the wiring of a setup has been checked (`ready: true` in its `rig.yaml`), it runs with simulated devices only.

If something goes wrong, send the newest file in `logs/` along.

## Setups

| Setup | What it is | To do |
|---|---|---|
| rig1-wf-2c | widefield, two cameras | [list](rigs/rig1-wf-2c/TODO.md) |
| rig1-wf-optostim | widefield with opto stimulation | [list](rigs/rig1-wf-optostim/TODO.md) |
| rig1-wf-1c-4x | four widefield setups on one PC | [list](rigs/rig1-wf-1c-4x/TODO.md) |
| rig2-wf-1c | widefield, one camera | [list](rigs/rig2-wf-1c/TODO.md) |
| rig8-wf-2c | widefield, two channels on one camera (planned) | [list](rigs/rig8-wf-2c/TODO.md) |
| rig2-2p | two-photon | [list](rigs/rig2-2p/TODO.md) |
| rig4-2p | two-photon | [list](rigs/rig4-2p/TODO.md) |
| rig4-aux | auxiliary recorder beside rig4-2p | [list](rigs/rig4-aux/TODO.md) |
| rig4-vrcontrol | VR controller beside rig4-2p | [list](rigs/rig4-vrcontrol/TODO.md) |
| rig4-ephys | patch clamp with closed loop beside rig4-2p | [list](rigs/rig4-ephys/TODO.md) |
| rig2-eeg | EEG beside rig2-wf-1c | [list](rigs/rig2-eeg/TODO.md) |
| xdaq-lfp | electrodes with an XDAQ, on any rig | [list](rigs/xdaq-lfp/TODO.md) |
| rig8-fiber | fibre photometry (not written yet) | [list](rigs/rig8-fiber/TODO.md) |

## Read more

| Page | What is in it |
|---|---|
| [Two-photon](docs/two-photon.md) | the two-photon window: scanning, stage, saved locations, opto stimulation, laser power, PSF |
| [Stimulation](docs/stimulation.md) | the Stim page: opto, ECT, TMS, DBS and transcranial stimulation, and which computer gives the pulses |
| [Widefield](docs/widefield.md) | the widefield window: imaging modes, opto stimulation, optics, several setups in one window |
| [The window](docs/window.md) | what both share: contrast, profiles, playback, settings, detached windows |
| [Auxiliary recorder and VR controller](docs/auxiliary-and-vr.md) | the two programs that run beside the imaging |
| [ePhys](docs/ephys.md) | patch clamp, EEG and other electrodes, detection of events, spike sorting, closed loop |
| [Files](docs/files.md) | every output file, compression, stack IDs |
| [Setups and devices](docs/setups-and-devices.md) | hardware of each setup, private settings, how to add or swap a device |
| [Specification](docs/specification.md) | design and the reasons for it |
| [Screenshot library](https://claude.ai/artifact/5m3kWZwCQPbDZN8vHnHeM8) | pictures of every page and feature |

## Contributing

Read [CLAUDE.md](CLAUDE.md) first: the rules there hold for people and for Claude. The open issues and draft pull requests are the
work plan. `uv run pytest` runs the tests.

## Licence

Copyright (C) 2026 Keller Lab, FMI. pyRIS is free software: all of it, every file in this repository, is distributed under the GNU General
Public License, version 3 or later ([LICENSE](LICENSE)), without any warranty. What keeps its own licence within it:

- **Code from before:** everything that was in `master` until pull request 117 (December 2026) was published under the MIT licence and stays under
  it ([LICENSES/MIT.txt](LICENSES/MIT.txt)). Those versions can still be taken and used under the MIT licence; what came later cannot.
- **Parts of other projects:** the fonts Source Sans 3 and JetBrains Mono (SIL Open Font License 1.1) and the icons of Phosphor (MIT) in
  `labstyle/`, with their licences beside them. A file with code from elsewhere names its source, copyright and licence at its top.

PySide6 (LGPL v3) and the drivers of the devices are not part of this repository.
