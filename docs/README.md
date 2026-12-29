# pyRIS documentation

**New here?** [Getting started](getting-started.md) takes you to a first recording in a quarter of an hour, without any hardware. [Words](words.md) explains what Main, Aux, stack ID and rig mean.

> Everything works with simulated devices. Nothing has run on a real setup yet.

| I want to | Go to |
|---|---|
| record at a setup that is running | [The window](window.md), then the page for [what you record](#record) |
| look at recordings | [Data viewer](data-viewer.md) |
| use pyRIS with my own hardware | [Installing](installing.md), [Your own setup](new-setup.md) |
| know whether a device works | [Devices](devices.md) |
| use a setup of another lab, or give away mine | [Share setups](sharing-setups.md) |
| find out what a file contains | [Files](files.md) |
| keep, protect or take along my settings | [Users, profiles and themes](users.md) |
| cite what I used in a paper | [Built on](built-on.md) |
| get help | [When something goes wrong](troubleshooting.md) |

## Record

**Imaging**

| Page | |
|---|---|
| [Two-photon](two-photon.md) | from the first image to a recording: laser, detectors, layers, images that stand still, PSF |
| [Two-photon: stage and places](stage.md) | move, avoid collisions, find a place again, z series, several places |
| [Three-photon](three-photon.md) | what is different with a laser of few, strong pulses |
| [Scanning hardware](scanning.md) | resonant and galvo mirrors, MEMS miniscopes, modulators, two lasers in turn, gated PMTs |
| [Fluorescence lifetimes](flim.md) | photon timing units |
| [FRET and FRAP](fret-frap.md) | the ratio of two channels, recovery after a bleach |
| [Widefield](widefield.md) | cameras and lights, opto stimulation, several setups in one window |
| [Brain areas](brain-areas.md) | areas of the cortex on the widefield image |
| [Spinning disk and confocal](confocal.md) | disks, a scan head with one photon, volumes with a tunable lens or piezo, image splitters, pinholes |
| [Optics](optics.md) | light path, spectra, crosstalk |
| [Miniscope](miniscope.md) | a freely moving mouse, with head orientation and commutator |
| [Fiber photometry](fiber.md) | many fibers, seen by a camera |
| [Fibre photometry with a detector](photometry.md) | one fiber, lights in turn |

**Ephys**

| Page | |
|---|---|
| [Ephys](ephys.md) | the first recording, the page, files |
| [Patch clamp](patch-clamp.md) | seal, access, protocols |
| [Electrodes](electrodes.md) | tetrodes and silicon probes: signals, impedances, current through electrodes |
| [Boards for electrodes](electrode-boards.md) | Neuropixels, Open Ephys, XDAQ, SpikeGadgets, Intan, Blackrock, ONIX |
| [Micromanipulator](micromanipulator.md) | move a pipette or probe, with its depth |
| [Events, spike sorting, closed loop](ephys-signals.md) | find something in the signal, and react to it |
| [Human EEG](human-eeg.md) | amplifiers, pictures, sounds, virtual reality |

**Behaviour**

| Page | |
|---|---|
| [Auxiliary recorder](auxiliary-recorder.md) | running, licks, and every other signal beside the images |
| [Behaviour camera](behaviour-camera.md) | film the eye, the face or the body |
| [Body parts and pupil](body-tracking.md) | follow them live |
| [Train a network for body parts](train-networks.md) | with a few clicked images |
| [Training with licks](training.md) | water and air puffs in trials |

## Stimulate

| Page | |
|---|---|
| [Stimulation](stimulation.md) | opto, ECT, TMS, DBS, transcranial, photoconversion, your own pulses |
| [Two-photon: stimulation](two-photon-stimulation.md) | whole field, single spines or cells, holograms |
| [tTIS and tDCS](ttis-tdcs.md) | currents through the skull |
| [Sensory stimuli](sensory-stimuli.md) | sound, air puff |
| [Virtual reality](virtual-reality.md) | tunnels, gratings, noise |
| [VR controller](vr-controller.md) | the ball, visual flow, perturbations |
| [Triggers and behaviour events](triggers.md) | let anything that is recorded start something |

## Look at recordings

| Page | |
|---|---|
| [Data viewer](data-viewer.md) | ROIs, ΔF/F, averages, responses to stimuli, spikes, files of other microscopes |
| [z series](z-series.md) | average, sharpen, holograms, VR headset, dendrites and spines in 3D |
| [Find cells](cells.md) | ROIs that are found by themselves |
| [Human recordings](human-recordings.md) | human fMRI, EEG and behaviour videos, the brain in 3D |
| [Widefield: align cameras, place ROIs](widefield-rois.md) | several cameras over each other, a grid or other template of ROIs |
| [Quests](quests.md) | short games from which the networks learn |
| [Quests of your own](own-quests.md) | with your images, question and network |
| [Train on another computer](train-elsewhere.md) | without a graphics card in the lab |

## Files

| Page | |
|---|---|
| [Files](files.md) | every file, where it goes, stack IDs, compression |
| [NWB](nwb.md) | one file of everything, in the standard of the field |
| [Backup](backup.md) | copies on a file server, checked |

## Your own hardware

| Page | |
|---|---|
| [Installing](installing.md) | drivers and packages for each device |
| [The installer](installer.md) | pyRIS for Windows without git, uv or a command line |
| [Your own setup](new-setup.md) | make it with a few clicks, and the first time with real devices |
| [Devices](devices.md) | what is supported, what untested means, limits that protect your equipment |
| [When something does not move as told](moving-parts.md) | the critical warning, and which devices cannot notice an obstruction |
| [Channels and test outputs](channels.md) | names and lines, and each output by hand before the first experiment |
| [Several computers](several-computers.md) | connect them, and which page is where |
| [Private settings of a lab](lab-config.md) | network folders and computer names, outside of the public repository |
| [Only admins change lab-config](signed-lab-config.md) | optional: a computer uses only what an admin has signed |
| [Folders on a file server](file-server.md) | which folders and rights pyRIS needs, for your IT team |
| [Bonsai](bonsai.md) | together with a workflow |
| [Harp Behavior board](harp.md), [Microcontrollers](microcontrollers.md), [Other boards](other-boards.md) | valves, lights and inputs without an NI board |

## Change pyRIS

| Page | |
|---|---|
| [For developers](developing.md) | how it is built, rules, a new device |
| [Specification](specification.md) | design, and the reasons for it, a page for each part of the program |

## The Keller lab

| Page | |
|---|---|
| [The setups that come with pyRIS](setups-and-devices.md) | hardware and state of each |
| [Hardware of the lab](lab-hardware.md), [NI DAQ cards](ni-cards.md) | what was found at the setups, and what is still to check |
