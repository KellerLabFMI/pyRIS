<div align="center">

<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/logo/pyris-dark-background.svg">
    <img src="docs/logo/pyris-light-background.svg" alt="pyRIS" width="377">
  </picture>
</h1>

One program to record and control neural activity, structure and behaviour: two-photon, widefield, ephys, fibre photometry and more.

[![Tests of the last night](https://raw.githubusercontent.com/KellerLabFMI/pyRIS/coverage/tests.svg)](https://github.com/KellerLabFMI/pyRIS/tree/coverage#night-by-night)
[![Test coverage](https://raw.githubusercontent.com/KellerLabFMI/pyRIS/coverage/coverage.svg)](https://github.com/KellerLabFMI/pyRIS/tree/coverage)
[![license: GPL-3.0](docs/badges/license.svg)](LICENSE)
[![python: 3.12](docs/badges/python.svg)](#try-it)
[![platform: Windows | Linux (simulated devices)](docs/badges/platform.svg)](docs/setups-and-devices.md#installing-and-starting)
[![NWB: reads and writes](docs/badges/nwb.svg)](docs/files.md#nwb-files)
[![documentation: read](docs/badges/documentation.svg)](#read-more)

</div>

> **State:** everything below works with simulated devices. Nothing has run on a real setup yet. "Tests passing" means tested without hardware.

pyRIS is made for laboratories that record from the brain, with the setups they have or with new ones. It recognises the setup it runs on and the hardware
that is there, records on one computer or on several together, and keeps all files of a recording under one number.

## What it does

| Part | What pyRIS does |
|---|---|
| **Imaging** | [two-photon](docs/two-photon.md) and [widefield](docs/widefield.md), with one or more cameras |
| **Electrophysiology** | [patch clamp, EEG, electrodes and Neuropixels](docs/ephys.md), with spike sorting and closed loop |
| **Fibre photometry** | with a [camera](docs/fiber.md) for many fibres, or with a [detector](docs/photometry.md) for one |
| **Stimulation** | [opto, ECT, TMS, DBS, transcranial, tTIS and tDCS](docs/stimulation.md), started by hand, by a plan or by [any recorded trace](docs/triggers.md) |
| **Behaviour** | [camera with live tracking](docs/behaviour-camera.md) of body parts, [running and virtual reality](docs/auxiliary-and-vr.md), sound and air puffs, [training with licks](docs/training.md) |
| **Looking at data** | [data viewer](docs/window.md#data-viewer-for-any-folder) for recordings of pyRIS, [other microscopes, TIFF and NWB](docs/window.md#files-of-other-microscopes-and-nwb), [fMRI, EEG and videos of people](docs/human-recordings.md): ROIs, ΔF/F, spikes, responses to stimuli, z series in 3D |
| **Networks** | [short labelling games](docs/quests.md) that teach networks to find spines, cells and body parts, and [quests of your own](docs/quests.md#quests-of-your-own) |

Recording comes first: display and analysis give way, so that they never cost a frame or delay a signal.

## Try it

You need [uv](https://docs.astral.sh/uv/). No hardware is needed: any PC can run every finished setup with simulated devices.

```
git clone https://github.com/KellerLabFMI/pyRIS
cd pyRIS
uv sync
uv run pyris
```

The program asks which setup to open. To go straight to one: `uv run pyris --rig rig2-2p --simulate`.

To look at recordings in any folder, no setup is needed: press [Data viewer](docs/window.md#data-viewer-for-any-folder) in the start window.

## Use it on your setup

1. Install the drivers of the devices: NI-DAQmx on every setup, and those of the cameras
   ([list](docs/setups-and-devices.md#installing-and-starting)).
2. Install pyRIS with what the setup needs. Each part has a name: a device is called after its kind and its maker, a function after what it does.
   Put all of them into one command, because each `uv sync` removes the parts that it does not name:

   ```
   uv sync --extra camera-pco --extra behaviour-camera
   ```

   | Device | Command | For |
   |---|---|---|
   | pco camera | `uv sync --extra camera-pco` | pco.edge, pco.panda |
   | Photometrics camera | `uv sync --extra camera-photometrics` | Prime 95B, Prime BSI, Kinetix |
   | Hamamatsu camera | `uv sync --extra camera-hamamatsu` | ORCA |
   | Andor camera | `uv sync --extra camera-andor` | Zyla, Neo, Sona, Marana |
   | Basler camera, for imaging | `uv sync --extra camera-basler` | ace |
   | FLIR camera, for imaging | `uv sync --extra camera-flir` | Blackfly S |
   | Miniscope | `uv sync --extra camera-miniscope` | UCLA Miniscope V3, V4 and MiniLFOV at a Miniscope DAQ |
   | Two-photon digitizer | `uv sync --extra digitizer-ni-flexrio` | NI 5772 on a FlexRIO card (PXIe-7965R, PXIe-7975R) |
   | XDAQ | `uv sync --extra electrodes-xdaq` | electrodes and Neuropixels 2.0 at an XDAQ of KonteX |
   | Blackrock signal processor | `uv sync --extra electrodes-blackrock` | electrodes at a Cerebus, NeuroPort or Gemini |
   | Sensapex micromanipulator | `uv sync --extra manipulator-sensapex` | uMp-3, uMp-4 |
   | Harp Behavior board | `uv sync --extra behaviour-board-harp` | nose pokes, valves and other inputs; also Arduino, Teensy, Pico and ESP32 with the firmware of pyRIS |
   | LabJack | `uv sync --extra analog-in-labjack` | T4, T7, T8: analog inputs and valves |
   | Measurement Computing board | `uv sync --extra analog-in-mcc` | USB-1808X: analog inputs and valves |
   | Optical mouse at the ball | `uv sync --extra ball-mouse` | running, for the VR controller |

   | Function | Command | What is in it |
   |---|---|---|
   | Behaviour camera | `uv sync --extra behaviour-camera` | writing videos, live tracking of body parts and the pupil, cameras of Basler, FLIR and Allied Vision |
   | Virtual reality | `uv sync --extra vr-screen` | drawing the scene on a projector or on displays |
   | Recordings of people | `uv sync --extra human-fmri-eeg` | fMRI, EEG and DeepLabCut files in the [Data viewer](docs/human-recordings.md), with the brain in 3D |
   | EEG of people | `uv sync --extra human-eeg` | amplifiers of OpenBCI, g.tec, Muse and others, and every one with a stream of the Lab Streaming Layer; events of programs for stimuli |
   | Stimuli for a person | `uv sync --extra person-stimuli` | pictures on a flat screen or a projector, and sounds. A VR headset needs no package |
   | Files of other recording programs | `uv sync --extra other-file-formats` | Intan, Axon, Blackrock, Neuralynx, Plexon, Spike2, TDT, OME-Zarr, Olympus `.oir`, DICOM, Lab Streaming Layer in the [Data viewer](docs/window.md#files-of-other-microscopes-and-nwb). Others, as SpikeGLX and Open Ephys, need no package |
   | Finding cells and spines | `uv sync --extra find-cells-spines` | networks that find cells in time series and spines in z series, in the Data viewer and in Quests |

   Everything else, such as NI boards, Thorlabs cameras, stages, lasers and the Open Ephys board, needs only `uv sync`. What the computer needs besides:
   [Installing and starting](docs/setups-and-devices.md#installing-and-starting).

3. Start it with a double-click on `pyRIS.bat` in its folder, which also [keeps it up to date](docs/setups-and-devices.md#installing-and-starting), or with `uv run pyris`. For a setup that is not in the list, press *New setup*: choose what it records and its devices, and enter the lines you know
   ([how](docs/setups-and-devices.md#adding-a-setup)).
4. Choose the folder for what belongs to your lab alone, such as names of computers and network folders: *Choose lab-config* in the start window
   makes one from a template ([private settings](docs/setups-and-devices.md#private-settings)). The Keller lab has its own,
   [lab-config](https://github.com/KellerLabFMI/lab-config). Without one, the setups in this repository use only simulated devices.

A setup runs with simulated devices until somebody has checked its wiring and said so. Try every light, laser and stage by itself, at low power
and small steps, before the first recording.

If something goes wrong, press [*Report…*](docs/window.md#reporting-an-error). It takes private names out of the report and opens it as an issue on GitHub.
A security problem is better reported [privately](SECURITY.md).

## Hardware

pyRIS has drivers for these devices. None of them has been tried on a real setup yet; pyRIS calls them [untested](docs/setups-and-devices.md#untested-devices) until somebody has.

| Kind | Devices |
|---|---|
| **Cameras** | pco.edge and pco.panda, Photometrics Prime 95B, Hamamatsu ORCA, Andor sCMOS, behaviour cameras through NI-IMAQdx |
| **Miniscopes** | UCLA Miniscope V3, V4 and MiniLFOV through their DAQ, commutators of Open Ephys and AllMotion |
| **Two-photon** | resonant and galvo scanners, PMTs, NI FlexRIO, NI analog inputs and AlazarTech cards; lasers Coherent Chameleon and Discovery, Spectra-Physics Mai Tai and InSight, Light Conversion CRONUS-3P, others run by hand |
| **Stages** | Thorlabs MCM5000, MCM3000 and KDC101, Sutter MPC-200, Scientifica, ASI, Zaber, PI |
| **Light** | LEDs switched by TTL, Coherent OBIS and Cobolt lasers, Thorlabs power meter |
| **Electrophysiology** | MultiClamp, Open Ephys acquisition board, XDAQ, Neuropixels (PXIe, OneBox, XDAQ), Intan controllers through RHX, Blackrock Cerebus, NeuroPort and Gemini, ONIX with headstage-64, for people OpenBCI, g.tec Unicorn, Muse, BrainVision Recorder and amplifiers with the Lab Streaming Layer, micromanipulators Luigs & Neumann, Sensapex, Scientifica |
| **Signals** | NI boards for triggers, analog signals, valves and sound |

Something is missing? [Add a device](docs/setups-and-devices.md#adding-a-device), or [request it](docs/window.md#requesting-a-feature-or-reporting-an-issue) from inside pyRIS.
The setups that come with pyRIS, those of the Keller lab, are listed with their state in [Setups and devices](docs/setups-and-devices.md#the-setups).

## Read more

| Page | What is in it |
|---|---|
| [Two-photon](docs/two-photon.md) | the two-photon window: scanning, stage, saved locations, opto stimulation, laser power, PSF |
| [Three-photon imaging](docs/three-photon.md) | for new setups with two galvos: detectors read in step with the laser, limits on the energy of a pulse, lasers and boards that fit; untested |
| [Fluorescence lifetimes](docs/flim.md) | FLIM on new two-photon setups: photon timing units, cables, calibration, the window for lifetimes |
| [FRET and FRAP](docs/fret-frap.md) | for new two-photon setups: the ratio of two channels live and in recordings, its calibration; bleaching with the opto laser or the imaging beam, and the recovery |
| [Imaging laser switched with the mirrors](docs/two-photon.md#imaging-laser-switched-together-with-the-mirrors) | for new two-photon setups with a Pockels cell or AOM: two lasers in turn, stimulation with the imaging beam, gates of PMTs |
| [Many targets at once](docs/two-photon.md#many-targets-at-once-with-a-light-modulator) | for new two-photon setups with a light modulator (SLM): holographic stimulation; untested |
| [Training](docs/training.md) | water and air puffs for licks: the Training page of the auxiliary recorder |
| [Stimulation](docs/stimulation.md) | the Stimulation page: opto, ECT, TMS, DBS, transcranial, tTIS and tDCS stimulation, the page Sensory stimuli with sound and air puffs, and which computer gives the pulses |
| [Triggers and behaviour events](docs/triggers.md) | start a stimulation, an air puff, water or your own event by any recorded trace, or by a script of your own |
| [Bonsai](docs/bonsai.md) | exchange values, events and triggers with a workflow of Bonsai |
| [Harp Behavior board](docs/harp.md) | its valves, lights, tones, servo motors, inputs and camera triggers beside the auxiliary recorder; untested |
| [Microcontrollers](docs/microcontrollers.md) | Arduino, Teensy, Raspberry Pi Pico or ESP32 for valves, lights, inputs and camera triggers; untested |
| [Other boards](docs/other-boards.md) | LabJack, Measurement Computing, Bpod and CED 1401 in place of the NI board of the auxiliary recorder, AlazarTech for the detectors of a two-photon microscope; untested |
| [Widefield](docs/widefield.md) | the widefield window: imaging modes, opto stimulation, optics, several setups in one window |
| [Spinning disk and confocal](docs/confocal.md) | for new setups: disk units, a pulsed laser as the light of a camera, volumes with a tunable lens or piezo, image splitters, a scan head with one photon, with a pinhole or without one |
| [Fiber photometry](docs/fiber.md) | the fiber window: fibers, fiber scan, stimulation protocols |
| [Miniscope](docs/miniscope.md) | one-photon imaging of a freely moving mouse: head orientation, commutator, arena camera. For new setups, not tried with a real one |
| [When something does not move as told, or moves by itself](docs/moving-parts.md) | the critical warning, and which devices cannot notice an obstruction |
| [The window](docs/window.md) | what all share: contrast, profiles, data viewer, settings, detached windows, reporting an error |
| [Auxiliary recorder and VR controller](docs/auxiliary-and-vr.md) | the two programs that run beside the imaging |
| [Fibre photometry with a detector](docs/photometry.md) | lights in turn through one fibre, one trace for each |
| [Ephys](docs/ephys.md) | patch clamp, EEG and other electrodes, detection of events, spike sorting, closed loop |
| [Behaviour camera](docs/behaviour-camera.md) | record the mouse and follow body parts live with DeepLabCut |
| [Recordings of people](docs/human-recordings.md) | fMRI, EEG and DeepLabCut files in the data viewer, lined up with each other, and the brain in 3D |
| [Quests](docs/quests.md) | labelling spines, cells and body parts as short games, and the networks that learn from the answers |
| [Files](docs/files.md) | every output file, compression, stack IDs |
| [Setups and devices](docs/setups-and-devices.md) | hardware and state of each setup, several computers, private settings, how to add a device or a setup |
| [Signed lab-config](docs/signed-lab-config.md) | optional: only admins can change the private settings of the lab |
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
