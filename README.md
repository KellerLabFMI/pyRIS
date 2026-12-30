<div align="center">

<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/logo/pyris-dark-background.svg">
    <img src="docs/logo/pyris-light-background.svg" alt="pyRIS" width="377">
  </picture>
</h1>

One program to record and control neural activity, structure and behaviour:<br>
multi-photon (activity, structure, uncaging, FLIM), miniscope, widefield, fibre photometry,<br>
and ephys from patch clamp, tetrodes, optrodes and Neuropixels to mouse EEG and human EEG.

[![Tests of the last night](https://raw.githubusercontent.com/KellerLabFMI/pyRIS/coverage/tests.svg)](https://github.com/KellerLabFMI/pyRIS/tree/coverage#night-by-night)
[![Test coverage](https://raw.githubusercontent.com/KellerLabFMI/pyRIS/coverage/coverage.svg)](https://github.com/KellerLabFMI/pyRIS/tree/coverage)
[![license: GPL-3.0](docs/badges/license.svg)](LICENSE)
[![python: 3.12](docs/badges/python.svg)](#try-it)
[![platform: Windows | Linux (simulated devices)](docs/badges/platform.svg)](docs/installing.md)
[![documentation: read](docs/badges/documentation.svg)](#read-more)

[![NWB: reads and writes](docs/badges/nwb.svg)](docs/nwb.md)
[![ephys: Open Ephys format](docs/badges/ephys.svg)](docs/ephys.md#files)
[![Bonsai: live exchange](docs/badges/bonsai.svg)](docs/bonsai.md)
[![opens images: Bruker | CZI | ND2 | OIF | TIFF](docs/badges/images.svg)](docs/data-viewer.md#files-that-it-opens)
[![opens ephys: SpikeGLX | Open Ephys | Intan | Axon](docs/badges/opens_ephys.svg)](docs/data-viewer.md#ephys)
[![opens FLIM: PTU | SDT | FLIM](docs/badges/flim.svg)](docs/flim.md#lifetimes-in-the-data-viewer)
[![opens human recordings: NIfTI | EDF | BrainVision](docs/badges/human.svg)](docs/human-recordings.md#files)

</div>

> **State:** everything works with simulated devices, so you can try all of it on any PC. **Nothing has run on a real setup yet.** "Tests passing" means tested without hardware.

pyRIS is made for laboratories that record from the brain, with the setups they have or with new ones. One window for all of it, on one computer or on several together, and all files of a recording under one number.

**[Getting started](docs/getting-started.md)** · **[Documentation](docs/README.md)** · **[Which devices?](docs/devices.md)** · **[Your own setup](docs/new-setup.md)**

## What it does

| | |
|---|---|
| **Imaging** | [two-photon](docs/two-photon.md), [three-photon](docs/three-photon.md) (new setups with two galvos, untested), [widefield](docs/widefield.md), [spinning disk and one-photon point scanning](docs/confocal.md), [miniscope](docs/miniscope.md), [fluorescence lifetimes (FLIM)](docs/flim.md) |
| **Ephys** | [patch clamp](docs/patch-clamp.md), [tetrodes, LFP and mouse EEG](docs/electrodes.md), [Neuropixels](docs/electrode-boards.md#neuropixels-probes), [human EEG](docs/human-eeg.md), [spike sorting, and light or current at events](docs/ephys-signals.md) |
| **Fibre photometry** | [many fibres](docs/fiber.md) with a camera, or [one](docs/photometry.md) with a detector |
| **Stimulation** | [uncaging and holograms](docs/two-photon-stimulation.md) with two-photon, [opto, ECT, TMS, DBS](docs/stimulation.md), [tTIS and tDCS](docs/ttis-tdcs.md), started by a plan or by [any recorded trace](docs/triggers.md) |
| **Behaviour** | [camera](docs/behaviour-camera.md) with [live tracking](docs/body-tracking.md), [running](docs/vr-controller.md), [virtual reality](docs/virtual-reality.md), [sound and air puffs](docs/sensory-stimuli.md), [training with licks](docs/training.md) |
| **Looking at data** | [data viewer](docs/data-viewer.md) for pyRIS, other microscopes, ephys and photometry programs, TIFF and NWB: ROIs, ΔF/F, spikes, responses. [z series in 3D](docs/z-series.md), [human fMRI, EEG and behaviour recordings](docs/human-recordings.md), [animal behaviour recordings](docs/behaviour-camera.md) |
| **Networks** | [short labelling games](docs/quests.md) that teach networks to find spines, cells and body parts, and [quests of your own](docs/own-quests.md) |

**Recording comes first:** display and analysis give way, so that they never cost a frame or delay a signal.

**Data in [Neurodata Without Borders](docs/nwb.md) (NWB),** the open standard of neuroscience: images, signals and settings of a recording in one file that other programs open and archives such as [DANDI](https://dandiarchive.org) take, so your data never depend on pyRIS. New setups use it from the start.

**Works with [Bonsai](docs/bonsai.md):** your [Bonsai](https://bonsai-rx.org) workflow gets live traces and the start and end of each recording, and what it sends back is recorded and can start a stimulation, a puff or water that you have armed. In Bonsai it needs only the package Bonsai.Osc.

## Try it

You need [git](https://git-scm.com) and [uv](https://docs.astral.sh/uv/), and no hardware.

```
git clone https://github.com/KellerLabFMI/pyRIS
cd pyRIS
uv sync
uv run pyris
```

The program asks who you are and which setup to open. To go straight to one: `uv run pyris --rig rig2-2p --simulate`. [Getting started](docs/getting-started.md) leads you from here to a first recording.

Only want to look at recordings? Press [Data viewer](docs/data-viewer.md) in the start window.

## Use it on your setup

1. **Install** the drivers of your devices, and pyRIS with what the setup needs. Put all names into one command, because each `uv sync` removes the parts that it does not name:

   ```
   uv sync --extra camera-pco --extra behaviour-camera
   ```

   On Windows there is also [an installer](docs/installer.md), from the first release on. It needs neither git nor uv.

   The names are in the list below. The drivers, and what else each device needs, are in [Installing](docs/installing.md).
2. **Make the setup:** double-click `pyRIS.bat` in its folder (it also [keeps pyRIS up to date](docs/installing.md#start-with-a-double-click)) or type `uv run pyris`, then press *New setup*. Choose what it records and its devices, and enter the lines you know ([how](docs/new-setup.md)).
3. **Keep private things private:** *Choose lab-config* in the start window makes a folder for names of computers and network folders ([why](docs/lab-config.md)). The Keller lab has its own, [lab-config](https://github.com/KellerLabFMI/lab-config).
4. **Check it.** A setup runs with simulated devices until somebody has checked its wiring and said so. Try every light, laser and stage by itself, at low power and small steps, before the first recording ([checklist](docs/new-setup.md#the-first-time-with-each-device)).

<details>
<summary><b>The names after <code>uv sync --extra</code></b></summary>

A device is called after its kind and its maker, a function after what it does.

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
| Optical USB mouse as a running sensor | `uv sync --extra ball-mouse` | running, for the VR controller |

| Function | Command | What is in it |
|---|---|---|
| Behaviour camera | `uv sync --extra behaviour-camera` | writing videos, live tracking of body parts and the pupil, cameras of Basler, FLIR and Allied Vision |
| Virtual reality | `uv sync --extra vr-screen` | drawing the scene on a projector or on displays |
| Files of other recording programs | `uv sync --extra other-file-formats` | Intan, Axon, Blackrock, Neuralynx, Plexon, Spike2, TDT, OME-Zarr, Olympus `.oir`, DICOM and Lab Streaming Layer in the [Data viewer](docs/data-viewer.md#files-that-it-opens). Others, as SpikeGLX and Open Ephys, need no package |
| Human recordings | `uv sync --extra human-fmri-eeg` | fMRI, EEG and DeepLabCut files in the [Data viewer](docs/human-recordings.md), with the brain in 3D |
| Human EEG | `uv sync --extra human-eeg` | amplifiers of OpenBCI, g.tec, Muse and others, and every one with a stream of the Lab Streaming Layer; events of programs for stimuli |
| Stimuli for human EEG | `uv sync --extra person-stimuli` | pictures on a flat screen or a projector, and sounds. A VR headset needs no package |
| Finding cells and spines | `uv sync --extra find-cells-spines` | networks that find cells in time series and spines in z series, in the Data viewer and in Quests |

Everything else, such as NI boards, Thorlabs cameras, stages, lasers and the Open Ephys board, needs only `uv sync`.

</details>

## Hardware

pyRIS has drivers for these devices. **None of them has been tried on a real setup yet;** pyRIS calls them [untested](docs/devices.md#untested-devices) until somebody has, and leads you through the first time.

| Kind | Devices |
|---|---|
| **Cameras** | pco.edge and pco.panda, Photometrics Prime 95B, Hamamatsu ORCA, Andor sCMOS, behaviour cameras through NI-IMAQdx |
| **Miniscopes** | UCLA Miniscope V3, V4 and MiniLFOV through their DAQ, commutators of Open Ephys and AllMotion |
| **Multi-photon** | resonant and galvo scanners, PMTs, NI FlexRIO, NI analog inputs and AlazarTech cards; lasers Coherent Chameleon and Discovery, Spectra-Physics Mai Tai and InSight, Light Conversion CRONUS-3P, others run by hand |
| **Stages** | Thorlabs MCM5000, MCM3000 and KDC101, Sutter MPC-200, Scientifica, ASI, Zaber, PI |
| **Light** | LEDs switched by TTL, Coherent OBIS and Cobolt lasers, Thorlabs power meter |
| **Ephys** | MultiClamp, Open Ephys acquisition board, XDAQ, Neuropixels (PXIe, OneBox, XDAQ), Intan controllers through RHX, Blackrock Cerebus, NeuroPort and Gemini, ONIX with headstage-64, for human EEG OpenBCI, g.tec Unicorn, Muse, BrainVision Recorder and amplifiers with the Lab Streaming Layer, micromanipulators Luigs & Neumann, Sensapex, Scientifica |
| **Signals** | NI boards for triggers, analog signals, valves and sound |

Something is missing? [Request it](docs/troubleshooting.md#ask-for-a-feature-or-a-device-or-report-an-issue) from inside pyRIS, or [add it](docs/developing.md#a-new-device). The setups that come with pyRIS are those of the [Keller lab](docs/setups-and-devices.md).

## Read more

| | |
|---|---|
| [Documentation](docs/README.md) | all pages, sorted by what you want to do |
| [Getting started](docs/getting-started.md) | to a first recording in a quarter of an hour |
| [When something goes wrong](docs/troubleshooting.md) | and how to report it. A security problem is better reported [privately](SECURITY.md) |
| [Screenshot library](https://claude.ai/artifact/5m3kWZwCQPbDZN8vHnHeM8) | pictures of every page and feature |

## Built on the work of a worldwide community

pyRIS stands on tools, formats and methods that neuroscientists around the world share openly. Among them are Bonsai, DeepLabCut, Cellpose, Suite2p, DeepD3, Kilosort, MNE-Python, Open Ephys and Neurodata Without Borders.

If one of them helped your experiment, please cite it too: [whom to cite, and for what](docs/built-on.md).

## Contributing

Read [CLAUDE.md](CLAUDE.md) and [For developers](docs/developing.md) first: the rules there hold for people and for Claude. The open issues and draft pull requests are the work plan. `uv run pytest` runs the tests; [how much of the code they run](https://github.com/KellerLabFMI/pyRIS/tree/coverage) is measured every night.

## Licence

Copyright (C) 2026 Keller Lab, FMI. All of pyRIS is free software under the GNU General Public License, version 3 only ([LICENSE](LICENSE)), without any warranty. Versions up to pull request 117 (December 2026) were published under the MIT licence. This holds for this repository only: others of the lab, also those from which files were copied (`labstyle/`), keep the licence they have.

Parts of other projects keep their own licence: in `labstyle/` the fonts Source Sans 3 and JetBrains Mono (SIL Open Font License 1.1) and the icons of Phosphor (MIT), with their licences beside them. A file with code from elsewhere names its source, copyright and licence at its top. PySide6 (LGPL v3) and the drivers of the devices are not part of this repository.
