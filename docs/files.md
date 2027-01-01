# Files

**On this page:** [Where they are](#where-they-are) · [Another ending](#another-ending-for-the-raw-files) · [Widefield](#widefield) · [Two-photon](#two-photon) · [Fiber photometry](fiber.md#files) ·
[Lost frames](#lost-frames) · [PSF](#psf-measurements) · [Laser power](#laser-power) · [Compression](#compression) · [Stack IDs](#stack-ids) ·
[NWB files](#nwb-files) · [Checksums](#checksums) · [All files of a recording in one](#all-files-of-a-recording-in-one) · [Backup](#backup)

The files of the auxiliary recorder are described [with that program](auxiliary-and-vr.md#auxiliary-recorder), those of ephys
[there](ephys.md#files), those of the behaviour camera [on its page](behaviour-camera.md#files).

## Standard formats of a lab

A lab can enter its file formats once for all setups, under `formats` in `pyris/rigs/lab.yaml` of its [private settings](setups-and-devices.md#private-settings):

```yaml
formats:
  widefield: wid
  miniscope: wid
  two_photon: bin
  fibers: tif
  photometry: lvd
  auxiliary_recorder: lvd
  patch_clamp: dat
  electrodes: dat
  behaviour_camera: avi
  compressed_copy: none
  details_file: false
  nwb_file: false
```

| Entry | Page | Formats | Files that go with it |
|---|---|---|---|
| `widefield` | Imaging, widefield | `wid`, or `nwb`: [straight into NWB](#images-straight-into-nwb) | `.wii`, with `nwb` none |
| `miniscope` | Imaging, one-photon miniscope | `wid`, `nwb` | `.wii`, with `nwb` none |
| `two_photon` | Imaging, two-photon | `bin`, `nwb` | `.ini`, with `nwb` none |
| `fibers` | Imaging, fibers | `tif` | `_config.h5`, `_aux.h5` |
| `photometry` | Photometry with a detector | `lvd` | `.ach`, `_photometry.csv` |
| `auxiliary_recorder` | Auxiliary recorder | `lvd` | `.ach`, `.vrd` of the virtual reality |
| `patch_clamp` | Electrophysiology | `dat` | `.npy`, `.oebin` |
| `electrodes` | Electrophysiology: EEG, LFP, tetrodes, Neuropixels | `dat` | `.npy`, `.oebin`, `_DIs.npy`, `_DIt.npy` |
| `behaviour_camera` | Behaviour camera, *File format* | `avi`, `avi_finest`, `avi_coarse`, `eye` (uncompressed) | `_times.csv`, `_points.csv`, `.json` |
| `compressed_copy` | Settings, *Storage* | `none`, `zstd`, `gzip`: a lossless `.h5` beside the `.wid`, made while recording. Whether the `.wid` is deleted afterwards stays a setting of its own | |
| `details_file` | Settings, *Storage* | `true`, `false`: `_acq.json` with all details beside the movies | |
| `nwb_file` | Settings, *General* | `true`, `false`: one [NWB file](#nwb-files) of each recording, made after it. The raw files stay | |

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
- Without a lab-config: Settings, *General*, *File name prefix*. Enter the same on the Main and on all Aux computers, in each program, otherwise the *Data viewer*
  does not put their files together.
- Letters, digits and `-`, at most 30. Not a digit at the end, because the stack ID follows, and no `_` or `.`, because they begin what stands behind the stack ID.
- Recordings keep their names. The *Data viewer* opens those with any prefix. The stack IDs go on as before.

| Folder | What is in it |
|---|---|
| save folder of the Imaging page | the movies with their settings (`.wid` and `.wii`, `.bin` and `.ini`, `.tif` and `.h5`, or [`.nwb`](#images-straight-into-nwb) alone), and what is switched on in Settings, *Storage*: `_acq.json` and the compressed copy |
| folder for the details of recordings (`records_folder`; Settings, *General*) | everything else, in subfolders of 1000 stack IDs: `data/records/350/S1-T350012_rois.json` |

- **Each program has its own save folder**, on its Imaging or Record page: widefield, two-photon and the auxiliary recorder. It is kept with
  the setup or the user's profile. The line below it says at once if nothing can be written there, or if there is too little space.
- Before a recording (auxiliary recorder: when it starts to listen) pyRIS writes and deletes a small test file in every folder it needs. If
  that fails, or a file server does not answer within 15 s, nothing starts and no stack ID is used.
- Several programs may save to one folder: their files differ in the ending, and none writes over a file that is there.
- The folder for the details is `data/records` in the pyRIS folder unless you change it. It is on this computer only: *Primary backup* on the
  Recordings page copies it too, see [Backup](#backup).
- The data viewer finds the details from the name of the recording, and lists all of its files, also those in the folders of other computers.
- They are looked for only there, not beside the movies. The *Data viewer* without a setup finds them in the folder that you choose, also below it.

### Another ending for the raw files

`.wid`, `.bin`, `.lvd` and `.dat` (ephys) are the usual endings. A setup that was made in the start window can have one of its own, for example
`.raw`: Settings, *General*, *Ending of the raw files*, after a restart. In a rig file written by hand it is `raw_ending: raw`. Each program of a setup has
its own setting.

- Letters and digits. Endings of other files (`.h5`, `.json`, `.tif`, ...) are refused.
- Only the end of the name changes, not what is in the file. Programs that look for the usual ending do not find it.
- **Keep the settings file beside the raw file** (`.wii`, `.ini`, `.ach`, `.oebin`). Its ending stays, and it says which ending the raw file has. That is how the data
  viewer finds the recording, on every computer.
- If the settings file is lost, or the auxiliary recorder was cut off before it wrote one, give the raw file its usual ending: it can then be opened.
- Fiber movies stay `.tif`. The behaviour camera has a [word of its own](behaviour-camera.md#files) in its names.

### Recordings on the linked computers

The data viewer also shows what Main and Aux computers have saved on their own computers: images, ephys, auxiliary recordings with their trigger channels,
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
| `_ch525.wii`, `_ch610.wii` | settings: existing keys first, then mode, binning, LED, readout, trigger offset, frames saved, [filter and illumination](#filters-and-illumination). `Bits_per_pixel` only if the camera read with fewer than 16 |
| `_acq.json` | optional, off by default. Everything: schedule, ROI, board clock, devices, result of the frame checks |
| `.h5` | optional: a lossless compressed copy beside the `.wid`, verified against it. The Imaging page says when it is on |
| `_chXXX_frames.csv` | only when frames were lost. Per frame: camera counter (gaps are lost frames), arrival time, and whether it is a blank one in the place of a lost frame |
| `_chXXX_framelog.csv` | optional (Settings, *Storage*, *Save the details of each frame in a table*): on for new setups, off for those of the lab. One row for each frame: begin and end, camera counter, arrival, blank or not, saturated pixels, and how long the opto laser or another stimulation was on in it |
| `_stim.csv` | every laser pulse: time, target, galvo volts, power, and the frame of each camera |
| `_miniscope.csv` | only of a [miniscope](miniscope.md#files): per image its times, the orientation of the head, light, gain and focus |
| `_ch525-corrected.wid`, `.wii`, `.csv` | only if it was asked for in the data viewer: a [corrected copy](miniscope.md#corrected-copy) of a miniscope recording |
| `-aligned_ch525.wid`, `.wii`, `_frames.csv` | only if it was asked for in the data viewer: a [copy with all cameras the same way round](widefield.md#align-the-channels) |
| `_brain.json` | only with [Brain areas](widefield.md#brain-areas) in use: name, place and size of every region in pixels of the sensor (x to the right, y down, from the corner of the first pixel), lambda and bregma or ICV, µm per pixel, and how the first day was found |
| `_training.csv` | events of the [training](training.md#files) during a recording of the auxiliary recorder: trials, licks, water, air puffs |
| `_events.csv`, `_trigger_….py` | [behaviour events](triggers.md#files) of the auxiliary recorder: air puffs, water and events of your own, with the time of the trigger; and the scripts that were used as triggers |
| `_bonsai.csv` | messages from and to [Bonsai](bonsai.md#file) during the recording |
| `_harp.csv` | inputs and camera triggers of a [Harp Behavior board](harp.md#inputs), with the time of its own clock |
| `_inputs.csv` | the same of a [microcontroller](microcontrollers.md#inputs) |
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
| `_framelog.csv` | optional (Settings, *Storage*, *Save the details of each frame in a table*): on for new setups, off for those of the lab. One row for each frame: begin and end, blank or not, scans averaged, stage, depth, piezo, laser power, wavelength and shutter, gain of the PMTs, saturated pixels, light of the opto laser. See [two-photon.md](two-photon.md#details-of-each-frame) |
| `_rois.json` | saved locations, stage position and mouse |
| `_ref_ch525.png`, `_ref_ch610.png` | the mean image of each channel (and piezo layer), as 16-bit PNG |
| `_stim.csv`, `_opto.yaml` | only with opto stimulation: every pulse with its time, frame and line; the plan |

**The `.ini` file** has the existing keys as before. Those of pyRIS start with `pyris.`:

- the stage position, and the location if it was one of several
- whether the view was flipped (the pixels in the file never are)
- the emission filter of the channel, see [Filters and illumination](#filters-and-illumination)
- at the end `pyris.scan.*`, all settings of the scan: region, rates, layers, gains, laser power, and for a z series its depths with the power
  and gain at each
- for a laser whose pulses per second are entered: `pyris.laser_pulse_nj` at the surface and `laser_pulse_mhz`; with an attenuation length also `laser_pulse_nj_at_focus` (an estimate),
  `attenuation_um` and `depth_below_surface_um`
- if the pulses of the laser were the clock: `pyris.laser_clock_mhz`, as counted before the scan
- `pyris.scan.turn_recorded_us`, if a part of the turns of the mirror was recorded: the outer pixels had more light then
- `pyris.scan.pmt_by_hand`: what somebody entered for detectors that pyRIS does not set

In MATLAB: `ini = readini(file); ini.pyris.scan`

**z series in calliope.** With `FPGA.framesperzstep` above 0 calliope takes a file as a z series and divides it into depths of
`FPGA.framesperlayer` frames. With piezo layers that number includes the frames of all layers, because calliope then reads the file as if it
had one layer: its mean images mix the layers. It needs at least 5 depths. Files of pyRIS from before this key was added need the line `FPGA.framesperlayer="..."` with the
number of `FPGA.framesperzstep` (times `piezo.nbrlayers`) in a copy of their `.ini`.

## Filters and illumination

Every channel of a widefield and of a two-photon recording says with which filter and light it was made, as entered in
[Settings, *Filters*](window.md#filters-and-illumination):

| `.wii`, and images straight in NWB | `.ini` | Value |
|---|---|---|
| `Emission_filter_nm` | `pyris.emission_filter_nm` | middle of the band in nm, `none` without a filter, `not entered` |
| `Emission_filter_width_nm` | `pyris.emission_filter_width_nm` | width of the band in nm, `none` without a filter, `not entered` |
| `Illumination_nm` | `pyris.wavelength_nm`, the imaging laser | light in nm, `not entered` |
| `Filters_confirmed` | `pyris.filters_confirmed` | `yes` if the user of this recording had confirmed the values, otherwise `no`: then they are those that pyRIS took from the name of the channel and from the LED, or what somebody else entered |

`Illumination` in the `.wii` is an older key with another meaning: how the LEDs are timed.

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
- **First number:** 350000 in an empty folder (`stack_id_first`, the same for all setups). A lab can enter another one [under `enforce`](setups-and-devices.md#what-to-enforce).
- **NAS not reachable:** if the folder cannot be reached or does not answer within 15 s, no recording starts. pyRIS does not make the
  folder itself, and there are no spare numbers on the computer yet.
- **Not used:** a number that was taken but not used stays unused.
- **Test numbers:** without a folder, and always with simulated devices, pyRIS counts from 1, only for that computer
  (`data/stackid_test`). The Imaging page then says "Test stack IDs".

### For an auxiliary program

A program that records along, a [listener](ephys.md#main-and-listener), finds the stack IDs of the running recording in `current_stackid.json` in the
[shared folder of the Main](setups-and-devices.md#main-and-aux-on-several-computers) (`data/shared/<setup>/`), one for each file so far:

```
{"stack_ids": [350000, 350001], "recording": "S1-T350000", "setup": "rig1-wf-2c", "file_min": 5.0, "written": "2026-12-22T22:31:04.512+01:00"}
```

- The first number is there before the start trigger rises for the first time, each next one before it rises again. So the n-th rise
  belongs to the n-th number.
- `written` tells a new file from that of an earlier recording.
- `file_min` is the length of a file in minutes, 0 if the recording stays in one file. The next number is written a minute before it is needed, or half a file.
  The two-photon programs do not have it: they write the next number when a file begins.
- Open the file only briefly. If pyRIS cannot write it, the recording goes on with a warning.

## Backup

On the page *Recordings*, below the list, in the windows of Main and Aux computers. It includes the details from the other folder, such as
`_stim.csv` and `_estim.csv` with the pulses that were given, in every way of backing up. Choose who makes the backup and which recordings: made today, the last 7 days, all in the save folders, or
by stack ID (`350012, 350020-350031`).

| Backup by | What is copied | Where to |
|---|---|---|
| Calliopy with ExpLog (usual) | only recordings that are in the ExpLog | user and mouse of the ExpLog |
| Calliopy without ExpLog | all chosen recordings | user and mouse as pyRIS knows them |
| pyRIS alone | all chosen recordings, for labs without Calliopy | the same |

- **Usually pyRIS calls Calliopy:** *Primary backup* calls its `primary_backup`, *Check backup* its `check_backup`, and what they log is shown in pyRIS while they run. As long as Calliopy or these
  functions are not found, pyRIS makes the backup itself, and the page and the log say so. Calliopy is used as soon as it has them, without any change here. Who never wants Calliopy chooses
  *pyRIS alone* under *Backup by*, which is kept in the profile.
- **A lab can enforce Calliopy** (`enforce_calliopy: true` in Lab-Config): then *pyRIS alone* is not offered. If Calliopy or its functions are
  missing, the buttons ask to check that Calliopy is configured correctly (`calliopy_python`, `explog`). *Check again* looks for it once more and goes on if it is there. Until then nothing is copied.
- The log shows what Calliopy or pyRIS does, with a dot after each line: green is done, yellow a warning, red an error. All errors are written once more at the end.
- **A recording comes first:** while pyRIS records anything on this computer, all of it stands still.
- **Before closing,** pyRIS asks if recordings of the last 7 days are not backed up: *Back up, then close*, *Close without backup*, or *Cancel*. It does not ask for simulated devices,
  when only the profile is changed, or if nothing can be copied: no storage path, or an enforced Calliopy that is missing.

### Lab-Config

Calliopy and pyRIS read the same settings of the lab: `pyris/rigs/lab.yaml` in Lab-Config, the folder with the private settings of the lab
([more](setups-and-devices.md#private-settings)).

| Entry | Meaning |
|---|---|
| `enforce_calliopy` | `true`: only Calliopy makes the backup, never pyRIS itself |
| `storage_path` | where pyRIS itself copies to: a folder on a server, or a list of them. They must exist. Calliopy gets it too, but can do without |
| `backup_by` | `explog` (usual), `calliopy` or `pyris`. A user can choose another one on the page |
| `explog` | the ExpLog as an SQLite file. Empty: the Python package `calliopy_config` of Lab-Config connects to it |
| `calliopy_python` | the Python that has Calliopy. Empty: `.venv` in Lab-Config, else that of pyRIS |

If there is no Lab-Config, *Choose lab-config…* on the page, as in the start window, chooses its folder or makes it from a template with all of these entries as examples.
With a common Lab-Config on a server enter `calliopy_python`: an `.venv` there is not looked for.

### Where the recorded data are

`data/recorded_data.json` in the folder of pyRIS lists every program of the setup, Main and Aux computers, with all folders it saves into and what is in them. pyRIS keeps it up to date;
*Recorded data…* shows it. This is the one place where Calliopy looks. All files of a recording begin with `file_prefix` and the stack ID, whatever their format. `"here": false` is a
program on another computer: each computer backs up its own files, because the other one may be recording.

pyRIS calls `calliopy.backup.primary_backup` and `calliopy.backup.check_backup`; what they get is described in
[calliopy_backup.py](../src/pyris/engine/calliopy_backup.py). As long as Calliopy does not have them, the page says so.

### pyRIS alone

After `primary_backup` and `check_backup` of the lab's MATLAB code.

- **Primary backup** copies all files of these recordings on this computer, details included, to every backup folder, as `<user>/<mouse>/S1-T350012_ch525.wid`.
  The log says what is done while it runs. *Stop* ends it; the next backup goes on from there.
  - It first checks that there is enough space, with the reserve of the setup.
  - A file gets its name only when its copy is complete and, with *Compare whole files*, was read again and is the same by its [checksum](#checksums), of the kind that the user has chosen.
  - Nothing in the backup is written over. If a file of that name has something else in it, the log says so in an ERROR line.
- **Check backup** changes nothing. For every file it says whether it is missing in a backup folder, differs (size, content, time), is in the folder of
  another user or mouse, or is there more than once. For stack IDs that you enter it also lists what is only in the backup, and what has a single copy left.
- **User and mouse** come from the file of the [stack ID](#stack-ids), which has had the mouse ID since these buttons exist, else from `_acq.json` or `_rois.json`.
  Without them the folder is `no_user` or `no_mouse_ID`, and the log warns. If the ePhys is main, the file of the stack ID does not have them.
- **A mouse of somebody else:** if the backup has the folder of the mouse under another user, the files go there, and the log says so. If several other users have
  a mouse of that name, they go to the user who recorded, with a warning.
- **All computers of a setup, from any of them:** the button also asks the other computers that belong to the setup (Main and Aux computers, see
  [Pages and computers](setups-and-devices.md#pages-and-computers)) to do the same with their files, in the same way (also with Calliopy), and its log shows what they do. Everything with the same stack
  ID comes to the same folder.
  - Each computer copies its own files, when it does not record. pyRIS has to be open there. If it is not, the log says so, and that
    part is done when it is opened within 7 days.
  - They reach each other by small files in `.pyris_backup` in the first folder of `storage_path`, or if Lab-Config has none, in the
    [shared folder of the Main](setups-and-devices.md#main-and-aux-on-several-computers). Without either, and for simulated setups, only the computer with the button does something.
- **Images that ended too early:** Check backup compares the size of `.bin` and `.lvd` of each recording in the backup. If the `.bin` is at most 5 times as large,
  but not in all recordings of the same mouse and day, it is an error. The MATLAB code compared the recordings of one experiment, which pyRIS does not know yet
  ([issue 354](https://github.com/KellerLabFMI/pyRIS/issues/354)).
- Recordings that were started by hand and have no stack ID are not included.
- **The backup folders** are `storage_path` in the lab's private `pyris/rigs/lab.yaml`, one or several. If there is none, the buttons ask for a folder, which then holds for this computer
  (`data/backup_storage.json`) until Lab-Config has one. Without a folder nothing is copied.
- **Combined files,** everything with one stack ID: `S1-T350012.nwb` is always copied, beside the separate files, because these may be deleted on the computer later. One that was made again
  takes the place of the older copy, unless it is smaller. `S1-T350012.h5` is prepared, but locked until that format is in use.

## Who recorded what

Several programs record under one stack ID, each on its own computer and into its own folder. Each leaves two small files in a folder that all setups share
(`notes_folder` in the lab's private `rigs/lab.yaml`, see [private settings](setups-and-devices.md#private-settings); the public file has a dummy):

```
<folder>/350/350012/rig4-2p_imaging_in.json     it takes part; the imaging program also says which auxiliary recorder, ephys and behaviour camera belong to the setup
<folder>/350/350012/rig4-2p_imaging_out.json    its files are closed: names, folder, sizes, [checksums](#checksums), and problems
```

- **Only `_in`:** the program has not finished, for instance because it was ended.
- **Never in the way:** the notes are written by a thread of their own. Files are read for their checksums only while nothing is recorded on that computer.
- **NAS not reachable:** the notes wait in `data/recording_notes/waiting`, and are sent later, if need be with the next recording after a restart.
- **Simulated devices:** the notes stay on the computer, in `data/recording_notes/test`.

## NWB files

A setup [made in pyRIS](setups-and-devices.md#adding-a-setup) works with [NWB](https://nwb.org) from the start. The setups in `rigs/` keep their files as they are,
and the two settings below are not shown there; `nwb: true` in the `rig.yaml` of a setup switches both on.

### Images straight into NWB

Each channel is recorded into one file that needs no other beside it: `S1-T350012_ch525.nwb`, instead of `.wid` and `.wii`, or `.bin` and `.ini`. Settings, *Storage*,
*Record images straight into NWB* changes it.

- **What is in it:** the images, and in `general/pyris/settings` everything that the `.wii` or `.ini` says. If images were lost, `general/pyris/frames` says which.
- **As fast as the usual files:** the file is made with room for all images before the first one comes. During the recording only the images are written.
- **After a crash** the file opens with all images that were written. Beside a file that is not closed yet there is a small `.nwb.places`.
- **Images are [image, line, pixel]**, as the camera or the scanner gives them, and the dimensions are labelled so. NWB has [image, x, y]: a program that does not look at the
  labels shows them mirrored at the diagonal. In the file of the whole recording, below, they are turned.
- **A name with a number at its end** (`_ch525_2.nwb`) has the images that were more than planned. The data viewer shows both as one movie.
- **Windows** reserves the room for all planned images when the file is made. What is not used is given back at the end.
- The lab's MATLAB functions for `.wid` and `.bin` do not read these files; `h5read` does. Fiber recordings are not recorded into NWB.

### One file of the whole recording

Such a setup also gets one file of each recording in the format of [Neurodata Without Borders](https://nwb.org),
`S1-T350012.nwb`, in the save folder. Programs that read NWB open it, and so does the data viewer. Settings,
*General* changes it for a setup.

- **When:** after the recording. Signals, videos and images are recorded into files of their own first.
  Until it is complete it is called `.nwb.partial`.
- **What is in it:** images, signals and pulses with their times, and every original file, losslessly compressed. A video (`.avi`) stays beside it.
- **Photons, fibre photometry and the EEG of people** have [types of their own](#photons-fibre-photometry-and-the-eeg-of-people) in it, with a description of every field.
- **Checked before it gets its name:** pyRIS reads it back and compares every original by its [checksum](#checksums). If one differs, there is no file, and pyRIS says so.
- **The raw files stay,** so a recording may need up to twice the space.
- **Recording comes first:** nothing is made while something is recorded on this computer. It goes on afterwards, also after a restart.
- **Aux computers:** it waits up to 10 min for their files. What comes later, up to a day, is added: the file is made again.

### Photons, fibre photometry and the EEG of people

NWB itself has no type for photons with their arrival times. pyRIS uses its own types there, and a published one for photometry. Their definitions are written into each file, so
any program that reads NWB can read and explain them without pyRIS. The same is in the `.h5` of `pyris-combine`.

| Recording | In the file | Type |
|---|---|---|
| Lifetimes (FLIM) | `acquisition/photons`: for each photon the number of its laser pulse, its arrival time after the pulse and its detector; also the marker pulses of the scanner | `PhotonArrivals` (pyRIS) |
| | `processing/ophys/decays_<channel>`: photons of each pixel in each step of the arrival time [image, x, y, step]; in a z series for each depth | `LifetimeDecays` (pyRIS) |
| Fibre photometry | the trace of each light or fibre, linked to a table with fibre, light, wavelength and detector | `FiberPhotometryResponseSeries` ([ndx-fiber-photometry](https://pypi.org/project/ndx-fiber-photometry/)) |
| EEG of a person | the EEG, linked to the table of electrodes with their labels (Fp1, Cz), and the reference and ground. Other inputs of the amplifier are beside it | `ScalpElectricalSeries` (pyRIS), a kind of `ElectricalSeries` |

What pyRIS was not told, such as the emission filter of a photometry, is "not entered" or NaN. In Python, with nothing but `pynwb`:

```python
from pynwb import NWBHDF5IO
nwb = NWBHDF5IO("S1-T350012.nwb", "r", load_namespaces=True).read()
photons = nwb.acquisition["photons"]
arrival_s = photons.arrival_step[:] * photons.arrival_step__resolution   # rows with source 64 or more are markers, not photons
decays = nwb.processing["ophys"]["decays_ch525"].data[:]                 # [image, x, y, step]
```

### Check it again, and delete the separate files

1. Open the recording in the data viewer. Under *Files of this recording*, press *Check NWB file*.
2. Choose BLAKE3, SHA-256 or both, and press *Check*. Every original is taken out of the NWB file and compared with its checksum and with the separate file beside it.
3. The log shows each file with its size, checksum and `same` or `DIFFERENT`. It is also kept in `S1-T350012_check.log`, as is every check that pyRIS makes by itself.
4. If you want to delete the separate files: *Choose backup*, the copy of the NWB file on another drive, press *Check* again, then *Delete separate files*. pyRIS never does it
   by itself.

- **It can be pressed only** after a check in which everything was the same, also the backup, and if nothing of another computer is missing in the NWB file.
- **What goes:** the files in the same folder that are in the NWB file. The small `_acq.json`, videos, files on other computers and those in the folder for the details stay. A file that has changed
  since the check stays, too.
- **Afterwards** the data viewer shows the NWB file. `pyris-combine --restore` makes the separate files again.
- **Setups of the lab** do not have this button.

## Checksums

A checksum shows whether a file is still what it was. Each new user is asked once which kind to use. It holds for all setups, and can be changed under the profile
button, *Checksums*.

| | |
|---|---|
| **BLAKE3** (usual) | the fastest |
| **SHA-256** | slower, but Windows can check it without pyRIS: `certutil -hashfile <file> SHA256` |
| **both** | slowest: two independent checks of every file |

Every checksum is saved with its kind. So files stay checkable after a change.

## All files of a recording in one

`pyris-combine` puts the files of one stack ID, from all computers, into one `.h5` file with the layout of [NWB](https://nwb.org). It is started by hand, and the
originals stay as they are. It also takes recordings of the LabVIEW programs, whose files have the same formats.

```
uv run pyris-combine S1-T350012 <folder> <folder> ...      # makes S1-T350012.h5 in the first folder, or in --out
uv run pyris-combine --check S1-T350012.h5                 # can every original still be made of it? --checksum both: by both kinds
uv run pyris-combine --restore S1-T350012.h5 --out <folder>
```

- **As NWB for other programs:** `--nwb` makes the [NWB file](#nwb-files), with the images in it.
- **The images of the microscope** (`.wid`, `.bin`, `_ch525.nwb`) stay files of their own, to be deleted as before once their Adata file is made and checked. The `.h5` has their name,
  checksum and the time of every image, also when they are gone. With `--images` they are put into it, losslessly compressed.
- **Nothing is lost:** every other original comes out of the file again, byte for byte. This is tried before the file gets its name; until then it ends in `.h5.partial`.
- **One clock:** time 0 is the start trigger, by the clock of the images. Nothing is resampled: every signal keeps its samples, and gets a start and a rate in the time of
  the images, as in the data viewer. How it was found is in `general/pyris/clocks`.
- **Where things are:** images, signals and digital inputs in `acquisition`, pulses in `stimulus`, the originals and all that NWB has no place for in `general/pyris`
  (`engine/combine.py` says what is where). Images are [image, x, y], as NWB has them.
- **Videos** (`.avi`) are compressed already. They stay a file of their own beside the `.h5`, which has their name, checksum and the time of every image.
- **Something is missing:** it says so, also in the file (`general/pyris/about`). With `--again` the file is made anew, but never if it holds a file that is not in the folders any more.
- **Two different files with one name,** or raw data that have changed since their program closed them: it stops.
- **Recordings of the older programs:** images of Iris get their times from the galvo signal in the `.lvd`, an EEG of Open Ephys from the sync pulses, and images that a pco
  camera has lost are found by its counter. What could not be found out is said at the end, and in the file.
- **MATLAB** reads the file without anything. Only with `--codec zstd`, which is faster, it needs the folder of `pyris-compress --plugin-path` for the images.
- **Checksums:** `--checksum sha256` or `both`. A file keeps the kind that its program has noted, too. Each check is added to `S1-T350012_check.log`.
- The data viewer does not open the `.h5` yet, only the `.nwb`.
