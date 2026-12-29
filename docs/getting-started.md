# Getting started

This page takes you from nothing to a first recording that you can look at. You need about a quarter of an hour, a computer with Windows or Linux, and no hardware: every device is simulated.

```mermaid
flowchart LR
    A[Install] --> B[Choose a user<br/>and a setup] --> C[Live] --> D[Record] --> E[Data viewer]
```

## 1. Install

You need [git](https://git-scm.com) and [uv](https://docs.astral.sh/uv/), a program that fetches Python and all packages for you. Then, on the command line:

```
git clone https://github.com/KellerLabFMI/pyRIS
cd pyRIS
uv sync
```

`uv sync` puts everything into the folder `.venv` inside pyRIS. Nothing else on the computer changes. To get rid of pyRIS, delete the folder.

## 2. Start

```
uv run pyris
```

![Who are you? The first question at the start](screenshots/start_user.png)

The logo opens, then a window asks **Who are you?**

1. Press *New user*. Enter a name, choose how pyRIS should look, and leave the checksum at *BLAKE3*. All of it can be changed later. *Create user* leads on to the setups.
2. Choose a room, a setup and a machine. For a first try take **Rig 2**, the two-photon setup there, and **Main**. The setups in the list are those of the lab that wrote pyRIS, and serve as examples.
3. *Simulated devices* is ticked and cannot be unticked: these setups have not been checked with real hardware yet, so pyRIS does not touch any.
   A yellow line says that private settings are missing. That is all right here; they are only needed for [real hardware](lab-config.md).
4. Press *Open*.

> **Shortcut:** `uv run pyris --rig rig2-2p --simulate` opens the same setup directly. Other names to try are `rig2-wf-1c` (widefield with one camera), `rig8-fiber` (fibre photometry) and `rig4-ephys` (patch clamp).

A checklist shows that every device has answered and that every light and laser is off. It closes by itself.

## 3. Look

You are now on the page **Imaging**.

![The two-photon window during a recording](screenshots/twophoton_acquire.png)

1. In the panel *Laser and detectors* on the left, press *Shutter closed* to open it, press *PMT 1* to switch on all PMTs whose channels are recorded, and set the laser power to 15 %. The buttons turn green.
2. Press **Live** at the top. Simulated cells appear and flicker. Nothing is saved yet. If you see only noise, one of the things in step 1 is missing, as on a real microscope.
3. Draw a circle on a cell with the ROI buttons below the images. Its brightness over time appears underneath.

On a widefield setup there is no step 1: *Live* switches the lights itself.

## 4. Record

1. Set a short *Duration*, such as 10 s. That is about 0.7 GB.
2. Press **Record**. pyRIS notices that no subject ID was entered and asks whether to go on. For a test, go on.
3. The top bar counts the saved frames, then says *Saved*.

Every recording gets a number of its own, the **stack ID**. Its files begin with that number: `S1-T1_ch525.bin`, `S1-T1_ch525.ini` and so on. For a simulated setup they are in the folder `data` inside pyRIS, unless you choose another *Save folder*.

## 5. Look at the recording

Open the page **Data viewer** in the list on the left. Click the recording, press play, draw ROIs. ΔF/F, averages, a 3D view of z series and more are described in [Data viewer](data-viewer.md).

Closing the window ends the program. A second checklist shows that files are closed and all lights are off.

## Where to go from here

| You want to | Read |
|---|---|
| find your way around the window | [The window](window.md) |
| look at recordings that you already have, also from other microscopes | [Data viewer](data-viewer.md) |
| use pyRIS with your own hardware | [Installing](installing.md), then [Your own setup](new-setup.md) |
| know which devices it can run | [Devices](devices.md) |
| understand a word | [Words](words.md) |
| see everything | [All pages](README.md) |

If something does not work, see [When something goes wrong](troubleshooting.md).
