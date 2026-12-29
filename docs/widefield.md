# Widefield

One or more cameras on a microscope, lights that switch with the frames, and an optional laser for stimulation. A board gives every trigger, so each frame is known to belong to its light.

![Imaging while recording](screenshots/acquire_rec.png)

New here? [Getting started](getting-started.md) shows the first recording. What all windows have in common, such as contrast and profiles, is in [The window](window.md).

| I want to | |
|---|---|
| set up a recording | [Imaging](#imaging) |
| record two or more channels | [Which mode?](#which-mode) |
| see cortical areas on the image | [Brain areas](brain-areas.md) |
| stimulate with a laser | [Opto stimulation](#opto-stimulation) |
| check filters and crosstalk | [Optics](optics.md) |
| know if my disk is fast enough | [Disk speed](#disk-speed) |
| use another camera or light | [Change the hardware](#change-the-hardware) |
| run several microscopes on one computer | [Several setups in one window](#several-setups-in-one-window) |

## Imaging

Four panels on the left:

| Panel | What you set |
|---|---|
| **Imaging timing** | exposure, frame rate, binning (1x1, 2x2, 4x4) and the [mode](#which-mode). The diagram shows the timing to scale. Fix either the exposure or the frame rate; pyRIS sets the other one to its highest value |
| **Channels** | one camera for each channel, a single channel, or one camera whose LEDs alternate from frame to frame (*LEDs multiplexed*) |
| **Recording region** | drag it on the live image. A smaller region is faster and saves space. *Brain areas* opens [its window](brain-areas.md) |
| **Recording** | duration, save folder, and whether the live view goes on while recording |

- **Live** uses the real timing, so what you see is what a recording gives.
- **Snapshot** saves the images on screen as 16-bit PNG, in `snapshots` in the [folder for the details](files.md#where-they-are).
- **Register**, above the images, holds them still while the animal moves. [Only on the screen](two-photon.md#hold-the-images-still); files, traces and brain areas use the images as they come. An image with opto targets is not registered, because the laser goes to places on the sensor.
- **The strip below** shows the mean brightness of each channel over the last minute, and [stimulation](stimulation.md) below it.
- **A channel without its [tick](window.md#choose-what-is-saved)** keeps its camera and light running, so the frame rate stays the same. For more speed choose *Single channel* under *Channels*.

## Which mode?

| You have | Choose | Why |
|---|---|---|
| one channel | **Simultaneous**, LED on continuously | the other modes only cost frame rate |
| two channels | **Minimal crosstalk** | least light on the sample for the same signal, and all rows see the same moment |
| two channels and stray light, for example from screens | **Sequential** | the camera collects for a shorter time, so less background. The sample gets about 70 % more light |
| two channels, and you need more speed | **Simultaneous** | only if a control with one LED at a time shows that the other channel stays dark |

```mermaid
gantt
    title Minimal crosstalk, two cameras (times are an example)
    dateFormat x
    axisFormat %L ms
    section Camera 0
    open           :c0, 0, 14
    section Light 0
    on             :active, l0, 5, 14
    section Camera 1
    open           :c1, 15, 29
    section Light 1
    on             :active, l1, 20, 29
```

### The modes in detail

A rolling-shutter camera starts its rows one after the other. A pco.edge 4.2 needs about 5.4 ms for 1108 rows and 10 ms for the full chip. All rows are open together only for the exposure less this **readout time**. That is why a lower region is not only faster but also gives more light.

| | What happens | "Exposure" is | Example: 9 ms, region 1200 x 1108 |
|---|---|---|---|
| **Simultaneous** | all cameras and lights together | the time that the camera is open | the fastest |
| **Minimal crosstalk** | the cameras alternate; each light is on only while *all* rows of its camera are open | the time that the light is on | 32.4 Hz for each channel; light on for 9 ms |
| **Sequential** | the light goes on, its camera opens, and the light goes off when the last row has finished | the time that the camera is open | 32.4 Hz for each channel; light on for 15.4 ms |

- In the two alternating modes a guard time (1 ms at first) lies between one light and the next camera.
- One cycle lasts 2 x (exposure + readout + guard).
- With *Minimal crosstalk*, the camera is open longer than the light by its readout time. pyRIS sets this by itself. The full frame needs an exposure longer than 10 ms.
- With *Sequential*, the light has to be steady while it is on.
- With one camera for two channels there is one file for each channel, and a warning about the emission filter that they share.

### Three or more cameras

Several cameras on one optical path, each with its own light and its own file, all with one stack ID. Choose how many when you make or change the setup: up to eight cameras and eight lights there, more in `rig.yaml`. Tried with simulated cameras only.

| Mode | Frame rate of each of three channels, full frame of a pco.edge 4.2, 9 ms |
|---|---|
| Simultaneous: only the filters separate the channels | 99.8 Hz |
| Minimal crosstalk or Sequential: one camera after the other | 16.7 Hz |

<details>
<summary>What to know</summary>

- **All cameras are the same model,** because the timing is computed for one sensor. Their serial numbers say which one sees which channel.
- **Lines:** a trigger for each camera and a TTL line for each light, all on port0 of one board.
- **Lost frames:** the board checks the exposure output of as many cameras as it has counters, four on an X Series board such as the PCIe-6363. More cameras can record, without this check.
- **Disk and memory:** each camera adds its full data rate. *Own folder for each camera* divides them over several drives.
- **Optics:** enter the splitters of each camera in the order in which the light meets them. Until then the crosstalk that pyRIS computes means nothing.
- Cameras that run at their own rate cannot record together, because the lights can follow only one of them.

</details>

## Opto stimulation

On the page **Stimulation**, module *Opto*, together with [all other stimulation](stimulation.md).

1. **Calibrate once.** The page *Calibration*, with a fluorescent slide, finds which voltages of the galvos hit which pixel. It also lines up two cameras.
2. **Targets.** Draw points, circles or rectangles on the camera image. The image is a live frame, or the maximum or mean of the last seconds; *Hold* keeps it while you draw.
3. **Aim.** A click on the image points the galvos there. A test pulse on a target shows whether the light arrives.
4. **Sequence.** Plan times, targets, pulses, power and repeats. The generator makes sequential or random blocks.
5. Record.

Leave the module out to record without laser pulses. Every pulse is saved in [`_stim.csv`](files.md#what-happened-during-the-recording).

## Lost frames

The board counts the exposure outputs of the cameras, so every frame is matched to the trigger that started it. If a trigger was ignored or a frame got lost, a marked blank frame takes its place. All other frames keep their time, and alternating channels never swap. pyRIS also checks the cameras' own frame counters. See [Lost frames](files.md#lost-frames).

## Disk speed

| Recording | Data |
|---|---|
| two full-frame cameras (2048 x 2048) at 100 Hz | 1.67 GB/s |
| 1200 x 1108 at 100 Hz | 0.53 GB/s |
| *what a good NVMe drive takes for as long as you like (measured with 20 GB files)* | *1.0 GB/s* |

What the drive cannot take at once waits in memory and is written after the end ("Writing to disk"). For a short recording that is fine. In a long one the memory fills up, and pyRIS warns before you start. Enter the speed of your drive in *Settings, Storage, Speed of one drive*.

A [compressed copy](files.md#compression) is made in the background and never slows a recording.

## The cameras

### Modes of the camera

*Settings, Cameras, Modes of the camera* offers what the maker allows, as far as its documents say what it does. The first of each list is the usual one. A choice counts after a restart and is written into the `.wii` file (`Camera_modes`).

> **Stay with the usual modes** unless you have a reason. No other mode was tried with a real camera yet.

<details>
<summary>What can be chosen for which camera</summary>

| Camera | Modes |
|---|---|
| pco.edge 4.2 | fast or slow scan; correction of hot pixels |
| pco.edge 5.5 | rolling shutter, global shutter or global reset, each with its speeds; correction of hot pixels |
| pco.panda 4.2 | one mode only |
| pco.edge 4.2 bi | correction of hot pixels |
| Hamamatsu ORCA-Flash4.0 V2, V3, LT, Fusion, Fusion BT, Quest, Quest 2 | speed of the scan; rolling shutter or global reset; correction of defective pixels; numbers of photons (Quest) |
| Andor Zyla 4.2 and 5.5, Neo 5.5, Sona and Marana 4.2B-11 and 4.2B-6 | speed; 16 bits, or 12 or 11 bits with low noise, a high well or a high speed; rolling shutter, global shutter (5.5) or global clear (Zyla 4.2); filters |
| Photometrics Prime 95B, Prime BSI (Express), Kinetix, Kinetix22 | every readout of the data sheet, with its bits and its gain |
| Thorlabs Kiralux, Quantalux | gain in dB (Kiralux); correction of hot pixels |
| Basler acA1920-155um, FLIR BFS-U3-51S5M | 12 or 8 bits; gain in dB |

Left out: overlap of exposure and readout of the Andor cameras (it needs another kind of trigger), 8 and 12 bits of the Hamamatsu cameras, light sheet modes.

</details>

<details>
<summary>What the modes mean for a recording</summary>

- **Fewer bits** are faster with some cameras (Prime 95B at 12 bits: 82 instead of 41 full frames per second). But a pixel is full with less light, and its counts cannot be compared with those of another mode.
- **Rolling shutter:** the light is on while all rows are open, so the camera has to be open longer than the light by its readout time.
- **Global shutter:** all rows start and end together, so the light can be on for the whole exposure. The exposure has to last at least as long as the readout, the next one waits for the end of the readout, and there is more noise. A small part of the light during the readout still reaches the image: see the maker's data sheet.
- **Global reset** (Andor: global clear): all rows start together but end one after the other. Every row gets the same light only if the light is on while all of them are open. pyRIS therefore refuses *Sequential* and warns about LEDs that stay on.
- **Corrections in the camera** replace pixels, so the images are no longer raw data. They are off, except for the hot pixels of the pco cameras, which stay as the camera is set.
- **pco.edge 5.5 with Camera Link:** at full speed the cable takes only 1,920 columns as raw data. With more, the camera compresses 16 to 12 bits with a small loss. pyRIS refuses that, unless you choose *all columns, compressed*.
- **A pco.edge starts anew when its shutter is changed.** Connecting then takes about 15 seconds, once.

</details>

### Cameras without a trigger input

Such a camera runs at its own rate, and its exposure output switches the lights through the board, frame by frame. Choose it in *Settings, Cameras, Frames are started by*. *Sequential* and opto stimulation are then not possible.

- **One light, on all the time?** Choose *Single channel*, the LED, and *Simultaneous* with *LEDs on continuously*. This needs no exposure output, and works with small boards such as the USB-6001.
- **The board of the Main cannot switch lights with the frames,** but that of an Aux computer can? Choose it in *Settings, LEDs are switched by*, and connect the exposure output and the LEDs to the Aux computer's board. pyRIS has to be open there, otherwise imaging does not start and says why. The Aux computer compares the light of every exposure with its channel, and the Main tells you what did not fit.

## Change the hardware

All of this needs a restart.

| Change | Where |
|---|---|
| **another camera, light or laser** | the gear button on the Imaging page. A light fills in its wavelength and name; its line stays. pyRIS says what a new device still needs. The choice is in your profile; for everybody, [change the setup](new-setup.md) |
| **no opto stimulation** | *Settings, General, Opto stimulation is on this rig* |
| **one camera less** | *Settings, Cameras, Camera 1 is on this rig* |
| **the opto line is on the auxiliary board** | *Settings, General, The opto stimulation line is on*. pyRIS then leaves the laser alone here, and the Stimulation page says where it is controlled |

[*Test outputs*](channels.md#test-outputs) on the page *Channels* switches each light and line by itself. Its [function generator](channels.md#function-generator) gives lights and triggers a square wave or pulses, and moves the galvos on a sine, triangle, square wave or ramp.

### Signals for other devices

| Signal | What it does | Setting |
|---|---|---|
| **pyRIS start trigger out** | for [other computers](several-computers.md): high during a recording, with a 10 ms drop before each new file | `board.recording_trigger_line` |
| **Acquisition active** | high while a recording runs | `board.acquisition_active_line` |

## Several setups in one window

Several microscopes on one computer, each with its own board and camera. *All setups* shows them side by side. Each also has its own page, which is the usual window with its own settings, mouse, profile and data viewer.

![Four setups](screenshots/four_setups.png)

- **Record, Live, Stop** act on all setups that are ticked. *Record* starts all of them or none, so you hear of a missing camera before the first one runs.
- **Alone:** any setup can be started and stopped on its own page while the others run.
- **There is no common clock.** They start within about a second of each other.
- **Files:** each camera has its own files and stack ID, in its own folder.
- **Below each image** are the free space on its drive and how long it lasts, and frames written, dropped and waiting. Dropped frames turn red at the first one.

### Copy settings

*Copy settings* gives the Imaging page of one setup (timing, channels, region, duration) to the other ticked ones. Save folder, subject ID, note and the other pages stay. The last copy can be undone.

If a region was copied, a box of its size appears on every image. Drag each box to its place, then press *Use these regions*. *Move regions* does this at any time.

![Moving the regions](screenshots/four_setups_move.png)
