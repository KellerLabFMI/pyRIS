# The two-photon engine

For rig2-2p and rig4-2p: a resonant scanner, two PMTs read by an NI FPGA card, a tuneable laser, an MCM5000 stage, a piezo and a
637 nm opto laser. 750 x 400 pixels, 2 channels at 60 Hz (that needs the 12 kHz scanner).

`uv run pyris --rig rig2-2p --simulate` shows it with simulated tissue. The window is laid out like the widefield one: same
images with LUTs and pseudocolours, ROIs, ΔF/F or mean traces, live view during a recording, playback and the list of recordings.
What both windows share (top bar, problem strip, profiles, contrast) is described [here](widefield.md#look).

**Not yet run on a microscope.** The drivers were written from the published version (2020) of the present LabVIEW
program and tested against stand-ins. Both setups have `ready: false`, so they run simulated until the points in the to-do lists of
[rig2-2p](../rigs/rig2-2p/TODO.md) and [rig4-2p](../rigs/rig4-2p/TODO.md) are checked.

![Recording a time series](screenshots/twophoton_acquire.png)

What differs from the widefield window:

- **Laser and detectors**: PMT 1 (ch525) and PMT 2 (ch610). The channel in brackets also ends the file names; both names are in
  Settings, *Detectors*, and change after a restart. Wavelength and shutter of the tuneable laser, laser power (half-wave plate on a rotation stage, or
  a Pockels cell), gain and on/off of each PMT (its button is green while it is on, like those of the laser shutter and the opto laser), power of the opto laser. Too much power or gain is refused, not reduced.
- **Flip** (Settings, *Image view*): shows the images of both PMTs mirrored, left to right or top to bottom. **Only the view changes, never
  the saved files.** ROIs, thumbnail, playback, the map of the locations and the arrows of the stage follow the view, and "View flipped"
  stands above each image.
- **Optics**: the page of the widefield setups for this kind of microscope: primary dichroic, infrared blocker, splitter and emission
  filter of each PMT, two-photon spectra, a light path that shows what is lit now, and an assessment of excitation at the present
  wavelength (or one to plan with), collection, crosstalk, and what of the imaging and the opto laser reaches the PMTs. The filters
  shown at first are an example and are marked as such.
- **Opto stimulation**: the table of the widefield setups. Each event has a start time, pulse width, frequency, number of pulses and power;
  *Generate sequence* takes a list of times or a regular interval. The pulses run on the line clock of the scanner, by default with light
  only while the scanner turns round, so that the images stay free of it. The 637 nm laser has no scan head and lights the whole field; with
  one (Settings, General; simulated only so far) the page also has targets, drawn or taken from the ROIs, and sequences of targets.
  *Calibrate...* bleaches a grid of spots into a fluorescent slide, finds them in the image and fits the scan head to them; *Check aim* marks
  the centres of the targets and says how far off they are hit. Pulse times, frames and lines are in `_stim.csv`. The image on this page is the max projection of both channels, overlaid in their own
  pseudocolours.
- **Acquisition**: time series, z series, or both (whole stacks repeated, or a time series at each depth), with 1 to 4 piezo
  layers. Start, middle and stop each have a *set here* and a *go to* button. Laser power and PMT gain can follow the
  depth. Long recordings continue in a new file after 5 minutes, or the time you enter.
- **At several locations**: a table under the images with one line for each saved location. Tick those to record at and give each its own
  recording (time series, z series, repeated stacks, or a time series at each depth) with its duration or z start and stop, laser power and
  PMT gain; `15 to 25` follows the depth. z start and z stop are buttons: *Go to* the location, move to the depth, press the button. If the stage
  is not at that location, the program says so and asks first. *Record* sends the stage to one after the other, for as many rounds as you like. Each place gets
  its own stack ID and files, and its `.ini` (and `_acq.json`, if it is on) say which location it is and where it lies.
- **Piezo and lines**: number of piezo layers, amplitude (volts from the first to the last layer) and offset (volts of the first
  layer; with one layer the piezo is off and stands there). Volts outside the limits of the setup are refused. *Line offset* brings the
  two scan directions in line, by hand or with *Measure*, also during live view.
- **Monitor flicker**: the monitor in front of the animal is dark while pixels are recorded and lit while the scanner turns round, so that its
  light stays out of the images. *Flicker* runs until you switch it off, also between scans; *Dark* turns the monitor dark. The four times
  (lit, dark, lit, dark) are set as in Iris, or with *Calculate*. Not together with opto pulses yet. Not yet tried with a monitor.
- **Proportions**: the scanned field of 750 x 400 pixels is shown as a square, less the lines of the flyback: the image is 3.5 %
  lower than wide. The files keep their pixels.
- **Overlay** (above the images): both channels on top of each other in one image, each in its own colour and with its own contrast, in live view
  and while recording. Again: side by side. Off while fewer than two channels are ticked for the recording.
- **Record ticks** (above the images): only the ticked channels are saved. A channel without the tick stays on screen, with
  "Not saving" in grey above its image, and gets no `.bin`, `.ini` or reference image. It shows only what the scanner
  gives now; without live view or recording its image, histogram and traces are empty. The ticks cannot be changed during a
  recording, and all are set again when the program starts. Independent of the on/off button of the PMT.
- **Imaging region**: switched off on rig2-2p and rig4-2p, which always image and record the full field. With `scan.regions: true` in the
  `rig.yaml` it is drawn on the image, and a thumbnail shows it in the full field. Fewer lines are faster.
- **Flyback**: the lines in which the galvo flies back to the top (14 of 400 now) are only in the `.bin` files. They are not shown, and
  not in the reference images; `pyris.flyback_lines` in the `.ini` says how many to leave out in an analysis.
- **Stage**: position of every axis; a relative z that the button beside it sets to 0 anywhere without changing the origin; *Set origin*;
  and saved locations on a map. *Move with pyRIS* opens arrows as on a keyboard for x and y with the rotation beside them, and a pair for fine z
  (at the start 10 µm and 0.2 degrees a step). A small arrow beside a location
  says that it is above or below the present plane. **z is fine + coarse z.** Every *go to* moves x, y and fine z only, never the rotation; coarse z is
  only shown here and is moved at the microscope. To put the objective back after adding water: *keep this z*, lift with coarse z, lower it roughly,
  then *go to* the kept z. The distance that fine z may go by itself has a limit (500 µm).
  **Moving the stage with pyRIS is locked at first** (padlock): use only the physical controller, because both send on the same RS232 line and could garble
  each other's commands. This holds for the arrows, *Go to*, *Move there*, *Calibrate*, z series and recordings at several locations, and a real stage is then not
  connected at all, so its position is not shown. Settings, Stage, *Move the stage with pyRIS* allows it from the next start, once only one of the two can send.
  If the stage moves without an order from pyRIS (control box), it is stopped, and pyRIS moves it again only after *Take control*.
- **Mouse ID** (in Saved locations, then Enter): with it the origin, the saved locations and their reference images come from the folder of the mouse on the
  file server and are saved there, for all setups. pyRIS finds the user's folder; for a new mouse it asks first and then makes one. After the mouse
  was mounted again, find one location with its reference image: all others are then known too. If the mouse was not moved, press *Not moved*.
- **ROIs** drawn on the images (Acquire and Playback) show the activity of cells and are not saved. Click one to select it, move it with the mouse or
  the arrow keys (Shift: by 10 pixels) and delete it with the button or the Delete key.
- **Saved locations**: *Save here* keeps the position of the stage with the image on screen. The list shows the chosen location; it opens to choose another one
  and closes again. *Load* opens what was saved with a recording (`_rois.json` and `_ref_*.png`): its position, its reference image and its locations.
- **Find reference**, for the chosen location: *Measure shift* compares the live image with the reference at depths around the present
  one and says how far x, y and z are off, how much the tissue is turned, and how similar the images are. *Move there* makes
  this move and measures again. If no place is clearly the right one it says so. Once the reference is found, all other
  places of that file (its locations, the other recordings of that mouse and day) can be gone to directly.
  *Calibrate* is needed once: it measures how the image moves with the stage. The button is here only until that was done, later in Settings, *Stage*.
  *Show saved image* shows the image of the location in place of the live one, *Lay over live image* over it, in the colour opposite to that of each channel, so that it
  is white where they agree. *Measure shift* says how to move the stage from here to the best match, and which arrow button does it. With *Then check* beside *Go to*
  this is done after every one. The saved locations are not changed by it.
- **Laser power at the sample**: put a power meter under the objective and press *Measure* on the Laser power page, usually once on a day of
  recordings. The power goes up in steps of 5 % (the first step can be 20 % at most, to protect the sensor). A Thorlabs meter (the lab has a PM100D) is read directly, otherwise you type each reading. The log has every
  measurement with date, time, wavelength and meter. From then on the program shows mW, saves them with every recording and refuses more than the limit
  for animals (`power.max_power_mw`, now 75 mW). The Acquire page says when the power was not measured today.
- **PSF** (point spread function): with fluorescent beads of a known size, for a later deconvolution. *Show beads* scans a field that is 8 times
  smaller, *Measure PSF* takes a stack in fine z, finds the beads that lie alone and fits their width in x, y and z, with the size
  of the bead taken out. Each measurement is stored at once with its images, an averaged PSF as TIFF (opens in ImageJ with its size in µm) and as `.bin`, and all
  settings. The page lists all measurements and says when the last one was made; every recording names the PSF that was
  valid for it in its `_acq.json`.
- **Recording comes first**: live images and traces pause when frames wait to be saved; only the display skips frames. In the
  simulation 40 s at 60 Hz with all processor cores busy lost no frame.
- **Safety**: the shutter closes and the scanner parks on stop, on an error, when no image comes for 3 s, and when the program
  closes or dies.

![Time + z with both channels in one image](screenshots/twophoton_z_series.png)
![Opto stimulation of the whole field](screenshots/twophoton_opto.png)
![A reference found again, with the suggested move](screenshots/twophoton_find_reference.png)
