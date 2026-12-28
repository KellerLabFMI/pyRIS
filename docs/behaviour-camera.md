# Behaviour camera

Films the eye, the face or the body of the mouse, and [follows body parts live](body-tracking.md). It records along with the imaging, under the same stack ID. One camera or several, and no graphics card.

![Behaviour camera while recording](screenshots/behaviour_camera.png)

> **It has not run with a real camera yet.** At a setup of the lab, eye_monitor stays in use until the [list](../keller-lab-setups/rigs/behaviour-camera/TODO.md) is done.

Try it:

```
uv sync --extra behaviour-camera
uv run pyris --rig behaviour-camera --simulate
```

To play a recording of your own instead of the simulated mouse, enter an `.avi` or `.eye` file at `simulation.file` in the file of the setup.

| Section | |
|---|---|
| [Record](#record) | the usual steps |
| [Which images are saved](#which-images-are-saved) | all of them, a few, or only the values |
| [Choose a camera](#choose-a-camera) | which ones work, [several](#several-cameras) |
| [The start signal](#the-start-signal) | how the camera knows that the imaging has begun |
| [Exact times](#exact-times) | when was this image really taken? |
| [Files](#files) | and how to read them |
| [Body parts, pupil, networks](body-tracking.md) | a page of its own |

## Record

1. Press *Listen*. The camera runs, and the picture shows its newest image. In an imaging window this happens by itself as soon as the camera is connected.
2. Start the imaging. The camera records as long as the start signal is high.

- ***Record by hand*** records without the signal, for example images to train a network on. Such a recording gets no stack ID. If the signal comes meanwhile, the recording by hand ends and that of the signal begins.
- ***Saved part*:** draw a rectangle in the image, and only that is saved.
- **Contrast, gamma and colour** change the picture only, neither the files nor what the tracking gets.
- **Save to a disk of this computer.** If the disk is full or gone for a moment, the images wait in memory and are written afterwards. If it lasts too long, what was saved so far stays, and the window says in red that images are being lost.

**No image is lost because something is slow.** Images go from the camera to the file in a process of their own. Picture and tracking only get copies, and do less if images have to wait.

<details>
<summary>What happens when the computer is too busy, or the window crashes</summary>

If images still wait for more than 0.1 s, half a second long, window and tracking do less, one step after the other. The panel *Recording* says which step it is.

1. The picture is drawn with every second pixel, 5 times per second. The network works on one image at a time.
2. The picture is drawn with every fourth pixel, once per second. 5 images per second are followed.
3. Picture and tracking pause.

After 10 s without a late image it goes one step up again. Meanwhile the images wait in the memory (up to 1 GB, 90 s at 30 images per second). If [not all images are saved](#which-images-are-saved), only the picture does less: without values the images themselves would have to be saved, and that is more work.

**If the window crashes,** the recording goes on until the start signal falls. Its files then keep the names that they have meanwhile (`behaviour_` with date and time), and the camera is free for a new start of pyRIS only after that.

**Long recordings by hand** go on in a new file after 5 minutes, without a gap (*Settings, Storage*). The files of the start signal are as long as those of the Main.

</details>

## Which images are saved

*Saved are*, in the panel *Recording*:

| | Images | Values (body parts, pupil) | Per hour, 565 x 393 pixels, 30 per second |
|---|---|---|---|
| **All images** (preset) | every one | of the images for which the tracking has time | 2.5 GB, or 24 GB uncompressed |
| **A few images** | one every 10 s as a check, or as often as you like, uncompressed | of every image | 0.1 GB |
| **Only the values** | none | of every image | 0.02 GB |

> **What was not followed, or followed wrongly, cannot be found again in images that were not saved.** Record both for a while first, and compare the values with those that are found in the video [afterwards](body-tracking.md#follow-again-after-the-recording).

*All images* stays the right choice

- with a new network, a new body part or another light, until the values were compared again,
- for recordings from which [a network is to be trained](train-networks.md),
- if a trigger needs the values soon, and the network is slower than the camera.

<details>
<summary>How it is made sure that nothing is missing without the images</summary>

There are the values of an image or the image itself. The images wait in a line in the memory, and an image leaves it when its values are in the file. If that takes more than 4 s, or if the line is full (128 images, fewer if they are larger than 0.8 megapixels), the image itself is saved in the file with the few images. This holds for a busy computer, for a tracking that hangs or fails, for values that cannot be written, and if the window crashes.

- **How many** were saved in place of their values is in the log and in the `.json` (`images_instead_of_values`).
- **A tracking that is slower than the camera** keeps the line full. Then many images are saved uncompressed, and the values are known about 3 s late. Take a smaller network, a higher binning or a smaller part.
- **Above a *Highest rate*** an image has neither: that was chosen. Its time is saved, and the `.json` has their number (`images_without_values`).
- **If nothing is followed when a recording begins,** all images of that recording are saved. So they are with the network `example` and a real camera.
- **If the computer is cut off,** the images that wait at that moment are lost, 4 s at most. With *All images* it is the last one.

</details>

### Motion JPEG or uncompressed

The *File format* counts when all images are saved. **Motion JPEG** is right for most. Take **finest** if other programs are to find whiskers in the videos.

| Saved as | Per hour | Followed body parts move by (median, largest) | Faint whisker: error of a network (median) |
|---|---|---|---|
| Motion JPEG, finest | 5.5 GB | 0.02 to 0.04, 0.5 pixels | 0.48 pixels |
| Motion JPEG | 2.5 GB | 0.02 to 0.04, 0.35 pixels | 0.50 pixels |
| Motion JPEG, coarse | 1.1 GB | 0.07 to 0.09, 1.2 pixels | 0.75 pixels |
| Uncompressed | 24 GB | | 0.48 pixels |

For comparison: from one image to the next, with the mouse at rest, the same body parts move by 0.06 to 0.25 pixels.

<details>
<summary>Whiskers and pupils in detail; making an .eye file of a video</summary>

- **Faint whiskers.** The one of the table was only 2 to 3 of 255 grey values brighter than the background. The network was trained on 284 images of two other recordings, and was within 3 pixels in 95 % of the images. A simple line finder is more sensitive: it found 99 % of the whiskers again with *finest*, 79 % with Motion JPEG and 16 % with *coarse*. Whiskers are seen far better in front of a bright background.
- **A bright pupil,** in three two-photon recordings of an eye (366 x 325 pixels, 6 to 20 times smaller files): its place moves by 0.01 to 0.13 pixels (median, at most 0.4), its diameter by 0.03 to 0.11 of about 60 pixels (at most 0.5). With *coarse*: 0.03 to 0.16 and 0.06 to 0.14.
- The live tracking is not touched by this. It gets the images as they come from the camera.
- calliopy reads only `.eye` files so far. Choose *Uncompressed*, or make one of a video. The losses of the video stay in it:

```
uv run --extra behaviour-camera python -m pyris.engine.behaviour.video S1-T350000_eye.avi --to-eye
```

- **If the computer was cut off during a recording,** the video can be read up to the last image that was saved. Some players do not jump in it, because it has no index. `--repair` in place of `--to-eye` makes a copy with one.

</details>

## Choose a camera

| Camera | How |
|---|---|
| any that NI MAX shows (USB, GigE, through NI-IMAQdx) | set it up in NI MAX |
| [Basler, FLIR, Allied Vision](#basler-flir-and-allied-vision) and other GenICam cameras | through the free software of the maker |

Size and images per second are used as they are set in the software of the maker. The exposure time can be changed in pyRIS, and more with a GenICam camera.

**Which computer has the camera** is chosen in *Settings, Computers*. There the page is open; on the others it is locked and says where the camera is. A computer that has only this camera runs it as a program of its own: `uv run pyris --rig behaviour-camera`.

### Basler, FLIR and Allied Vision

> Tried with a simulated GenICam camera only.

1. Install the software of the maker, with the GenTL producer: pylon (Basler), Spinnaker (FLIR, Teledyne) or Vimba X (Allied Vision). Look there whether the camera gives images, then close that program: only one at a time can have the camera.
2. `uv sync --extra behaviour-camera`, with the other extras of the setup. Restart the computer or log in again, so that pyRIS finds what the installation has set (`GENICAM_GENTL64_PATH`, the folder with the `.cti` file of the maker).
3. Choose the camera when you [make the setup](new-setup.md), or in *Settings, Camera*, and enter its serial number.

*Settings, GenICam camera* has the images per second, the output that is on during each exposure, and *Other settings*: any setting of the camera by the name that the maker's software shows, for example `Width=1280`, `Height=1024`, `Gain=6`. What the camera cannot do is refused.

| Known by name | Images per second at full size |
|---|---|
| Basler ace 2 a2A1920-160umBAS | 160 |
| FLIR Chameleon3 CM3-U3-13Y3M | 149 |
| Allied Vision Manta G-158 | see its data sheet; its clock can follow the network |
| Other GenICam camera | |

### Several cameras

All cameras of a computer record along with the same start signal, under the same stack ID.

- **Add one:** *Add equipment* in the start window, *Behaviour camera*, *Add a second one* ([how](new-setup.md#several-kinds-of-recording-in-one-setup)).
- **The page** begins with *All cameras*. Behind it each camera has a tab with settings, tracking and networks of its own.
- **The files** differ by the *Word in the names of the files* of each camera: `S1-T350000_eye.avi`, `S1-T350000_body.avi`.
- **One camera that does not answer** does not keep the others from recording.
- **They are not synchronized with each other.** Each follows its own clock, and each image has its own time. Network cameras can [share one clock](#one-clock-for-all-cameras-ptp).

<details>
<summary>What they share</summary>

- *All spare* cores are divided by the number of cameras. If the images of one wait to be saved, picture and tracking of all do less. Each camera needs its share of the disk and of its USB or network connection.
- For the start signal take *Auxiliary recorder on this computer*, which any number of cameras can read. Whether several can read the same digital input of an NI board has not been tried.
- Enter the lines of the [stimulation](#show-the-stimulation) at one camera only.
- If two cameras have the same word when pyRIS starts, the second gets a number (`eye2`), and the window says so.

</details>

## The start signal

*Settings, Start signal*:

| Comes from | Wire | What to know |
|---|---|---|
| *Auxiliary recorder on this computer* | none | the recorder on the same computer has the signal already (*Shutter*). It has to be listening; if not, the window says so in red. No image is lost by the small delay |
| *NI board*, one digital input | one of its own | works without the recorder |
| *Miniscope program on this computer* | none | only as a page of a [miniscope](miniscope.md) setup |

## Exact times

An image arrives some time after it was taken. **At 30 images per second this hardly matters. Above about 100 it does:** the next image is taken before this one has arrived.

| Way | Tells | Needs |
|---|---|---|
| [Exposure pulses](#exposure-pulses) | begin and end of each exposure, on the clock of the recorder | a cable from the camera to the auxiliary recorder |
| Time stamps of the camera | even times, but some ms late | a GenICam camera |
| Time of arrival | when the image reached the computer | nothing |

The Data viewer takes the best one that there is.

### Exposure pulses

1. Connect the exposure output of the camera (*exposure active* or *strobe*) to an analog input of the auxiliary recorder. Many of these outputs are open collectors and need a pull-up resistor; the manual of the camera says so. Switch the output on in the software of the camera.
2. Add the channel at the recorder, for example with the name *BehCamExp*. It has to take at least 5 samples per exposure: with an exposure of 1 ms, 5000 per second or more.
3. Enter this name in *Settings, Exposure pulses* of the behaviour camera, and restart pyRIS. The recorder has to run on the same computer. Each camera needs a channel of its own.
4. **Check it once** with a new camera: film an LED that the recorder sees too.

**Listen with the recorder first, then with the camera.** The first image belongs to the first pulse, and from there on they are counted.

Then every recording has a file `_exposures.csv`, on the same clock as running, visual flow and everything else. It also shows images that were lost, even those that the driver of the camera did not notice: an exposure without the number of an image.

<details>
<summary>When the times are not certain</summary>

- If pyRIS did not see the first pulse, it takes the exposure that ended last before the image arrived. That can be wrong by whole images, so the log says it, and the `.json` has `certain: false`. The Data viewer then keeps to the times of arrival. The same holds for a camera that gives pulses even while nobody takes its images.
- The first image of a camera that throws away its first exposure would be matched wrongly without a notice. Therefore the check with the LED.
- The `.json` says how long the images took from the end of the exposure until they arrived (`arrival_after_ms`).
- If an image could not be written to an `.eye` file, the images of that file stay at their arrival: it does not say which one is missing.
- **Time stamps:** an image can come late but never early, so those that came soonest show how the clocks of camera and computer belong together. The times still lie late by the shortest way from the camera to the computer.
- Not tried with a real camera yet.

</details>

### One clock for all cameras (PTP)

Many cameras with a network plug (GigE), not those with USB, can set their clock by the network (PTP, IEEE 1588), to about a microsecond. Tick *Clock follows the network (PTP)* for each camera, and wait until the page says that the clock is followed before you record.

**Several cameras at one switch** need nothing else. One of them leads (*Master*), the others follow (*Slave*). `camera_ns` in the files of all cameras can then be compared directly.

<details>
<summary>Together with a recording of neurons</summary>

- The recording system has to take part in PTP too, on the same network. [SpikeGadgets](https://docs.spikegadgets.com/en/latest/advanced/PrecisionTimeProtocol.html) describes this with Allied Vision cameras and a computer with Linux (Ubuntu) that leads, and says that there is no tested way on Windows. Windows itself can only follow a PTP clock, and is not exact enough to lead.
- **On Windows the [exposure pulse](#exposure-pulses) is the surer way:** the output of the camera goes to an input of the system that records the neurons. This works with USB cameras too.
- The `.json` has `camera_clock`: whether the clock followed the network at the end of the recording, and `start_unix_ns`: when the start signal rose, by the clock of the computer. If the clock was set during the recording, that is a problem in the list of recordings.
- Not tried with real cameras or a system for neurons.

</details>

## Show the stimulation

The pulses of the opto laser, TMS or whatever else can be shown below the body parts (lightning button). They come in at digital inputs of this computer: a copy of the line, through a T junction.

Enter each input with its name in *Settings, Stimulation*, and restart pyRIS. With the wavelength in the name (`Opto 473 nm`), its pulses have that colour.

- **Take lines of `port0`.** Of these the NI board notes every change. Of others, and with boards that cannot do that, pulses shorter than about 2 ms can be missed.
- A digital input needs more than 2.2 V.
- The times are good to about 2 ms. The exact ones are in the files of the computer that gave the pulses.

## Files

For the recording with stack ID 350000. `eye` is the setting *Word in the names of the files*.

| File | Content |
|---|---|
| `S1-T350000_eye.avi` | every image at full size, Motion JPEG |
| `S1-T350000_eye_times.csv` | when each image was taken, in ms since the start signal rose, and which one it is in the file with the images |
| `S1-T350000_eye_points.csv` | the [values](body-tracking.md#the-values) of every image that was followed: x, y and likelihood of each body part, and those of the pupil |
| `S1-T350000_eye.json` | camera, network, settings, lost images |

Only sometimes:

| File | Content |
|---|---|
| `S1-T350000.eye` | with *Uncompressed*, in place of video and times: every image and its time, as from eye_monitor |
| `S1-T350000_few.eye` | with *A few images*: these, and those that were saved in place of their values. **It is no whole recording**, and has a name of its own so that no program takes it for one |
| `S1-T350000_eye_exposures.csv` | begin and end of the exposure of each image in ms, and its arrival ([exposure pulses](#exposure-pulses)) |
| `S1-T350000_eye_camera.csv` | the time stamp of the camera for each image (`camera_ns`), and the same moment in ms since the start signal rose |
| `S1-T350000_eye_stim.csv` | the pulses of the [stimulation](#show-the-stimulation), in s since the start signal rose |

**In Python:** `pandas.read_csv(...)` for points and times, and for the images

```python
from pyris.engine.behaviour.video import read_images
times, images = read_images("S1-T350000_eye.avi")   # or an .eye file. images[n] is one image
```

**In MATLAB:** `readtable("S1-T350000_eye_points.csv")`, and `v = VideoReader("S1-T350000_eye.avi"); im = read(v, n);`

## In the Data viewer

The [Data viewer](data-viewer.md) shows the image that was on at the time in view beside those of the microscope, with pupil and body parts, and their values as traces. A recording of this camera alone is in the list too.

If another computer has the camera, enter its save folder in *Settings, General, Folders with ephys and auxiliary recordings*. The computer with the Data viewer needs the extra `behaviour-camera` too, to show videos.
