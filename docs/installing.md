# Installing

To try pyRIS with simulated devices, [Getting started](getting-started.md) is all that you need. This page is for a computer with real hardware.

1. [Install the drivers](#what-each-device-needs) of your devices.
2. [Install pyRIS](#install-pyris) with the parts that they need.
3. [Tell pyRIS about your setup](new-setup.md).

## The computer

- **Windows** 10 or 11, or Windows Server 2016 or newer. On Linux pyRIS runs with simulated devices and as a data viewer; most makers have no driver there.
- **How strong?** It depends on the cameras. The window for a new setup tells you what it recommends for yours, and so does [this table](new-setup.md#which-computer).
- You do not need to install Python. uv brings the right one (3.12).

## Install pyRIS

This is the way with git and uv, on a command line. Windows also has [an installer](installer.md), which needs neither. It is offered with the first release.

```
git clone https://github.com/KellerLabFMI/pyRIS
cd pyRIS
uv sync --extra camera-pco --extra behaviour-camera
```

What stands after `--extra` is a part of pyRIS that only some setups need. Look yours up in the two tables below.

> **Name all parts in one command.** Each `uv sync` removes the parts that it does not name.

The packages come from PyPI. pyRIS does not use conda.

**To update:** `git pull`, then the same `uv sync` again. Or let `pyRIS.bat` do it:

### Start with a double-click

On Windows, double-click `pyRIS.bat` in the folder of pyRIS. It brings pyRIS up to date, with the parts that this computer has, and the clone of [lab-config](lab-config.md) beside it. Then it starts pyRIS. The last line of the start window says which version runs.

- **An icon on the desktop:** type `pyRIS.bat --desktop-icon` once. For a certain setup: `pyRIS.bat --desktop-icon --rig rig2-2p`.
- **pyRIS always starts.** Without a network, or if the update fails, it is the installed version, and the start window says why. If the packages of the new version cannot be installed, the version before is put back.
- **Nothing is updated** while another pyRIS is open or something is recorded on this computer, if somebody has changed files of the clone, or if it is on another branch than `master`.
- **Without an update, once:** `pyRIS.bat --no-update`. For the whole lab, `update_at_start` in [lab.yaml](lab-config.md#what-goes-into-labyaml) can be `always` (usual), `ask` or `never`.

## What each device needs

A device that is not in the table, such as an NI board, a stage, or most lasers, needs only `uv sync` and what its maker asks for. Every setup with an NI board needs the NI-DAQmx driver.

### Cameras

| Device | Install pyRIS with | Also needed on the computer |
|---|---|---|
| pco.edge, pco.panda | `uv sync --extra camera-pco` (adds pco) | pco.sdk; for Camera Link also the Silicon Software (Basler) ME4 runtime |
| Photometrics Prime 95B, Prime BSI, Kinetix | `uv sync --extra camera-photometrics` (adds pyvcam) | PVCAM runtime |
| Hamamatsu ORCA | `uv sync --extra camera-hamamatsu` (adds pylablib-lightweight) | Hamamatsu's DCAM-API |
| Andor Zyla, Neo, Sona, Marana | `uv sync --extra camera-andor` (adds pylablib-lightweight) | Andor's SDK3, which comes with Solis |
| Thorlabs Kiralux, Quantalux | `uv sync` | Thorlabs' program ThorCam |
| Basler, for imaging | `uv sync --extra camera-basler` (adds harvesters) | Basler pylon, with its GenTL producer |
| FLIR, for imaging | `uv sync --extra camera-flir` (adds harvesters) | FLIR Spinnaker, with its GenTL producer |
| [Miniscope](miniscope.md) | `uv sync --extra camera-miniscope` (adds OpenCV) | nothing: Windows has the driver of the Miniscope DAQ |

### Two-photon

| Device | Install pyRIS with | Also needed on the computer |
|---|---|---|
| NI 5772 digitizer on a FlexRIO card | `uv sync --extra digitizer-ni-flexrio` (adds nifpga) | NI R Series / FlexRIO driver (NI-RIO) |
| PMTs at an NI board | `uv sync` | |
| [AlazarTech digitizer](other-boards.md#alazartech), two-photon and [three-photon](three-photon.md) | `uv sync` | the maker's driver |

### Electrophysiology

| Device | Install pyRIS with | Also needed on the computer |
|---|---|---|
| Open Ephys acquisition board | `uv sync` | the libraries that the Open Ephys program installs |
| XDAQ, also with Neuropixels 2.0 | `uv sync --extra electrodes-xdaq` (adds pyxdaq) | the maker's driver; Thunderbolt 3 or USB4; for Neuropixels the calibration of the probe |
| Neuropixels at a PXIe basestation or OneBox | `uv sync` | [Open Ephys with its plugin *Neuropixels PXI*, and the calibration of the probe](electrode-boards.md#neuropixels-probes) |
| [Intan controller](electrode-boards.md#intan-through-rhx) | `uv sync` | Intan's program RHX |
| [Blackrock Cerebus, NeuroPort, Gemini](electrode-boards.md#blackrock) | `uv sync --extra electrodes-blackrock` (adds pycbsdk) | a network card with the address that Blackrock gives |
| [ONIX with a headstage-64](electrode-boards.md#onix) | `uv sync` | the driver of its PCI Express card, liboni |
| [SpikeGadgets Main Control Unit](electrode-boards.md#spikegadgets) | `uv sync` | a network card of its own, or for USB the D2XX driver of FTDI |
| Sensapex uMp-3, uMp-4 | `uv sync --extra manipulator-sensapex` (adds the maker's library) | a network cable to its control unit |
| Luigs & Neumann with SM-5 or SM-10 | `uv sync` | its control box at a serial port |
| Scientifica PatchStar, MicroStar, IVM | `uv sync` | its Motion Card at a COM port; LinLab closed |
| [Human EEG amplifiers](human-eeg.md) | `uv sync --extra human-eeg` (adds brainflow and pylsl) | the program or driver of the amplifier |

### Signals, valves, running

| Device | Install pyRIS with | Also needed on the computer |
|---|---|---|
| [Harp Behavior board](harp.md) | `uv sync --extra behaviour-board-harp` (adds harp-serial and harp-behavior) | |
| [Arduino, Teensy, Pico, ESP32](microcontrollers.md) | `uv sync --extra behaviour-board-harp` (the same protocol) | the firmware of pyRIS on the board |
| [LabJack](other-boards.md#labjack) | `uv sync --extra analog-in-labjack` (adds labjack-ljm) | the maker's LJM library |
| [Measurement Computing](other-boards.md#measurement-computing) | `uv sync --extra analog-in-mcc` (adds mcculw or uldaq) | InstaCal with the Universal Library, or libuldaq |
| [Bpod](other-boards.md#bpod) | `uv sync` | its firmware 22 or 23 |
| [CED Power1401, Micro1401](other-boards.md#ced-1401) | `uv sync` | the software of CED |
| Optical USB mouse as a running sensor | `uv sync --extra ball-mouse` (adds pyvisa) | NI-VISA, and the driver for this mouse |

## What some functions need

| Function | Install pyRIS with | What it adds |
|---|---|---|
| [Behaviour camera](behaviour-camera.md) with live tracking | `uv sync --extra behaviour-camera` (adds PyAV, ONNX Runtime and Harvesters) | writing videos, following body parts and the pupil, cameras of [Basler, FLIR and Allied Vision](behaviour-camera.md#basler-flir-and-allied-vision). Other cameras need NI-IMAQdx (NI Vision Acquisition Software) |
| [Virtual reality](virtual-reality.md) | `uv sync --extra vr-screen` (adds GLFW and ModernGL) | drawing on a projector or displays; also a light modulator (SLM) that is a screen of the computer |
| [Finding cells](cells.md) and [spines](z-series.md#spine3d) | `uv sync --extra find-cells-spines` (adds ONNX Runtime) | the networks in the Data viewer and in Quests |
| [Files of other recording programs](data-viewer.md#files-that-it-opens) | `uv sync --extra other-file-formats` (adds Neo, sonpy, zarr, oirfile, pydicom and pyxdf) | Intan, Axon, Blackrock, Neuralynx, Plexon, Spike2, TDT, OME-Zarr, Olympus `.oir`, DICOM and Lab Streaming Layer in the Data viewer |
| [Human recordings](human-recordings.md) | `uv sync --extra human-fmri-eeg` (adds nibabel, MNE-Python, PyAV and ONNX Runtime) | fMRI, EEG and DeepLabCut files in the Data viewer, with the brain in 3D |
| [Stimuli for human EEG](human-eeg.md#show-pictures-give-sounds) | `uv sync --extra person-stimuli` (adds GLFW, ModernGL and sounddevice) | pictures on a flat screen or projector, and sounds. A VR headset needs no package |

## Start it

```
uv run pyris                               # asks for user and setup
uv run pyris --rig rig2-wf-1c --simulate   # a certain setup, without hardware
uv run pyris --rig rig2-2p --profile Anna  # a certain setup and profile
uv run pyris --debug                       # shows every action on the command line too
```

Once your [private settings](lab-config.md) name the computer, pyRIS knows which setup it is and selects it by itself.

If it does not start or a device does not answer, see [When something goes wrong](troubleshooting.md).
