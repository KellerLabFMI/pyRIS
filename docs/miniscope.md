# Miniscope

One-photon imaging of a freely moving mouse with a UCLA Miniscope (V3, V4 or MiniLFOV) on a Miniscope DAQ. pyRIS sets light, gain and focus, holds the image still on the screen, shows the orientation of the head, and turns a commutator with it. A camera above the arena can follow the animal at the same time.

> **Nobody has tried it with a real miniscope, commutator or arena camera yet.** It was written from the makers' documents and programs. Go through [the first time](#the-first-time) before an experiment depends on it.

| Section | |
|---|---|
| [What you need](#what-you-need) | models, DAQ, computer |
| [The first time](#the-first-time) | checks without an animal |
| [A session](#a-session) | the usual steps |
| [Images that stand still](#images-that-stand-still), [Head orientation](#head-orientation), [Commutator](#commutator) | |
| [The animal in its arena](#the-animal-in-its-arena) | the camera above |
| [In line with other recordings](#in-line-with-other-recordings) | which clock to take |
| [Files](#files), [Corrected copy](#corrected-copy) | |

## What you need

| Part | What works |
|---|---|
| miniscope | a UCLA Miniscope, see below |
| DAQ | Miniscope DAQ, USB 3, with the makers' [firmware](https://github.com/Aharoni-Lab/Miniscope-DAQ-Cypress-firmware) or [that of Open Ephys](#firmware-of-the-daq) |
| computer | Windows. On Linux lost images and the head orientation would be wrong; pyRIS says so there |
| commutator | none, a passive one, or one with a motor: Open Ephys (coax and SPOC), or a stepper motor with a driver EZHR17EN |
| camera above the arena | any that the [behaviour camera](behaviour-camera.md) can use |
| NI board | not needed. Only for a start signal to other computers, and for stimulation |

| Model | Pixels | Images/s | Focus | Head orientation |
|---|---|---|---|---|
| V4 | 608 x 608 | 5, 10, 15, 20, 25, 30 | electric | with the sensor BNO055, or without |
| V4 with two LEDs | 608 x 608 | as the V4 | electric | yes |
| V3 | 752 x 480 | 10, 15, 20, 30, 60 | by hand | no |
| MiniLFOV (large field of view) | 1296 x 972, 2 x 2 pixels added | 15, 22 | electric | yes |
| MiniLFOV, all pixels | 2592 x 1944 | about 10 | electric | no |

1. **Install:** `uv sync --extra camera-miniscope`, for a camera above the arena also `--extra behaviour-camera`.
2. **Make a setup:** *New setup* in the start window, *Miniscope*. Choose the model, *No board* if there is none, and the commutator. A behaviour camera is added under *Also on this computer*.
3. **Close the makers' program:** only one program can have the DAQ.

<details>
<summary>More about the models</summary>

- **Two LEDs:** each has its own light, but both are on together. There is one image of both, not one of each.
- **MiniLFOV:** the names of some rates and gains in the makers' settings do not agree with the data sheet of the sensor. Those are left out. With all pixels the makers' settings say 14 images/s, but at the pixel clock given there it is about 10. A movie then has 100 MB/s.
- pyRIS counts the images all the time and says so if the rate is off by more than 5 %.
- All have 8 bits per pixel.

</details>

### Firmware of the DAQ

pyRIS sees by itself which one the DAQ has. **That of Open Ephys gives surer times and lost images.**

| | Makers | [Open Ephys](https://open-ephys.github.io/miniscope-docs/Hardware-Guide/miniscope-daq/firmware-update.html), 1.1 and later |
|---|---|---|
| Number, inputs, head orientation of an image | asked for after it came; can be those of the next image | written into the image: they belong to it |
| Lost images | certain after three more images | certain at once |
| Time of the DAQ (`daq_ms`) | no | yes, in whole ms |
| Other programs | makers' program, pomidaq, older Bonsai packages | Bonsai package 0.4 and later. Not known whether the makers' program still works |
| Models | all | Open Ephys names the V4 and the MiniCAM; whether the others work is not known |

<details>
<summary>If images come too slowly</summary>

With the makers' firmware some computers (USB controllers of version xHCI 1.2) do not reach 30 images/s, because the head orientation is asked for with every image ([report](https://github.com/open-ephys/bonsai-miniscope/issues/48)). If too few arrive, pyRIS asks only with every fourth image and says so; `q_age` tells how many images old an orientation is. Wait some seconds after the start or after a change of the frame rate, before you record.

The firmware of Open Ephys is not open source. What pyRIS knows of it comes from the code of their Bonsai package. *Media foundation* is needed with it.

</details>

## The first time

Without an animal, on a fluorescent slide:

1. *Live*. If there is no image, the window says what is missing: the DAQ, or the miniscope behind it.
2. Move *Light* from 0 to 100 %: the image gets steadily brighter, and is dark at 0. Do the same with *Focus* and *Gain*.
3. Record a minute at the frame rate you want. The number of frames, and the times in `_miniscope.csv`, should agree with it: the makers' setting for 30 images/s is nearer to 30.3.
4. Record the same slide with the makers' program and compare the brightness. The values differ a little, because that program lets Windows turn them into colours.
5. Turn the miniscope in your hand, after *Head is level now* and *Nose is down now*: *Heading* grows to the left, *Pitch* when the front goes up, *Roll* when the right side goes down.
6. With a motor: [one full turn](#commutator), before a cable hangs on an animal.
7. Pull the cable out during a recording and put it back: the images go on, and `_frames.csv` says which ones are missing.

## A session

1. *Live*, then set light, focus and gain. They can be changed while it records too, and are saved with every image.
2. Hold the head level and press *Head is level now*, once for each time that the miniscope was put on. Then tilt its nose down by 30° or more and press *Nose is down now*: once for each miniscope is enough.
3. Look whether the cable is free, press *Cable is free now*, then *Follow the head*.
4. *Record*.

> **If the cable breaks while the light is on, pyRIS cannot switch it off,** because its command goes through the same cable; it says so. The same holds if the computer stops, or if the part of pyRIS that has the camera crashes. **Unplug the miniscope then.**

## Images that stand still

For the screen only; files have the images as they came.

- **Register** holds the image in place while the brain moves. The uneven light from out of focus is left out when the movement is measured, because it misleads it ([shown with the program RTMC](https://doi.org/10.3389/fncir.2022.891825)).
- **Background** takes that light out of the picture, so that neurons stand out.

Both use the width of a neuron in pixels: *Settings, Miniscope*.

## Head orientation

The window shows heading, pitch and roll of the last minute. The sensor sits at some angle on the head: *Head is level now* takes that out, and *Nose is down now* says which way the nose points. Until then pitch and roll can be mixed up.

**Compare headings within one arena only.** Where the heading is 0 depends on the sensor, and its compass is disturbed by iron nearby.

<details>
<summary>Compared with other programs</summary>

The makers' program and the Bonsai package of Open Ephys set the sensor's axes a quarter turn apart. The quaternions of pyRIS are those of the makers' program. Values that the sensor marks as unsound are left empty.

</details>

## Commutator

*Follow the head* turns the commutator by as much as the head has turned, whole turns included. Turns below 5° are left alone (*Settings, Commutator*).

> **Try it without an animal.** Turn the miniscope by hand by one full turn to the left. The commutator has to make one full turn to the left, too.
>
> - It turns the other way: tick *Turns the other way round*.
> - It turns too far, or not far enough: *Turns of the motor for one of the cable* is wrong. The cable would twist more and more.

The panel says by how many turns the cable is twisted. That counts from *Cable is free now*: pyRIS cannot see the cable. The arrows turn it by a quarter turn.

- An Open Ephys commutator ignores the computer while somebody uses its buttons. Press *Cable is free now* after that.
- If the commutator fails, it stands still, the window says so, and the recording goes on. While it follows the head this is a [critical warning](moving-parts.md) in front of all windows, because the cable twists with every turn of the animal. No commutator tells how far it has really turned.
- A model without head orientation has no commutator that follows.

## The animal in its arena

1. Add a [behaviour camera](behaviour-camera.md) to the setup.
2. Choose *Settings, Start signal, Miniscope program on this computer*. It then records along without a wire, under the same stack ID.
3. Choose the method [*One animal in an arena from above*](body-tracking.md#one-animal-in-an-arena) for place, speed and direction of the body.

## In line with other recordings

**The best clock is the *Sync Output* of the DAQ.** It changes its level at the end of every image, and pyRIS switches it on so that the first edge belongs to the first saved image. Record it with the [auxiliary recorder](auxiliary-recorder.md) (signal *Images of the miniscope*). After a cable that came loose it begins anew.

| Other times, in `_miniscope.csv` | |
|---|---|
| `daq_ms` | the clock of the DAQ (firmware of Open Ephys). It does not depend on what the computer is doing |
| `time_s`, `clock_s` | when each image reached the computer: from the start of the camera, and on the clock that all processes of pyRIS share. Less regular than the Sync Output |

The camera above the arena starts with the image that reached the computer, so it is late by that lag.

<details>
<summary>How late is an image?</summary>

Computed from the makers' settings, not measured. In a V4 the light is collected during the whole time from one image to the next, and the image is sent to the computer after that. 608 x 608 pixels at 16.6 million pixels/s take 22 ms, a little more with the pauses between lines. So the end of the exposure is at least 22 ms before the Sync Output changes, and its middle half a frame earlier:

| Images/s | Middle of the exposure before the edge of the Sync Output |
|---|---|
| 30 | about 39 ms |
| 20 | about 47 ms |
| 10 | about 72 ms |

`time_s` and `clock_s` are later by the way through USB and Windows, which is different on each computer. pyRIS corrects none of this in the files. To measure all of it: let a board switch an LED in front of the miniscope, record its signal and the Sync Output with the auxiliary recorder, and look in which image it is seen, and how bright.

</details>

## Files

The movies are `.wid` and `.wii` as those of the [widefield](files.md), 8-bit values in 16 bits. The `.wii` has light, gain, focus and `Bits_per_pixel = 8` besides.

`_miniscope.csv`, in the folder for records, has a line for every image. The Data viewer shows it in line with the images.

| Column | What |
|---|---|
| `frame`, `camera_counter`, `daq_frame` | number in the movie from 0, of the image since the start, and in the DAQ |
| `time_s`, `clock_s`, `daq_ms` | [see above](#in-line-with-other-recordings) |
| `trigger`, `digital_in_1` | level of the trigger input of the DAQ (*Dig. In 0*), and of its second digital input (firmware of Open Ephys) |
| `qw`, `qx`, `qy`, `qz`, `sound`, `q_age` | quaternion as the sensor gave it, whether it can be trusted, and how many images ago it was read |
| `heading`, `pitch`, `roll` | degrees, with the level that was held. Heading from 0 to 360 |
| `led_percent`, `gain`, `focus` | as set when the image came. `led2_percent` too, if there are two LEDs |

## Corrected copy

In the Data viewer, *Corrected copy* writes a second movie beside the recording: each image moved into place, and the background taken out. The recording itself is only read.

- **ΔF/F of the copy is smaller than that of the neuron alone,** because the mean background is part of F.
- It corrects movement of the whole image, not bending or turning.
- **It does not find neurons.** For that, use a program for one-photon movies, such as CNMF-E or CaImAn, on the raw or the corrected movie.

`_ch525-corrected.wid` has each image moved by whole pixels, the background taken out and its mean added again, counts times 16. `_ch525-corrected.csv` says how far each image was moved.

## What it cannot do

- miniscopes without a cable (they record to a card on the animal), MiniXL (its settings are not public yet), two-photon miniscopes
- an image for each of two LEDs in turn
- start images by a trigger: the miniscope runs at its own rate
- a part of the sensor, or binning

## Please cite

The **UCLA Miniscope**: [Cai et al. 2016](https://doi.org/10.1038/nature17955) and [Aharoni et al. 2019](https://doi.org/10.1038/s41592-018-0266-x), for the MiniLFOV [Guo et al. 2023](https://doi.org/10.1126/sciadv.adg3918). More: [Built on](built-on.md).
