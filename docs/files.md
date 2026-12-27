# Files

**On this page:** [Where they are](#where-they-are) · [Another ending](#another-ending-for-the-raw-files) · [Widefield](#widefield) · [Two-photon](#two-photon) · [Fiber photometry](fiber.md#files) ·
[Lost frames](#lost-frames) · [PSF](#psf-measurements) · [Laser power](#laser-power) · [Compression](#compression) · [Stack IDs](#stack-ids)

The files of the auxiliary recorder are described [with that program](auxiliary-and-vr.md#auxiliary-recorder), those of ePhys
[there](ephys.md#files), those of the behaviour camera [on its page](behaviour-camera.md#files).

## Standard formats of a lab

A lab can enter its file formats once for all setups, under `formats` in `pyris/rigs/lab.yaml` of its [private settings](setups-and-devices.md#private-settings):

```yaml
formats:
  widefield: wid
  two_photon: bin
  fibers: tif
  photometry: lvd
  auxiliary_recorder: lvd
  patch_clamp: dat
  electrodes: dat
  behaviour_camera: avi
  compressed_copy: none
  details_file: false
```

| Entry | Page | Formats | Files that go with it |
|---|---|---|---|
| `widefield` | Imaging, widefield | `wid` | `.wii` |
| `two_photon` | Imaging, two-photon | `bin` | `.ini` |
| `fibers` | Imaging, fibers | `tif` | `_config.h5`, `_aux.h5` |
| `photometry` | Photometry with a detector | `lvd` | `.ach`, `_photometry.csv` |
| `auxiliary_recorder` | Auxiliary recorder | `lvd` | `.ach`, `.vrd` of the virtual reality |
| `patch_clamp` | Electrophysiology | `dat` | `.npy`, `.oebin` |
| `electrodes` | Electrophysiology: EEG, LFP, tetrodes, Neuropixels | `dat` | `.npy`, `.oebin`, `_DIs.npy`, `_DIt.npy` |
| `behaviour_camera` | Behaviour camera, *File format* | `avi`, `avi_finest`, `avi_coarse`, `eye` (uncompressed) | `_times.csv`, `_points.csv`, `.json` |
| `compressed_copy` | Settings, *Storage* | `none`, `zstd`, `gzip`: a lossless `.h5` beside the `.wid`, made while recording. Whether the `.wid` is deleted afterwards stays a setting of its own | |
| `details_file` | Settings, *Storage* | `true`, `false`: `_acq.json` with all details beside the movies | |

- Where only one format stands, pyRIS can write no other one yet. The entry then changes nothing, and keeps the lab at this format when there is a choice later.
- An ending of its own for the raw file, with the same content: `widefield: {format: wid, ending: raw}`. Not for `tif`, `avi` and `eye`, which other
  programs open by their ending. A version of pyRIS that cannot do it yet says so in the start window.
- An entry counts from the next start of pyRIS on, for every setup that has the setting. It comes before Settings and profiles, and the input is locked.
- What is not entered stays the choice of each user. A setup with the setting in its own private `rig.yaml` keeps that one.
- A value that does not exist is told when pyRIS starts. An entry that this version does not know is not used, and the start window says so.

## Where they are

All files of one recording share the name `S1-T<stackID>`.

**Another prefix than `S1-T`:** enter it once for all setups in `pyris/rigs/lab.yaml` of the lab's [private settings](setups-and-devices.md#private-settings):

```yaml
file_prefix: 'Mouse-'     # Mouse-350012_ch525.wid
```

- It counts from the next start of pyRIS on, on every computer that reads this lab-config. It then comes before Settings and profiles, where it can no longer
  be changed. A setup with a `file_prefix` in its own private `rig.yaml` keeps that one.
- Without a lab-config: Settings, *General*, *File name prefix*. Enter the same on the Main and on all Listeners, in each program, otherwise the *Data viewer*
  does not put their files together.
- Letters, digits and `-`, at most 30. Not a digit at the end, because the stack ID follows, and no `_` or `.`, because they begin what stands behind the stack ID.
- Recordings keep their names. The *Data viewer* opens those with any prefix. The stack IDs go on as before.

| Folder | What is in it |
|---|---|
| save folder of the Imaging page | the movies with their settings (`.wid` and `.wii`, `.bin` and `.ini`, or `.tif` and `.h5`), and what is switched on in Settings, *Storage*: `_acq.json` and the compressed copy |
| folder for the details of recordings (`records_folder`; Settings, *General*) | everything else, in subfolders of 1000 stack IDs: `data/records/350/S1-T350012_rois.json` |

- **Each program has its own save folder**, on its Imaging or Record page: widefield, two-photon and the auxiliary recorder. It is kept with
  the setup or the user's profile. The line below it says at once if nothing can be written there, or if there is too little space.
- Before a recording (auxiliary recorder: when it starts to listen) pyRIS writes and deletes a small test file in every folder it needs. If
  that fails, or a file server does not answer within 15 s, nothing starts and no stack ID is used.
- Several programs may save to one folder: their files differ in the ending, and none writes over a file that is there.
- The folder for the details is `data/records` in the pyRIS folder unless you change it. **It is on this computer only: include it in the
  backup**, or enter one on the file server.
- The data viewer finds the details from the name of the recording, and lists all of its files, also those in the folders of other computers.
- Older recordings have these files beside the movies and are read as they are.

### Another ending for the raw files

`.wid`, `.bin`, `.lvd` and `.dat` (ePhys) are the usual endings. A setup that was made in the start window can have one of its own, for example
`.raw`: Settings, *General*, *Ending of the raw files*, after a restart. In a rig file written by hand it is `raw_ending: raw`. Each program of a setup has
its own setting.

- Letters and digits. Endings of other files (`.h5`, `.json`, `.tif`, ...) are refused.
- Only the end of the name changes, not what is in the file. Programs that look for the usual ending do not find it.
- **Keep the settings file beside the raw file** (`.wii`, `.ini`, `.ach`, `.oebin`). Its ending stays, and it says which ending the raw file has. That is how the data
  viewer finds the recording, on every computer.
- If the settings file is lost, or the auxiliary recorder was cut off before it wrote one, give the raw file its usual ending: it can then be opened.
- Fiber movies stay `.tif`. The behaviour camera has a [word of its own](behaviour-camera.md#files) in its names.

### Recordings on the linked computers

The data viewer also shows what Main and Listeners have saved on their own computers: images, ePhys, auxiliary recordings with their trigger channels,
stimulation, behaviour camera. Files with the same stack ID are shown together, whichever computer has them; a channel that both have is taken
from this one. The programs find each other through the *File with the running stack ID*, which they share already.

**Only the stack ID that you click is loaded**, from all computers. For the list only the names of the files are read, and with `_acq.json` which files belong
together. With linked computers nothing is opened by itself. A click on another stack ID ends what is still being read of the one before.

*Include linked computers*, below the list of recordings, switches this on and off. The choice is kept with your profile. Folders that you
entered yourself in Settings are read in both cases.

**To do once on each computer:** share its save folder in Windows (right click on the folder, *Properties*, *Sharing*). Permission to read is enough. For
the details of the recordings (events, ROIs, frame lists) share the folder for the details too. Folders on a file server need nothing.

- The line beside the box says which computers are read, and what is wrong: a folder that is not shared, or a computer that does not answer. Hold the mouse over it for details.
- pyRIS must have been started once on the other computer since this version. Later it can be closed there; the computer has to be on.
- **A recording comes first:** while one of the linked computers records, nothing is read from any of them: no images, no signals, no lists. The line beside the box says so, and a recording that
  is opened then waits. *Record* tells it to the others as soon as it is pressed. What is being read at that moment ends within a few tenths of a second.
- Files on the other computer are only read, never changed.

## Widefield

| File | Content |
|---|---|
| `_ch525.wid`, `_ch610.wid` | the movies, byte for byte the existing lab format (`load_wid_data` reads them). With pco cameras the first 14 pixels hold the BCD time stamp; a Prime 95B has none |
| `_ch525.wii`, `_ch610.wii` | settings: existing keys first, then mode, binning, LED, readout, trigger offset, frames saved. `Bits_per_pixel` only if the camera read with fewer than 16 |
| `_acq.json` | optional, off by default. Everything: schedule, ROI, board clock, devices, result of the frame checks |
| `.h5` | optional: a lossless compressed copy beside the `.wid`, verified against it. The Imaging page says when it is on |
| `_chXXX_frames.csv` | only when frames were lost. Per frame: camera counter (gaps are lost frames), arrival time, and whether it is a blank one in the place of a lost frame |
| `_stim.csv` | every laser pulse: time, target, galvo volts, power, and the frame of each camera |
| `_brain.json` | only with [Brain areas](widefield.md#brain-areas) in use: name, place and size of every region in pixels of the sensor (x to the right, y down, from the corner of the first pixel), lambda and bregma or ICV, µm per pixel, and how the first day was found |
| `_training.csv` | events of the [training](training.md#files) during a recording of the auxiliary recorder: trials, licks, water, air puffs |
| `_events.csv`, `_trigger_….py` | [behaviour events](triggers.md#files) of the auxiliary recorder: air puffs, water and events of your own, with the time of the trigger; and the scripts that were used as triggers |
| `_estim.csv` | pulses of ECT, TMS, DBS, transcranial, tTIS and tDCS stimulation and your own modules: module, line, begin and end, shape, volts (µA through an electrode), frame. See [Stimulation](stimulation.md#what-is-saved) |
| `_opto.yaml`, `_galvo_calibration.yaml` | the stimulation plan and the calibration used |

## Two-photon

One pair of `.bin` and `.ini` per channel, in the format of the present program.

| File | Content |
|---|---|
| `_ch525.bin`, `_ch610.bin` | the movies, with the lines of the flyback |
| `_ch525.ini`, `_ch610.ini` | settings, see below |
| `_acq.json` | optional, off by default. Everything: plan, changes during the recording, depths, laser power and gain, stage positions, devices, result of the frame checks |
| `_frames.csv` of each movie | only when frames were lost: which ones. A blank frame is in the place of each, so the times stay right |
| `_rois.json` | saved locations, stage position and mouse |
| `_ref_ch525.png`, `_ref_ch610.png` | the mean image of each channel (and piezo layer), as 16-bit PNG |
| `_stim.csv`, `_opto.yaml` | only with opto stimulation: every pulse with its time, frame and line; the plan |

**The `.ini` file** has the existing keys as before. Those of pyRIS start with `pyris.`:

- the stage position, and the location if it was one of several
- whether the view was flipped (the pixels in the file never are)
- at the end `pyris.scan.*`, all settings of the scan: region, rates, layers, gains, laser power, and for a z series its depths with the power
  and gain at each

In MATLAB: `ini = readini(file); ini.pyris.scan`

**z series in calliope.** With `FPGA.framesperzstep` above 0 calliope takes a file as a z series and divides it into depths of
`FPGA.framesperlayer` frames. With piezo layers that number includes the frames of all layers, because calliope then reads the file as if it
had one layer: its mean images mix the layers. It needs at least 5 depths. Files of pyRIS from before this key was added need the line `FPGA.framesperlayer="..."` with the
number of `FPGA.framesperzstep` (times `piezo.nbrlayers`) in a copy of their `.ini`.

## Lost frames

- After a recording, a window warns of lost frames. The `_frames.csv` files above say which ones.
- While a recording runs, the numbers of lost frames are also in a temporary file, `data/lost_frames/S1-T<stackID>.txt` in the pyRIS folder
  (widefield: one per camera, `..._camera0.txt`). It is deleted once the recording is complete.
- A temporary file that is still there belongs to a recording during which the program or the computer was cut off. If it is empty, no frame
  had been lost until then.

## PSF measurements

Each has a folder of its own, `data/psf/<date>_<time>` (Settings, *PSF*).

| File | Content |
|---|---|
| `psf_measured.tif` | average of the beads, still with the size of the bead in it |
| `psf_fitted.tif` | the fitted Gaussian, without the size of the bead |
| `.bin` with `.ini` of both | the same for `load_bin`, one frame per depth. Whole numbers: divided by `pyris.scale` they give the values of the TIFF |
| `stack_<channel>.tif` | the raw images |
| `psf.json` | the measurement and its settings |

`psf_log.csv` beside the folders has one line per measurement.

## Laser power

Measured powers are in `data/laser_power` (Settings, *Power meter*): one `.json` per measurement, and `laser_power_log.csv` with a line for
every reading (date and time, wavelength, percent, mW).

## Compression

Compress widefield movies afterwards, or restore a `.wid`:

```
uv run pyris-compress D:\RawData\<user>\AB_260101_001 --codec zstd
uv run pyris-compress --to-wid file.h5
uv run pyris-compress --plugin-path     # folder for MATLAB's HDF5_PLUGIN_PATH (zstd codec)
```

## Stack IDs

Every setup takes its numbers from one folder on the NAS, `stack_id_folder` in the setup's file in the
[private settings](setups-and-devices.md#private-settings):

```
<folder>/350/350000.json ... 350999.json
<folder>/351/351000.json ...
```

> **Never delete these files**, or numbers are given out again. All setups must use the same folder, not synchronised copies of it.

- **No number twice:** taking a number is creating its file, which the NAS allows only once per name. No lock can be left behind. The file
  says which setup, computer and user took the number, and when.
- **First number:** 350000 in an empty folder (`stack_id_first`, the same for all setups).
- **NAS not reachable:** if the folder cannot be reached or does not answer within 15 s, no recording starts. pyRIS does not make the
  folder itself, and there are no spare numbers on the computer yet.
- **Not used:** a number that was taken but not used stays unused.
- **Test numbers:** without a folder, and always with simulated devices, pyRIS counts from 1, only for that computer
  (`data/stackid_test`). The Imaging page then says "Test stack IDs".

### For an auxiliary program

A program that records along, a [listener](ephys.md#main-and-listener), finds the stack IDs of the running recording in `current_stackid.json` in the
[shared folder of the Main](setups-and-devices.md#main-and-listeners-on-several-computers) (`data/shared/<setup>/`), one for each file so far:

```
{"stack_ids": [350000, 350001], "recording": "S1-T350000", "setup": "rig1-wf-2c", "file_min": 5.0, "written": "2026-12-22T22:31:04.512+01:00"}
```

- The first number is there before the start trigger rises for the first time, each next one before it rises again. So the n-th rise
  belongs to the n-th number.
- `written` tells a new file from that of an earlier recording.
- `file_min` is the length of a file in minutes, 0 if the recording stays in one file. The next number is written a minute before it is needed, or half a file.
  The two-photon programs do not have it: they write the next number when a file begins.
- Open the file only briefly. If pyRIS cannot write it, the recording goes on with a warning.
