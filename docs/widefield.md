# Widefield

What it drives:

- one or more cameras (pco.edge 4.2, pco.panda or Photometrics Prime 95B): one channel per camera, or several channels on one camera
- LEDs with a TTL input (up to 1 kHz). LED drivers with USB (Thorlabs DC22) are put into TTL mode at a set current when the program starts
- optionally an opto laser (Coherent OBIS, Cobolt, Omicron LuxX, Vortran Stradus, or any laser with a TTL input), aimed by a Thorlabs galvo scan head
- one NI board, the master clock for every camera trigger, LED, laser pulse and galvo sample

What all windows share (top bar, contrast, profiles, data viewer, settings) is described in [The window](window.md). The files are
described in [Files](files.md#widefield).

![Imaging while recording](screenshots/acquire_rec.png)

**On this page:** [Imaging](#imaging) · [Imaging modes](#imaging-modes) · [Brain areas](#brain-areas) · [Align the channels](#align-the-channels) · [Auto ROIs](#auto-rois) · [Lost frames](#lost-frames) · [Disk speed](#disk-speed) ·
[Opto stimulation](#opto-stimulation) · [Calibration](#calibration) · [Optics](#optics) · [Signals](#signals-for-other-devices) ·
[Adapting to a rig](#adapting-to-a-rig) · [Several setups in one window](#several-setups-in-one-window)

## Imaging

The settings are on the left and all in view on a 1080p screen.

| Panel | What you set |
|---|---|
| Imaging timing | exposure, frame rate, binning (1x1, 2x2, 4x4), and the mode, with a timing diagram to scale. You enforce either exposure or frame rate; the other one is set to its computed maximum |
| Channels | separate cameras with one channel each, a single channel, or one camera whose LEDs alternate frame by frame. That last one gives one `.wid` per channel, with a warning about the shared emission filter |
| Recording region | the region to record, drawn on the live image and snapped to what the camera accepts. It fills the view; a grey thumbnail at the bottom right shows the full frame. *Brain areas* opens [its window](#brain-areas) |
| Recording | duration, save folder, and whether the live view goes on while recording |

- **Live** uses the real timing: triggered by the board, with alternating LEDs.
- **Register** (above the images) takes the movement of the animal out of the images on screen, as on the [two-photon setups](two-photon.md#images); each camera
  by itself. Display only: the files, *Snapshot*, the traces and the brain areas use the images as they come. An image with opto targets is not registered, because the
  laser goes to places on the sensor.
- **Traces:** the strip shows the mean intensity of each channel over the last minute. It comes from the preview frames and is display only.
  During a recording the [stimulation](stimulation.md#beside-the-traces) is shown below it.
- **Snapshot** saves the frames on screen as 16-bit PNG in `snapshots`, in the folder for the details of recordings.
- **A channel [without its tick](window.md#which-channels-are-saved)** keeps its camera and LED running, so the frame rate stays the same. For
  more speed choose a single channel under Channels.

## Imaging modes

| You have | Use | Why |
|---|---|---|
| one channel | **Simultaneous**, LED on continuously | the alternating modes only cost frame rate |
| two channels | **Minimal crosstalk** | least light on the sample for the same signal, and all rows see the same moment |
| two channels and a lot of stray light (screens, room light) | **Sequential** | the camera collects for a shorter time (9 instead of 14.4 ms on the 1200 x 1108 ROI), so less background. The sample is lit about 70 % longer |
| two channels, faster than alternating allows | **Simultaneous** | only if a control with one LED at a time shows that the other channel stays dark |

Times are per camera. The frame rate is the rate of each channel.

### Simultaneous

All cameras expose together and all LEDs are on together. This is the fastest mode.

### Minimal crosstalk

The cameras (or the two LEDs on one camera) alternate. **The exposure you set is the time the LED is on**, and the light every row
integrates: 9 ms means that the sample is lit for 9 ms per frame.

- The LED fires while *all* rows of its camera are exposing, so the camera's own exposure is set longer automatically
  (exposure + readout).
- A guard time (default 1 ms) separates one LED switching off from the next camera starting.
- No row of either camera sees the wrong LED, and every row gets the same light.
- Cycle = 2 x (exposure + readout + guard). 9 ms on the 1200 x 1108 ROI gives 32.4 Hz per channel, on the full frame 25 Hz.
- The full frame needs an exposure longer than 10 ms in this mode.

### Sequential

The LED goes on, one guard later its camera exposes, and the LED goes off when the camera's last row has finished. At that moment the
other LED goes on, and so on. **The exposure you set is the camera exposure**, and the light every row integrates.

- Cycle = 2 x (guard + exposure + readout), so the frame rate is the same as with minimal crosstalk.
- The sample is lit longer: 15.4 ms instead of 9 ms per frame on the 1200 x 1108 ROI.
- The LED must be steady while it is on.

### Three or more cameras

Several cameras on one optical path, with a dichroic for each further one, record at the same time: one channel, one LED and one `.wid` for each, all with one
stack ID. Choose how many under *Camera* when you make or change a setup.

| Mode | What happens | Frame rate of each channel, full frame of the pco.edge 4.2, 9 ms |
|---|---|---|
| Simultaneous | all cameras expose together, all lights on together: only the filters separate the channels | 99.8 Hz with three cameras |
| Minimal crosstalk, Sequential | one camera after the other within each cycle, each with its own light | 16.7 Hz with three cameras |

- **All cameras are the same model,** because the timing is computed for one sensor. Their serial numbers say which one sees which channel.
- **Lines:** each camera needs a line for its trigger and each light one for its TTL input, all on port0 of one board.
- **Lost frames:** the board can check the exposure output of as many cameras as it has counters: four on an X Series board (PCIe-6363). More can record, without this check.
- **Disk and memory:** each camera adds its full data rate. *Own folder for each camera* divides them over several drives.
- **Optics:** enter the splitters of each camera in the order in which the light meets them (*splitter 1*, *splitter 2*). Until then pyRIS computes no crosstalk that means anything.
- Cameras that run at their own rate cannot record together: the lights can follow only one of them.
- The new setup window offers up to eight cameras and eight lights. More are possible in `rig.yaml`.
- Tried with simulated cameras only.

### Why the readout time matters

The pco.edge 4.2 is a rolling-shutter camera: its rows start one after the other, over the readout time (about 5.4 ms for 1108 rows, 10 ms
for the full chip). All rows expose together only for the camera's exposure less the readout, and in minimal-crosstalk mode the LED is lit
for that long. A lower ROI reads out faster and gives more light.

### Modes of the camera

Settings, Cameras, *Modes of the camera*: everything that the maker lets one choose, as far as its documents say what it does. The first of each list is the usual one, and is used
on every setup until somebody chooses another. A choice is used after a restart, stays with the camera (another camera begins with its usual modes), and is written
into the `.wii` file (`Camera_modes`). Below the lists pyRIS says what follows: the time for a row, and at how many counts a pixel is full.
**Only the usual modes of the lab's own cameras are meant for its recordings; no other mode was tried with a real camera yet.**

| Camera | What can be chosen |
|---|---|
| pco.edge 4.2 | fast or slow scan; correction of hot pixels |
| pco.edge 5.5 | rolling shutter, global shutter or global reset, each with its speeds; correction of hot pixels |
| pco.panda 4.2 | nothing: it has one mode |
| pco.edge 4.2 bi | correction of hot pixels |
| Hamamatsu ORCA-Flash4.0 V2, V3 and LT, Fusion, Fusion BT, Quest, Quest 2 | speed of the scan; rolling shutter or global reset; correction of defective pixels; numbers of photons (Quest) |
| Andor Zyla 4.2 and 5.5, Neo 5.5, Sona and Marana 4.2B-11 and 4.2B-6 | speed; 16 bits, or 12 or 11 bits with low noise, a high well or a high speed; rolling shutter, global shutter (5.5) or global clear (Zyla 4.2); filters |
| Photometrics Prime 95B, Prime BSI (Express), Kinetix, Kinetix22 | every readout of the data sheet, with its bits and its gain |
| Thorlabs Kiralux, Quantalux | gain in dB (Kiralux); correction of hot pixels |
| Basler acA1920-155um, FLIR BFS-U3-51S5M | 12 or 8 bits; gain in dB |

- **Fewer bits** are faster with some cameras (Prime 95B at 12 bits: 82 instead of 41 full frames per second), but a pixel is full with less light, and its counts cannot be compared with
  those of another mode. The `.wid` file has 16 bits for every pixel in any case; the `.wii` then says `Bits_per_pixel`.
- **Rolling shutter:** the light of each channel is on while all rows expose. The camera has to be open longer than the light, by its readout time.
- **Global shutter:** all rows start and end together, so the light can be on for the whole exposure, and light during the readout hardly reaches the image (to a small part it does: see the
  maker's data sheet). The exposure has to last at least as long as the readout, the next one waits for the end of the readout, and there is more noise.
- **Global reset** (Andor: global clear): all rows start together, but end one after the other. Every row gets the same light only if it is on while all of them expose, so pyRIS refuses *Sequential*
  and warns about LEDs that stay on.
- **Corrections in the camera** replace pixels: the images are then no longer raw data. They are off, except for the hot pixels of the pco cameras, which stay as the camera is set.
- **pco.edge 5.5 with Camera Link:** at full speed the cable takes only 1,920 columns as raw data. With more the camera compresses 16 to 12 bits, with a small loss. pyRIS refuses that, unless
  the mode *all columns, compressed* is chosen.
- **A pco.edge starts anew when its shutter is changed.** Connecting then takes about 15 seconds, once.
- Left out: overlap of exposure and readout of the Andor cameras (it needs another kind of trigger), 8 and 12 bits of the Hamamatsu cameras, light sheet modes.

### Cameras without a trigger input

The camera runs at its own rate, and its exposure output switches the LEDs through the board, frame by frame. Not possible with sequential
mode or opto stimulation. Settings, Cameras, *Frames are started by* (`board.frames_started_by`).

Only one LED, on during the whole recording: Channels, *Single channel*, choose the LED, and Mode *Simultaneous* with *LEDs on continuously*. This needs
no exposure output, and it also works with small boards such as USB-6001 and USB-6009, which cannot switch LEDs with the frames. With one camera
for several LEDs the file has the suffix of the LED, for example `ch405`.

**The LEDs are at the Aux computer.** If the board of the Main cannot switch LEDs with the frames, the board of an Aux computer can: Settings, *LEDs are switched by*
(`board.leds_by`). The exposure output of the camera and the LEDs are then connected to the Aux computer's board. pyRIS must be open on the Aux computer; if it is not,
imaging does not start and says why. While it images, the Aux computer compares the light of every exposure with its channel, and the Main tells what did not fit.

## Brain areas

The map of the cortical areas on the image, and regions at known places of the brain that are found again on every later day. The button *Brain areas* is
in the panel Recording region.

![The window Brain areas with simulated images](screenshots/brain_areas.png)

**The first day of a mouse**

1. Enter the mouse ID, start Live, and open *Brain areas*.
2. Say on which side of the image the right hemisphere is when the front of the brain is up. Two points on the midline cannot tell whether an image is
   mirrored, so check this once for each setup, with something that is only on one side. pyRIS keeps the answer.
3. *Mark the points*, then drag them to lambda, and to bregma or the inferior cerebral vein (ICV), whichever is easier to see. The map follows.
4. *Use*: the areas are on the Imaging page, and every recording of this mouse gets the regions.
5. *Save as the first day*: the image and the points go into the folder of the mouse.

**Every later day:** the same, but only *Align with the first day*. pyRIS finds the shift, the turn (up to 20°) and the zoom (up to 10 %) from the blood
vessels, and moves the points with them. It takes about a second. Look whether the vessels fit. If the vessels are not those of the first day, it says so and
changes nothing; then mark the points by hand. The first day counts only for the setup on which it was saved.

- **Regions:** 14 regions of the lab, with a diameter in mm. More sets are files in the lab's private settings,
  `pyris/brain-map/regions_<name>.csv`. If `size_mm` is empty there, the diameter is chosen in the window.
- **Outlines of the areas** are not part of pyRIS, because their terms (Allen Institute) do not allow it. They are in the private settings, too. Without
  them everything else works.
- **Two cameras:** the map is drawn at the same pixels of both. The points hold for the camera on whose image they were marked.
- **Saved with every recording** as [`_brain.json`](files.md#widefield), never for another mouse than the one of the map.
- **Data viewer:** *Brain regions* makes them ROIs of the recording, with their traces.
- During a recording nothing can be changed, and a search for the first day ends when one starts.

## Align the channels

Each camera sees the brain from its own place: shifted, a little turned, often in a mirror. *Align channels* below the images of the data viewer puts them over each other. From then on an ROI
lies at the same place of the brain in every channel, and its traces are read there. All channels are then shown as the first one lies, also turned and out of the mirror (*View aligned*).

1. pyRIS compares the blood vessels and proposes a position. If it is not sure, it says so and moves nothing.
2. Look whether the vessels lie on each other. *Both*, *First* and *Second* (space) show one or both; each channel has its own contrast, gamma and colours. *Vessels* brings out hazy ones.
3. By hand: drag one crossing of vessels to its place. Then hold Shift and pull a second one to its place, which turns and enlarges the image around the first. *Improve* goes from there to the best place near it.
4. *Use* saves it in a small file beside the recording (`<stack ID>_channels.json`). The recording itself is never changed.

The next recording of the same setup begins with the last alignment, because cameras hardly move. Check it all the same.

**Save aligned copy** writes a second recording beside this one, for programs that know nothing of the alignment: `<stack ID>-aligned_<channel>.wid` with its `.wii`, and all channels as you see them. Aligned channels
are laid on the first one, so their counts are averages of neighbouring pixels; others are only flipped, and no count changes. The recorded files stay as they are. The copy needs as much room on the disk.

## Auto ROIs

*Auto ROIs* below the images of the data viewer lays a whole template of ROIs over the brain, for example a grid.

- **By the electrodes of an EEG probe:** if the 30 electrodes lie on the brain and are seen, the window chooses the ready-made template *30 EEG electrodes* and puts its ROIs on them. Another template is placed by
  the network or as in an earlier recording, and from the electrodes only if there is neither. Under a probe both can be off by about half a mm, because the electrodes hide the vessels and the probe often
  lies beside the midline: drag the template onto the vessel along the midline. The pattern looks the same in a mirror, so check left and right, and mirror the
  template if needed.
- **By the network that comes with pyRIS:** the ready-made grid over the whole cortex (818 squares) is placed when the window opens, if no electrodes are seen. The network has learned from widefield recordings of
  the Keller lab: the dorsal cortex of the mouse, with a crystal skull or a thinned skull, and the whole window in the image. Networks trained in the same way were tested on 62 images of 13 mice that they
  had not seen: the grid was typically 0.27 mm from where people had put it, and at most 0.65 mm where the network was sure. On four images it was not sure; then nothing is moved. With other windows, cameras or species it can be wrong, so check it on the vessel along the midline.
- **By a network of your own:** answer a quest [Place a template](quests.md#place-a-template) and train it. Its template then comes first in the list and is placed when the window opens, if no electrodes are seen.
- **As in an earlier recording:** without a network, or if it is not sure. If a template was used in a recording of the same animal on this computer, it is placed there again by the blood vessels, also another
  template. An error made then is repeated, so check it. If the vessels do not fit clearly, nothing is moved. For this pyRIS keeps a mean image and the place in `data/placed_templates`. Enter the subject ID when you
  record: without it nothing is kept or compared, because the vessels of two animals can look alike by chance.
- **By hand:** also for a template that comes with pyRIS, or a file (*Open*). Drag it, then hold Shift and drag to turn and enlarge it around the cross. The buttons, the arrow keys, and
  *Take back* (Backspace) are for small steps. Space hides the outlines for a moment.
- **Another template** goes to the same place of the brain as the one before, so one is placed and all can be used. For this both need their real size and a mark for bregma or lambda, as those that come with pyRIS
  have, except the round window.
- **Allen areas**, one ROI for each area and side, and **Area names**, which adds the area to the name of each ROI of the other templates (`<area> L, L7 row 1`), are there if your lab has the map: `cortex_outlines.csv`
  and `regions_grid.csv` in the folder `brain-map` of its [private settings](setups-and-devices.md#private-settings). They are not part of pyRIS, because the terms of the Allen Institute allow research and other
  noncommercial use only. Cite the Allen Mouse Brain Common Coordinate Framework if you publish them.
- *Use* makes ROIs of it, in place of those that were placed before. Drawn ROIs stay. Like these, the placed ones are not saved.
- With two cameras [align the channels](#align-the-channels) first: the template is placed on the first channel.

Nothing is read or searched in either window while something is recorded.

## Lost frames

The board counts the exposure outputs of the cameras (`board.camera_exposure_in`), so every frame is matched to the trigger that started it.
An ignored trigger or a lost frame gets a marked blank frame. Frames keep their time, and alternating channels never swap. The cameras' own
frame counters are checked too.

## Disk speed

| Recording | Data rate |
|---|---|
| two full-frame cameras at 100 Hz | 1.67 GB/s |
| 1200 x 1108 region at 100 Hz | 530 MB/s |
| drive D: of the rig1-wf-2c PC, for as long as you like (measured with 20 GB files) | writes 1.0 GB/s |

What the drive cannot take at once waits in memory and is written after the end ("Writing to disk"). That is fine for short recordings. In
long ones the memory fills up, so Imaging warns. The region above and both alternating modes are well below the limit. Enter the
speed of the drive in Settings, Storage, *Speed of one drive*.

Compressed copies are made in the background and never slow the acquisition. They are off unless chosen in Settings, Storage. To compress
later, see [Files](files.md#compression).

## Opto stimulation

On the page *Stimulation*, module *Opto*, together with [all other stimulation](stimulation.md). Leave it out to record without laser pulses.

1. **Targets:** draw points, circles or rectangles on the camera image. The image is a live frame, or a max or mean projection of the
   last seconds; *Hold* keeps it while you place them.
2. **Sequence:** plan times, targets, pulses, power and repeats before the start. The generator makes sequential or random blocks.
3. A test pulse on a target checks the aim. A click on the image aims the galvos, here and on the Calibration page.

## Calibration

With a fluorescent slide it finds which galvo volts belong to which camera pixel. It also registers the two cameras to each other.

## Optics

- **Filters and dichroics** of the microscope: bands, edges, blocking, or a measured CSV. They are kept in `optics.yaml` of the setup.
- **Spectra** of fluorophores and opsins: built-in approximations, an imported CSV, or measured ones from
  [FPbase](https://www.fpbase.org). *Find on FPbase…* searches its proteins and dyes and keeps what you add in `config/spectra`, for use
  without internet.
- **Assessment** of excitation, collection, crosstalk, excitation and laser bleed-through, and opsin activation.
- **Light path:** a diagram of the upright microscope. The beams have the colour they carry, and each element shows its transmission curve.
  Drag the elements; their places are kept per microscope. It follows the hardware live: LEDs on or pulsed, laser armed or firing, shutters
  open or closed (`shutters:` in `rig.yaml`, automatic or manual), cameras live or recording.
- **Ray diagram:** a small optics simulator to try a layout before building it. It starts from the light path of this setup: its
  LEDs, filters, dichroics and cameras. Distances, focal lengths and the objective are not in the light path. They are assumed, and marked so until you
  type in the real ones. It follows the light path until you change something, from then on your layout is kept. *Start again* goes back to the light path.
  - *Add* an LED, a laser, a sample that fluoresces, lenses, objective, iris, mirror, scan mirror, dichroic, filter, camera or detector, and
    click where it should stand. Drag it to move it.
  - *XY scan head*, *Beam expander* and *Beam condenser* are two mirrors or lenses that move and turn as one. The two lenses stay at the right
    distance for a parallel beam when a focal length is changed.
  - *Laid out flat*, *From the side* and *From above* show the same layout. *Laid out flat* is the view from the side, in which light that goes away
    from you is drawn to the right: each turn by 90° looks like one, and a laser is not hidden behind the mirrors of a scan head. From above, elements stand on the 25 mm grid of the table.
  - Close to an optical axis an element latches onto it and turns along it. It also latches to a focus, an image or pupil plane, and the grid.
  - *Image planes* are conjugate to the sample, *Pupil planes* to the pupil of the objective, each with its size relative to them.
  - On the left: magnification, focus, field of view, NA and what limits it, light lost at the edge, how even the LED light is, how a laser
    fills the pupil. Lenses have any focal length and diameter, bi or
    plano. *Aspherical* ones are ideal, *Spherical* ones (N-BK7) show their aberration. All are thin, and colour errors are left out. The diagram is kept per microscope.
- **Spectrum explorer:** overlays any dye, LED, filter, camera path or the laser, linear or log. A click on a name in a legend hides or shows
  its curve.

## Signals for other devices

| Signal | What it does | Setting |
|---|---|---|
| Acquisition active | high while a recording acquires, low once it is complete or stopped | `board.acquisition_active_line` |
| pyRIS start trigger out | for the auxiliary computer: high during a recording, with a 10 ms drop before each new file | `board.recording_trigger_line` (in the `rig.yaml` of the setup; port0/line6 if it says nothing) |

## Adapting to a rig

All of these need a restart.

- **Another camera, light source or laser:** the gear button on the Imaging page names them and opens the choice in Settings. A light source
  fills in its wavelength, width and name; its line stays. What was entered for the old camera or laser is cleared, and pyRIS says what
  the new one still needs. It is used after a restart. The choice belongs to your profile: for everybody, change it in the setup.
- **No opto stimulation:** Settings, General, *Opto stimulation is on this rig*. The module Opto and the Calibration page disappear.
- **One camera:** Settings, Cameras, *Camera 1 is on this rig*. The choices that need it disappear.
- **Opto line on the imaging or the auxiliary board:** Settings, General, *The opto stimulation line is on*. On the auxiliary board
  pyRIS leaves the laser alone, hides its controls, and only the Stimulation page says where it is controlled.
- **Another emission filter:** Settings, [*Filters*](window.md#filters-and-illumination). It needs no restart.
- **Checking the wiring:** [Test outputs](window.md#devices-and-test-outputs) also has a function generator for every
  output: lights and triggers as a square wave or pulses, galvo X and galvo Y as a sine, triangle, square wave or ramp.

## Several setups in one window

rig1-wf-1c-4x is four setups in one. *All setups* shows them side by side. Each also has its own page, which is the usual window with its own
settings, mouse, profile and data viewer. It can be started and stopped there while the others run.

![Four setups](screenshots/four_setups.png)

- **Together:** tick the setups to use. Record, Live or Stop then acts on all of them. Record starts all ticked setups or none, so you are
  told of a missing camera or a full disk before the first one runs.
- **Not one clock:** each setup has its own board. They start within about a second of each other.
- **Files:** each camera has its own files with its own stack ID, in its own folder (`data/A` to `data/D`).
- **Below each image:** the free space on its drive, how long it lasts, and the save folder. Setups on the same drive share it, so the time
  counts all ticked setups. The line at the top is for all ticked setups together.
- **At the bottom of each setup:** frames written, dropped frames (red as soon as one is lost), and frames waiting to be written.
- **Contrast:** the column beside each image is the one of the setup's own page.

### Copying settings

*Copy settings* gives the Imaging page of one setup (timing, channels, region, duration) to the other ticked setups. Save folder, mouse ID,
note and the other pages stay as they are. The last copy can be undone.

If a region was copied, a box of its size appears on the image of every ticked setup, and Live shows the whole sensor. Drag each box to its
place, then press *Use these regions* (or Record). *Move regions* does the same at any time. The size of a region is changed on the page of
its setup.

![Moving the regions](screenshots/four_setups_move.png)
![One of them](screenshots/four_setups_one.png)
