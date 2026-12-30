# Behaviour camera

One camera or [several](#several-cameras) at the eye, the face or the body of the mouse. pyRIS records every image, and follows body parts live: those that you
[click in a still image](#click-a-body-part), or those of a network that was trained in [DeepLabCut](https://www.mackenziemathislab.org/deeplabcut).
Their values are saved beside the images. Once they have proved good enough, [the images can be left out](#which-images-are-saved).
It needs no graphics card, and is meant for the computer that has the camera, most likely that of the auxiliary recorder.

It takes the place of the LabVIEW program eye_monitor. **It has not run with a real camera yet**: eye_monitor stays in use until the
[list](../keller-lab-setups/rigs/behaviour-camera/TODO.md) is done.

![Behaviour camera while recording](screenshots/behaviour_camera.png)

What all windows share (top bar, contrast, profiles, settings) is described in [The window](window.md).

**On this page:** [Try it](#try-it) · [Beside other recordings](#beside-other-recordings) · [Several cameras](#several-cameras) · [Recording](#recording) · [Which images are saved](#which-images-are-saved) ·
[True times of the images](#true-times-of-the-images) · [Files](#files) · [In the data viewer](#in-the-data-viewer) · [Motion JPEG or uncompressed](#motion-jpeg-or-uncompressed) ·
[Live tracking](#live-tracking) · [The recording goes first](#the-recording-goes-first) · [One animal in an arena](#one-animal-in-an-arena) · [Click a body part](#click-a-body-part) · [Paws from below](#paws-seen-from-below) · [Stimulation](#stimulation) · [Pupil](#pupil) ·
[Networks that come with pyRIS](#networks-that-come-with-pyris) · [Make a network](#make-a-network) · [How fast is it?](#how-fast-is-it)

## Try it

```
uv sync --extra behaviour-camera
uv run pyris --rig behaviour-camera --simulate
```

The extra adds two libraries: one writes videos, the other runs networks. Without them pyRIS only records, uncompressed.

A mouse on a transparent floor, seen from below, comes with `simulation.view: below`.

To play one of your own recordings instead of the simulated camera, enter it in the setup's file: `simulation.file`, an `.avi` or `.eye` file.

## Beside other recordings

![The camera on the auxiliary computer](screenshots/aux_cameras.png)

The behaviour camera is a page of the auxiliary recorder and of the imaging programs too. On the auxiliary computer, *Viewer* has the image and what is tracked, *Settings* the recording and the tracking, and the page
*Devices* says which cameras the setup has (eye, face, full body), with the connection of each. Where no save folder was chosen for the camera, it saves beside the files of the recorder. Say which computer has the camera in *Settings*,
*Computers*: that of the auxiliary recorder, or that of the imaging. Only that computer has the page
([how pages and computers belong together](setups-and-devices.md#pages-and-computers)).

- It listens by itself as soon as the camera is connected, and records along with the start signal, under the stack ID of the images.
- **The start signal** comes from one of three places (*Settings*, *Start signal*):
  - *Trigger channel of the auxiliary recorder*: the recorder on the same computer has the signal already (*Shutter*), so no wire is needed. The recorder has to be
    listening; if it is not, the window says so in red, and a recording that runs goes on until the signal is known again. Picture and points come later by up to the time that
    the recorder reads at once (`analog_in.block_ms`). No image is lost by that: each is assigned by the time of the signal on the board.
  - *NI board, one digital input*: a wire of its own. It works without the recorder.
  - *Recordings of the miniscope on this computer*: only as a page of a [miniscope](miniscope.md) setup, without a wire.
- It has its own settings, its own save folder, and its own processes for camera and tracking: neither the images nor the auxiliary inputs wait for it.
- *Record by hand*, networks and clicked body parts work as in the program of its own.

A computer that has only this camera runs it as a program of its own: `uv run pyris --rig behaviour-camera`.

## Several cameras

A computer can have several behaviour cameras. All record along with the same start signal, under the same stack ID.

- **Add one:** *Add equipment* in the start window, *Behaviour camera*, *Add a second one* ([how](setups-and-devices.md#several-kinds-in-one-setup)).
- **The page** begins with *All cameras*: the picture of each with its body parts, and buttons that listen and stop with all. Behind it each camera has a tab with
  everything that is described on this page: its own camera settings, tracking, networks, clicked body parts and recording by hand.
- **The files** differ by the *Word in the names of the files* of each camera (panel *Recording*): `S1-T350000_eye.avi`, `S1-T350000_body.avi`. No two cameras can have the same
  one. If two do when pyRIS starts, the second gets a number (`eye2`), and the window says so.
- **One camera that does not answer** does not keep the others from recording.
- **The computer is shared.** *All spare* cores are divided by the number of cameras. If the images of one camera wait to be saved, picture and tracking of
  all do less; no camera leaves out an image for that. Each camera needs its share of the disk and of its USB or network connection.
- **The start signal:** take the *Trigger channel of the auxiliary recorder*, which any number of cameras can read. Whether several cameras can read the same digital input
  of an NI board at the same time has not been tried. Enter the lines of the [stimulation](#stimulation) at one camera only.
- The cameras are not synchronized with each other: each follows its own clock, and each image has its own time. Network cameras can [share one clock](#one-clock-for-cameras-and-other-devices-ptp).

## Recording

1. Press *Listen*. The camera runs, and the picture shows its newest image.
2. Start the imaging. While its start signal is high, the camera is recorded, under the stack ID of the imaging. Nothing has to be pressed here.
3. *Record by hand* records without the signal, for example images to train a network on. Such a recording gets no stack ID. If the signal
   comes meanwhile, the recording by hand ends and that of the signal begins.

A long recording by hand goes on in a new file after 5 minutes, without a gap. *Settings, Storage* has the time, and a tick box to switch it off. The
files of the start signal are as long as those of the Main computer.

- **Nothing is lost if something is slow.** The camera and the file have a process of their own. Tracking, picture and window can be slow, stop or
  crash: no image is lost by that. If [not every image is to be saved](#which-images-are-saved), one whose values cannot be had is saved itself.
- **If the window crashes,** the recording goes on until the start signal falls. Its files then keep the names that they have meanwhile (`behaviour_` with date and time), and the
  camera is free for a new start of pyRIS only after that.
- *Saved part*: draw a rectangle in the image, and only that is saved.
- The camera is used as it is set in the software of its maker or in NI MAX: size, images per second. The exposure time can be changed here, and more with a
  [GenICam camera](#cameras-of-basler-flir-and-allied-vision).
- **The images follow the clock of the camera**, as its trigger input is not used. Each has the time at which it arrived, counted from the start signal. The time
  at which it was taken needs [one more cable](#true-times-of-the-images).
- **Contrast, gamma and colour** of the picture are set at its right, with the same histogram as for all other images ([how](window.md#images-and-contrast)).
  They change the picture only, neither the files nor what the tracking gets.

## Which images are saved

*Saved are*, in the panel *Recording*:

| | Images | Values (body parts, pupil) | Per hour, 565 x 393 pixels, 30 per second |
|---|---|---|---|
| **All images** (chosen at first) | every one, as a [video or uncompressed](#motion-jpeg-or-uncompressed) | of the images for which the tracking has time | 2.5 GB, or 24 GB |
| **A few images** | as a check one every 10 s, or as often as you like, uncompressed | of every image | 0.1 GB |
| **Only the values** | none | of every image | 0.02 GB |

**What was not followed, or followed wrongly, cannot be found again later in images that were not saved.** So record both for a while first, with *All images*, and compare the
values with those that are found in the video afterwards ([command](#live-tracking)). If they are good enough, the video can be left out. *All images* stays the right choice

- with a new network, a new body part or another light, until the values were compared again,
- for recordings from which [a network is to be trained](#make-a-network),
- if a trigger needs the values soon, and the network is slower than the camera.

With *A few images* and *Only the values*, **there are the values of an image or the image itself**. The images wait in a line in the memory. The tracking takes the oldest one
first, and an image leaves the line when its values are in the file. If that takes more than 4 s, it is saved itself, in the file with the few images. So is the oldest image if
the line is full: it has room for 128, or for fewer if they are larger than 0.8 megapixels. This holds for a busy computer, for a tracking that hangs or fails, for values that
cannot be written, and if the window crashes.

- **How many were saved in place of their values** is in the log and in the `.json` (`images_instead_of_values`).
- **A tracking that is slower than the camera** keeps the line full. Then many images are saved uncompressed, and the values are known about 3 s late. The window and the log say so.
  Take a smaller network, a higher binning or a smaller part.
- **Above a *Highest rate*** an image has neither: that was chosen. Its time is saved, and how many there were is in the `.json` (`images_without_values`).
- **If nothing is followed when a recording begins**, because no network is chosen, or because it is still loading or has failed, all images of that recording are saved, in
  the *File format* that is shown then. So they are with the network `example` and a real camera.
- **If the computer is cut off**, the images that wait at that moment are lost, 4 s at most. With *All images* it is the last one.
- The place of the whisker pad counts from a reference image: the first one after the start of pyRIS or after a changed setting of the method. Its motion from one
  image to the next needs none.

## True times of the images

An image arrives some time after it was taken: after its exposure come the readout of the sensor and the transfer, and the computer may be busy. At 30 images per second this
hardly matters. At 125 per second the next image is taken before this one has arrived, so the time of arrival does not say which moment the image shows.

**The remedy is a pulse for each exposure.** Many cameras have an output for it (*exposure active* or *strobe*). It goes to a free input of the auxiliary recorder:

1. Connect the exposure output of the camera to an analog input of the recorder's board. Many of these outputs are open collectors and need a pull-up resistor; the manual of
   the camera says so. Switch the output on in the software of the camera.
2. Add the channel at the auxiliary recorder, for example with the name *BehCamExp*. The recorder has to take at least 5 samples per exposure: with an
   exposure of 1 ms, 5000 per second or more.
3. Enter this name in *Settings*, *Exposure pulses*, of the behaviour camera, and restart pyRIS. The recorder has to run on the same computer. Each camera needs a channel of its own.

Then every recording has a file `_exposures.csv` with begin and end of the exposure of each image, **on the clock of the auxiliary recorder**, counted from its start signal: the same
clock as for running, visual flow and everything else that it records. The data viewer places the images accordingly. The times of arrival stay in their file. If an
image could not be written to an `.eye` file, the images of that file stay at their arrival: it does not say which one is missing.

- **Lost images are found**, also those that the driver of the camera did not notice: their exposures are in the file without the number of an image.
- **Listen with the recorder first, then with the camera.** The first image belongs to the first pulse, and from there on they are counted. If pyRIS did not see the first pulse, it
  takes the exposure that ended last before the image arrived. That can be wrong by whole images, so the log says it, and the `.json` has `certain: false`. The data viewer then
  keeps to the times of arrival. The same holds for a camera that gives pulses even while nobody takes its images.
- The `.json` says how long the images took from the end of the exposure until they arrived (`arrival_after_ms`). The first image of a camera that throws away its first
  exposure would be matched wrongly without a notice. So **check it once** with a new camera: film an LED that the recorder sees too.
- Not tried with a real camera yet.

## Cameras of Basler, FLIR and Allied Vision

These and many other cameras speak GenICam. pyRIS reads them through the file (`.cti`, a *GenTL producer*) that comes with the free software of the maker. **Not tried with a real
camera yet**, only with a simulated one.

1. Install the software of the maker, with the GenTL producer: pylon (Basler), Spinnaker (FLIR, Teledyne) or Vimba X (Allied Vision). Look there whether the camera gives images,
   then close that program: only one at a time can have the camera.
2. In the folder of pyRIS: `uv sync --extra behaviour-camera`. Restart the computer or log in again, so that pyRIS sees `GENICAM_GENTL64_PATH`, which the installation has set.
3. Choose the camera when a new setup is made, or in *Settings*, *Camera*, and enter its serial number.

*Settings*, *GenICam camera* has the images per second, the output that is on during each exposure (for the [exposure pulses](#true-times-of-the-images)), and *Other settings*: any
setting of the camera by the name that the software of the maker shows, for example `Width=1280`, `Height=1024`, `Gain=6`. What the camera cannot do is refused, with its limits.

| Known by name | Images per second at full size |
|---|---|
| Basler ace 2 a2A1920-160umBAS | 160 |
| FLIR Chameleon3 CM3-U3-13Y3M | 149 |
| Allied Vision Manta G-158 | see its data sheet; its clock can follow the network |
| Other GenICam camera | |

**Such a camera gives each image a time stamp**, from its own clock. pyRIS saves it as it is, and works out the same moment on the clock of the computer: an image can come late but never
early, so those that came soonest show how the two clocks belong together. The times then come as evenly as the camera took the images, whatever the computer was doing. They still
lie late by the shortest way from the camera to the computer, usually some milliseconds, which only the [exposure pulses](#true-times-of-the-images) show. The data viewer takes the
exposure pulses if there are any, else the time stamps, else the times of arrival.

## One clock for cameras and other devices (PTP)

Many cameras with a network plug (GigE), not those with USB, can set their clock by the network (PTP, IEEE 1588). All devices on it then have one clock, which differs by about a microsecond
between them. Tick *Clock follows the network (PTP)* for each camera. The page says whether the camera follows, and by how much its clock differs.

- **Several cameras, one switch, Windows:** nothing else is needed. One of the cameras leads (*Master*), the others follow (*Slave*). `camera_ns` in the files of all cameras can be compared
  directly. It counts from an arbitrary moment.
- **Cameras and a recording of neurons:** the recording system has to take part in PTP too, on the same network, or something has to lead that both follow. [SpikeGadgets](https://docs.spikegadgets.com/en/latest/advanced/PrecisionTimeProtocol.html) describes this
  with Allied Vision cameras and a computer with Linux (Ubuntu) that leads, and says that there is no tested way on Windows. Windows itself can only follow a PTP clock, through its time service, and is not exact enough to lead.
- **On Windows the exposure pulse is the surer way:** the output of the camera goes to an input of the system that records the neurons. This needs no network clock, works with USB cameras
  too, and gives the exposures on the clock of the neural data.
- The `.json` has `camera_clock`: whether the clock followed the network at the end of the recording, and `start_unix_ns`: when the start signal rose, by the clock of the computer. If the
  clock was set during the recording, that is a problem in the list of recordings. So wait until the page says that the clock is followed before you record.
- **Not tried:** neither with real cameras nor with a system for neurons.

## Files

All in the save folder, for the recording with stack ID 350000. `eye` is the setting *Word in the names of the files*: `eyeR` for the right eye, as in LabVIEW, or
any other word of letters and numbers.

| File | Content |
|---|---|
| `S1-T350000_eye.avi` | every image at full size, Motion JPEG |
| `S1-T350000_eye_times.csv` | when each image was taken, in ms since the start signal rose, and which one it is in the file with the images |
| `S1-T350000_eye_points.csv` | the values of every image that was followed: x, y and likelihood of each body part, and [those of the pupil](#pupil) |
| `S1-T350000_eye_exposures.csv` | begin and end of the exposure of each image in ms, and its arrival, if the [exposure pulses](#true-times-of-the-images) are recorded |
| `S1-T350000_eye_camera.csv` | the time stamp of the camera for each image (`camera_ns`), and the same moment in ms since the start signal rose, if the camera [gives any](#cameras-of-basler-flir-and-allied-vision) |
| `S1-T350000_eye_stim.csv` | the pulses of the [stimulation](#stimulation), if there were any |
| `S1-T350000_eye.json` | camera, network, settings, lost images |

In place of the video there is

| File | Content |
|---|---|
| `S1-T350000.eye` | with *Uncompressed*: every image and its time in one file, as from eye_monitor. It has no `_times.csv` |
| `S1-T350000_few.eye` | with [*A few images*](#which-images-are-saved): these, and those that were saved in place of their values, uncompressed. With *Only the values* it is only there if there were any of the latter |

- **x and y are pixels of the camera image**, whatever part and binning the tracking used. The center of the first pixel is 0, 0.
- `image` counts all images of the recording, from 0. `saved` is the number of the image in the file with the images, from 0, and empty if it is not there. With a few images look it up in `_times.csv`:
  when the points are written, it is not known yet.
- `delay_ms` says how long after its arrival the points of an image were known.
- **`_few.eye` is no whole recording.** It has a name of its own, so that no program takes it for one: the pupil analysis of calliopy would find a pupil of size 0 in it, without an error.

In Python: `pandas.read_csv(...)` for points and times, and for the images

```python
from pyris.engine.behaviour.video import read_images
times, images = read_images("S1-T350000_eye.avi")   # or an .eye file. images[n] is one image
```

In MATLAB: `readtable("S1-T350000_eye_points.csv")`, and `v = VideoReader("S1-T350000_eye.avi"); im = read(v, n);`

## In the data viewer

The page *Data viewer* of the imaging programs shows a finished recording of this camera together with everything else of the same stack ID
([how they are lined up](ephys.md#in-line-with-the-images)):

- **The image that was on at the time in view** is beside those of the microscope, with the pupil and the body parts as they were followed during the recording.
  The small button above the image hides them. Several cameras are beside each other. If only [a few images](#which-images-are-saved) were saved, it is the last one of these,
  and the line at the image says when it was taken.
- **As traces** below the images: at first the diameter of the pupil and the place of each body part. *Signals* has the rest, for example the likelihoods.
  Points that were less likely than the setting *Likelihood* of that recording have no mark, and their trace has a gap.
- **The pulses at its inputs** are in the strip of the digital inputs (button with the wave), with "(camera)" after their names.
- **A recording of this camera alone** is in the list too, also one that was made by hand. That one has no stack ID, and its times count from its own beginning.

If another computer has the camera, enter its save folder in *Settings*, *General*, *Folders with ephys and auxiliary recordings*. To show videos the extra `behaviour-camera`
([Try it](#try-it)) has to be on the computer with the data viewer too. The images are only read while nothing is recorded there.

## Motion JPEG or uncompressed

The *File format* counts when [all images](#which-images-are-saved) are saved. Measured with the lab's recordings of the side of a mouse, 565 x 393 pixels, 30 images per second:

| Saved as | Per hour | Followed body parts move by (median, largest) | Faint whisker: error of a network (median) |
|---|---|---|---|
| Motion JPEG, finest | 5.5 GB | 0.02 to 0.04, 0.5 pixels | 0.48 pixels |
| Motion JPEG | 2.5 GB | 0.02 to 0.04, 0.35 pixels | 0.50 pixels |
| Motion JPEG, coarse | 1.1 GB | 0.07 to 0.09, 1.2 pixels | 0.75 pixels |
| Uncompressed | 24 GB | | 0.48 pixels |

- For comparison: from one image to the next, with the mouse at rest, the same body parts move by 0.06 to 0.25 pixels.
- **Faint whiskers.** The one of the table was only 2 to 3 of 255 grey values brighter than the dark background behind it. The network was trained on 284 images
  of two other recordings, and was within 3 pixels in 95 % of the images. A simple line finder is more sensitive to the compression: it found 99 % of the
  whiskers again with *finest*, 79 % with Motion JPEG and 16 % with *coarse*. So take *finest* if other programs are to find whiskers in the videos.
- **A bright pupil**, in three two-photon recordings of an eye (366 x 325 pixels, 6 to 20 times smaller files): its place moves by 0.01 to 0.13 pixels
  (median, at most 0.4), its diameter by 0.03 to 0.11 of about 60 pixels (at most 0.5). With *coarse*: 0.03 to 0.16 and 0.06 to 0.14.
- **More light makes the losses smaller.** Whiskers are seen far better in front of a bright background.
- The live tracking is not touched by this. It gets the images as they come from the camera.
- calliopy reads only `.eye` files so far. Choose *Uncompressed*, or make one of a video. The losses of the video stay in it:

```
uv run --extra behaviour-camera python -m pyris.engine.behaviour.video S1-T350000_eye.avi --to-eye
```

**Save to a disk of this computer.** If a file cannot be written any more, because the disk is full or a network folder is gone, what was saved so
far stays, the window says in red that images are being lost, and only the next recording starts a new file.

**A video can be as long as you like**: one of 4.8 GB was read to its last image, and any image in it is found at once.

**If the computer was cut off during a recording**, the video can be read up to the last image that was saved. It has no index then, so some players
do not jump in it. `--repair` in place of `--to-eye` makes a copy with an index.

## Live tracking

[Click body parts](#click-a-body-part), or choose the *Method*, for a network which one ([two come with pyRIS](#networks-that-come-with-pyris)), or both. Then *Listen*. Every body part is a mark in the picture. The plots below the picture show the **diameter
of the pupil** and the **place of every body part that is ticked** in the list beside them. A network can have up to 64 body parts, and more of them cost
hardly any time: 18 in place of 3 took 4 % longer.

| Setting | What it does |
|---|---|
| Tracked part | draw a rectangle: only there is looked. A smaller part is faster |
| Pupil | which body parts of the network lie on the edge of the pupil, see [Pupil](#pupil) |
| Binning | so many pixels in x and y become one for the tracking. Twice the binning is four times fewer pixels |
| Highest rate | images per second that are followed at most. *No limit*: every image of the camera, if the computer can. With a large network a lower rate makes the points known sooner |
| Cores | how many the network may use at a time. *All spare*: all but two, as many of them as it needs |
| Likelihood | less sure points are not drawn. They are saved all the same, with their likelihood |

**Binning and tracked part have to be those of the training**, or the body parts have another size than the network knows.

**For whiskers** take binning 1 and a small tracked part around them. 96 x 96 pixels take a quarter of the time of 256 x 256, or less.

The line below the tick box says how many images per second are followed, and how long after its arrival the points of an image are known. If one
image takes longer than the time to the next one, the network works on several at the same time, as far as there are cores to spare. If that is not
enough, images are left out, and they are saved: with *All images* it always takes the newest one, otherwise [one after the other](#which-images-are-saved). How large the marks are in the
image is set below the list of the body parts.

To follow the body parts again in the saved images, or to compare two networks on the same recording:

```
uv run --extra behaviour-camera python -m pyris.engine.behaviour.offline S1-T350000_eye.avi --model face.onnx --binning 2
```

## One animal in an arena

The method *One animal in an arena from above, without a network* is for a camera that looks down on a mouse that moves freely. It learns the empty floor by itself and takes for the animal
what differs from it, has about its size and moves. The plots show place (cm), speed (cm/s) and the direction of the body.

| Setting | What it does |
|---|---|
| The animal is | darker or brighter than the floor |
| Width of the region | cm, of the tracked part from left to right. All lengths depend on it: draw the tracked part along the walls |
| Length of the animal | cm, without the tail |
| Contrast | so many grey levels it has to differ from the floor. Less finds a faint animal, and more shadows |

- The direction is that of the long axis of the body, not of the head. Which end is the front is known once the animal has walked.
- One animal only. A hand in the arena can be taken for it.
- The camera has to look straight down: a tilted view and the bending by the lens are not corrected.
- Tried with drawn images only, not with a real mouse. After a recording: `offline ... --arena 40`, the width in cm, with `--bright` for a bright animal.

## The recording goes first

Images go from the camera to the file in a process of their own. Window and tracking only get copies, and none while images wait to be saved. The
tracking has a low priority, so other programs get a core at once when they need it.

If images still wait for more than 0.1 s, half a second long, window and tracking do less, one step after the other:

1. The picture is drawn with every second pixel, 5 times per second. The network works on one image at a time.
2. The picture is drawn with every fourth pixel, once per second. 5 images per second are followed.
3. Picture and tracking pause.

If [not all images are saved](#which-images-are-saved), only the picture does less, and the network works on one image at a time. Without values the images themselves would have
to be saved, and that is more work for the disk.

The panel *Recording* says which step it is, and the log when it changed. After 10 s without a late image it goes one step up again, and later the next time if
that was too early. Meanwhile the images wait in the memory (up to 1 GB, 90 s at 30 images per second), and none is lost. The images of the camera have 8 bits, so there is no bit
depth to save on the screen.

## Click a body part

A body part can be followed at once, without a network and without training.

1. Press **+** above the list of the body parts. A window opens with a still image; the camera and a recording go on.
2. Click the body part in the image and choose its name (snout, whiskers, eye, ears, paws, back, tail, ...), or type one. It is followed from now on.
3. Do the same in other images, in which the mouse sits differently: *Another from the camera*, or *From a recording*, of which pyRIS takes images that
   differ. It proposes the places. Drag those that are wrong, then *Save, next image*. **Three images are much better than one.**

![The window in which body parts are clicked](screenshots/behaviour_points.png)

The body part is found again by its look around the places that you clicked. Measured in three recordings of the side of a mouse on a wheel (3600 images,
565 x 393 pixels), against places read by eye:

| | Clicked in one image | Clicked in three images |
|---|---|---|
| Snout, ear, eye | | within 15 pixels in all images, 1 to 3 in the median |
| Root of the tail | in 86 % | in all, 6 pixels in the median |
| Front paw | mostly not | mostly not |

- It works for what looks the same all the time. **For paws, and whatever turns, bends or hides, train a network** with the same clicks.
- A place in the middle of an even edge (of the back, for example) slides along it. Take a place with a corner or a spot.
- Five body parts take about 5 ms for an image.

## Paws seen from below

A camera under a transparent floor or maze sees all four paws. To follow each of them:

1. **Camera and light.** A camera that takes 125 images per second or more of the part of the maze that it has to see ([such cameras](#cameras-of-basler-flir-and-allied-vision)), with infrared light from below
   and from the side, so that the floor does not mirror the lamp. A short exposure keeps the paws sharp: at 50 cm/s a paw moves by 0.5 mm in 1 ms. For larger mazes take [several cameras](#several-cameras).
2. **Times.** At this rate record the [exposure pulses](#true-times-of-the-images), or at least the time stamps of the camera.
3. **Click** the four paws, the snout and the root of the tail ([how](#click-a-body-part)) in 30 or more images: of several animals, places and directions, standing and walking. The snout and the tail
   help the network to tell left from right. **From below, left and right are exchanged:** when the mouse goes upwards in the picture, its left paws are at the right.
4. **Tick *The animal can face any direction*** in the same window, then *Send for training* ([how](#with-the-images-that-were-clicked)). In the training the images are then turned by any angle, never mirrored.
5. **Look at the points** in recordings of your own, above all where paws cross or are exchanged, click these images too, and train again.

**Live, or every image?** Few processors follow 125 images per second live ([how fast it is](#how-fast-is-it)). So keep *Saved are: All images* ([why](#which-images-are-saved)). Then the network leaves out images while
recording, and all of them can be followed afterwards: `uv run --extra behaviour-camera python -m pyris.engine.behaviour.offline S1-T350000_eye.avi --model paws.onnx --binning 2`.

**Tried with drawn mice only**, not with an animal (`simulation.view: below`, 640 x 480 pixels, binning 2). Two networks were trained with the same 32 images, in which the mouse goes only to the right half of the
picture. This is how many of the paws they found, within 10 pixels, in 300 other images:

| Training | The mouse goes to the right half | The mouse goes to the left half |
|---|---|---|
| without the tick | 99.7 % | 20 % |
| *The animal can face any direction* | 100 % | 100 % |

A real animal, whose paws are blurred, hidden and crossed, is much harder: expect to click more images. One image took 15 ms with 2 cores, so not every image of 125 per second is followed live there.

## Stimulation

The pulses of the opto laser, TMS or whatever else is given can be shown in line with the body parts, below the plots (lightning button). They come in at
digital inputs of this computer: **a copy of the line that the Main computer drives, through a T junction.**

Enter each input with its name in *Settings*, *Stimulation*, and restart pyRIS. With the wavelength in the name (`Opto 473 nm`), its pulses have that colour.

- Take lines of `port0`. Of these the NI board notes every change, so that the shortest pulse is seen. Of other lines, and with boards that
  cannot do that, pulses shorter than about 2 ms can be missed; the log says so.
- A digital input needs more than 2.2 V. A wave with a low voltage, as for the current of an LED, is not seen as it is.
- **The times are good to about 2 ms**, like those of the images. The exact ones are in the files of the Main computer.
- They are saved with every recording as `S1-T350000_eye_stim.csv`, in s since the start signal rose, with the same columns as the `_stim.csv` of an imaging
  computer. A pulse that still lasts at the end of a recording ends there.
- If the inputs cannot be read, the recording goes on, and says that the pulses are missing.

## Pupil

Both methods give place and diameter of the pupil, under the same names in the file: `pupil_x`, `pupil_y`, `pupil_diameter` (of the circle with the same
area), `pupil_long_axis`, `pupil_short_axis` and `pupil_angle` (of the long axis, in degrees from the right downwards).

- **Without a network** (*Pupil and whisker pad*): it looks for the edge of the pupil along 64 rays, and needs no training. Say what *the pupil is*:
  bright, as in two-photon imaging, where the light of the laser comes out of it, or dark, if an infrared lamp lights the eye. A dark pupil has less
  contrast: 5 is a good start. This method also gives the shift of the whisker pad in a rectangle that you draw.
- **With a network** that has points on the edge of the pupil: an ellipse goes through them. Body parts with *pupil* in their names are taken for such
  points. If they have other names, tick them under *Pupil*, *Choose*. Points below the chosen likelihood are left out; at least three are
  needed, and not all on one side.

Two more values come with a pupil. calliopy takes them from the images, in the same way, for blinks and movements of the face:

- `eye_brightness`: the mean of 21 x 21 pixels at the pupil, or where it was seen last. It changes when the animal blinks.
- `face_motion`: how much brighter the image has become since the one before, in a square of 50 x 50 pixels in each corner of the saved part: the sum of all pixels that did, and
  of these four the mean. It is empty if the image before was not followed, or if the saved part is smaller than such a square.

**Which one is better?** For dark pupils both were compared with 215 images of 15 recordings, in which six points on the edge were marked by hand (pupils of 24 to 116 pixels):

| | Pupil found | Place off by | Diameter off by |
|---|---|---|---|
| Without a network | in 77 % | 1.1 pixels | 1.0 pixels |
| Network (`resnet_50`) that was trained on images of the same recordings | in all | 1.5 pixels | 1.0 pixels |
| Small network that [comes with pyRIS](#networks-that-come-with-pyris), trained on images of the same recordings that no person had labelled | in all | 1.8 pixels | 1.1 pixels |
| The same training three times, each time without a third of the recordings, and measured in these | in all but one | 2.1 pixels | 2.1 pixels |

- **Without a network it is as good or better where it finds the pupil**, and it says so where it does not: under a haze or many reflections, or if
  the contrast is too low. In 2 of the 15 recordings it found none at all, in 11 of them it did in more than 90 % of all images.
- **For a bright pupil take it in any case.** In three two-photon recordings of an eye, one of them dark, it found the pupil in every image, in 3 ms. In 95 % of
  them its diameter was within 1.5 pixels of that of the area brighter than half height (pupils of 47 to 81 pixels). A small network, trained on 150 images of
  the same recordings, was 1.5 to 2 pixels off in place and 0.6 to 1.8 pixels in diameter (median), and took 8 ms. A network that was trained on dark pupils
  finds no bright ones.
- **More points on the edge do not make a network more exact**: with twelve in place of six the error was the same, because all points of an image are off in
  the same way. Images of the own rig, with its light, help far more.

## Networks that come with pyRIS

They are chosen by name in *Network*, and need no training. The folder button beside it takes a file of your own. An `.onnx` file that you put into `models/behaviour/` is in the list too, by its name, the next time the window opens.

| Network | Finds | Learned from |
|---|---|---|
| *Pupil, dark or bright* | 12 points on the edge of a dark or bright pupil, and by them its place and diameter | 1180 images of 18 recordings of eyes, labelled by programs. Pupils of 24 to 116 pixels |
| *Mouse from the side* | snout, left ear, eye, root of the tail, left front paw | 26 images of 3 recordings of a mouse on a wheel (565 x 393 pixels), clicked in pyRIS |

- **Take binning 2**, as in their training, or what makes the eye or the mouse as large in pixels as there.
- **They know the light and the view of these recordings.** Look at their points in a recording of your own before you rely on them. If they are off, click
  [your own images](#with-the-images-that-were-clicked) and train one with them: that helps far more than any network of other mice.
- *Pupil*: [how exact it is](#pupil), against the method that needs no network.
- *Mouse from the side*: in 331 other images of the same recordings snout, ear and eye were 0.2 to 0.5 pixels (median) from where a network with far more images saw
  them, and in 4 images kept back the root of the tail was 3 pixels from the click. The paw is mostly not found.
- Both are a `cspnext_s` that began with nothing, not with weights of others, and have the licence of pyRIS. The files are in `models/behaviour/`, in a `rig.yaml` for
  example `tracking.model: models/behaviour/pupil.onnx`.

## Make a network

The training needs a computer with a graphics card, which can be anywhere. The network then runs on the processor of the computer with the camera.

### With the images that were clicked

The two computers share a folder, for example on the NAS. pyRIS puts the images there, the other computer trains and puts the network there.

1. **Click** the body parts in 20 or more images, of several mice and sessions, and of every brightness that will occur, in the window of the **+** button
   ([how](#click-a-body-part)). The places that are proposed only have to be corrected. Recordings with [all images](#which-images-are-saved) have more to choose from.
2. **Enter the shared folder** in the same window, once: *Folder shared with the computer that trains*. It stays in your profile.
3. ***Send for training.*** The window says how far the other computer is.
4. ***Use the new network***, when it is there. pyRIS copies it to this computer and sets binning and tracked part to those of the training.

More images can be sent at any time: a new network is trained with all of them.

**On the computer with the graphics card**, once, in a copy of pyRIS:

```
uv venv --python 3.12 dlc
uv pip install --python dlc torch torchvision --index-url https://download.pytorch.org/whl/<your CUDA version>
uv pip install --python dlc deeplabcut onnx onnxruntime
```

<https://pytorch.org/get-started/locally/> says which CUDA version to take. Cards from before 2018 (GTX 10, for example) need an older PyTorch:
`torch==2.14.0 torchvision==0.29.0` with `cu126`.

Then this program, which goes on until Ctrl+C:

```
dlc\Scripts\python tools\deeplabcut\training_computer.py <shared folder>
```

It looks for images every few seconds, trains a `cspnext_s` with them, and gives the network back. At its start it says which graphics card it uses.
With `--once` it ends when nothing is left to do, for example as a job of a cluster. Several computers can look at the same folder.

It keeps every eighth image back from the training, and says how far the network is off in these, for each body part.

**How exact it gets.** Tried with 30 clicked images of three recordings of the side of a mouse (565 x 393 pixels, binning 2). In 331 other images of
these recordings the snout, the ear and the eye were 0.4, 0.5 and 0.2 pixels of the camera image (median) from where a network trained with far more
images saw them, and never more than 5. A front paw that was clicked in only 8 of the images was mostly not found: a body part that moves much needs 20
or more of its own. The training took 40 minutes without a graphics card, on 2 cores; with one it has not been tried yet.

### With DeepLabCut

On a computer with a graphics card and DeepLabCut 3 (PyTorch), in its environment. `tools/deeplabcut/` is from a copy of pyRIS.

1. **Record** some minutes of several mice and sessions with [*All images*](#which-images-are-saved), by hand or with the imaging. Take images of every brightness that will
   occur: a network that was trained on bright images only did not find the same eye in a darker recording.
2. **Make small videos**, with the same binning and part of the image as later live:
   `python training_video.py S1-T350000_eye.avi --binning 2`
3. **Label** in DeepLabCut as always, for one animal: any body parts, at places that are easy to find again. 100 to 200 images are a good start.
   **The pupil needs no handwork:** give the project the body parts `pupil_1` to `pupil_8`, and `python label_pupil.py <project>/config.yaml` marks them in images
   of all videos, with the method that needs no network (`--dark` for a dark pupil), or with a network that you have already (`--model`). Look at its labels, and
   add the other body parts in the same images.
4. **Train** a small network: `cspnext_s`. Before that, set `crop_sampling` in its `pytorch_config.yaml`: `width` and `height` have to be multiples of 32 and at
   least 32 smaller than those of the images. DeepLabCut's own value, 448, is larger than most small images. Then the network is exact only where an image
   lies on its grid as in the training, and several pixels off live (up to 13 in our test).
5. **Export:** `python export_model.py <project>/dlc-models-pytorch/iteration-0/<name>/train/pytorch_config.yaml --out face.onnx`
   (needs `pip install onnx onnxruntime`). It tells how far the points of the new file are from those of DeepLabCut: 0.000 pixels in our tests. And how far they
   move if some pixels are cut off at the edge of the image: more than 1 or 2 pixels mean that `crop_sampling` was too large.
   Compare two or three snapshots (`--snapshot`): the one that DeepLabCut calls best had not always the smallest error in pixels.
6. **Choose** `face.onnx` in the window, and the binning and part of step 2.

### One that you have already

It only has to be exported (step 5 above). A network of the older DeepLabCut 2 (TensorFlow) is exported in the environment of that DeepLabCut, with the
package `tf2onnx` added, and with its `train/pose_cfg.yaml` in place of `pytorch_config.yaml`. `--pupil` names the body parts on the edge of the pupil, if they
do not have *pupil* in their names. Such networks are often a `resnet_50`: exact, but slow. `--int8` makes a second file of the first one that calculates with 8 bit
numbers, and as exact in our test (its points move by 0.2 pixels in the median, 1.8 at most). On a processor of the last years it is two to three times as
fast, on one from 2014 hardly faster.

Networks for several animals, and those that look for the animal first (top-down), cannot be used.

> `tracking.model: example` was not trained. It finds the brightest spot, and is there to try the program.

## How fast is it?

Time for one image of 256 x 256 pixels, measured on a lab PC with processors from 2014 (2 x 8 cores, 2.4 GHz):

| Network | 2 cores | 4 cores |
|---|---|---|
| `cspnext_s` | 19 ms | 11 ms |
| `cspnext_m` | 49 ms | 28 ms |
| `hrnet_w18` | 103 ms | 64 ms |
| `resnet_50` | 168 ms | 104 ms |

So with `cspnext_s` every image of a camera with 30 images per second is followed. `resnet_50`, which DeepLabCut takes by default, reaches 6 to 10
per second.

The whole program on the same PC, with recordings in place of the camera, binning 2 and all spare cores (14 of 16), while analyses of other
people used half to three quarters of it. All images were saved:

| Tracking | Image | Camera | Images followed | Points known after (median, longest) |
|---|---|---|---|---|
| `cspnext_s` | 565 x 393 | 30 per second | all | 30 ms, 52 ms |
| `cspnext_s` | 565 x 393 | 76 per second | 74 per second | 36 ms, 87 ms |
| `cspnext_s` | 565 x 393 | 100 per second | 94 to 100 per second | 24 ms, 50 to 210 ms |
| `resnet_50` in 8 bit | 322 x 431 | 30 per second | all | 64 to 72 ms, 119 ms |
| `resnet_50` in 8 bit | 322 x 431 | 76 per second | 64 to 69 per second | 170 ms, 316 ms |
| Pupil, without a network | 322 x 431 | 30 per second | all | 8 ms, 51 ms |

If a network can hardly follow the camera, many images are worked on at the same time, each by one core: that gives the most images per second, but
each point is known later. **If you need the points soon, set a lower *Highest rate***: `resnet_50` was 170 ms behind at 76 images per second, and
less than half of that at 30. This is for recordings with all images. [Otherwise](#which-images-are-saved) every image has its turn, and the points come later.

**The tracking gives way to everything else.** With 16 other programs that kept all 16 cores of this PC busy, every image was saved, also at 200 per second,
and 69 of 76 images per second were followed, half of them within 53 ms. If far more is to be computed at the same time, the tracking gets no time at all: the
line below the tick box says so, and all images are saved, so the body parts can be found in them afterwards.
