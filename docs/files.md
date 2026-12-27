# Files

**On this page:** [Where they are](#where-they-are) · [Widefield](#widefield) · [Two-photon](#two-photon) · [Fiber photometry](fiber.md#files) ·
[Lost frames](#lost-frames) · [PSF](#psf-measurements) · [Laser power](#laser-power) · [Compression](#compression) · [Stack IDs](#stack-ids) · [Backup](#backup)

The files of the auxiliary recorder are described [with that program](auxiliary-and-vr.md#auxiliary-recorder), those of ePhys
[there](ephys.md#files), those of the behaviour camera [on its page](behaviour-camera.md#files).

## Where they are

All files of one recording share the name `S1-T<stackID>`.

| Folder | What is in it |
|---|---|
| save folder of the Imaging page | the movies with their settings (`.wid` and `.wii`, `.bin` and `.ini`, or `.tif` and `.h5`), and what is switched on in Settings, *Storage*: `_acq.json` and the compressed copy |
| folder for the details of recordings (`records_folder`; Settings, *General*) | everything else, in subfolders of 1000 stack IDs: `data/records/350/S1-T350012_rois.json` |

- **Each program has its own save folder**, on its Imaging or Record page: widefield, two-photon and the auxiliary recorder. It is kept with
  the setup or the user's profile. The line below it says at once if nothing can be written there, or if there is too little space.
- Before a recording (auxiliary recorder: when it starts to listen) pyRIS writes and deletes a small test file in every folder it needs. If
  that fails, or a file server does not answer within 15 s, nothing starts and no stack ID is used.
- Several programs may save to one folder: their files differ in the ending, and none writes over a file that is there.
- The folder for the details is `data/records` in the pyRIS folder unless you change it. It is on this computer only: *Primary backup* on the
  Recordings page copies it too, see [Backup](#backup).
- The data viewer finds the details from the name of the recording, and lists all of its files, also those in the folders of other computers.
- Older recordings have these files beside the movies and are read as they are.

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

## Backup

The page *Backup*, in the windows of Main and Listeners. It includes the details from the other folder, such as
`_stim.csv` and `_estim.csv` with the pulses that were given, in every way of backing up. Choose who makes the backup and which recordings: made today, the last 7 days, all in the save folders, or
by stack ID (`350012, 350020-350031`).

| Backup by | What is copied | Where to |
|---|---|---|
| Calliopy with ExpLog (usual) | only recordings that are in the ExpLog | user and mouse of the ExpLog |
| Calliopy without ExpLog | all chosen recordings | user and mouse as pyRIS knows them |
| pyRIS alone | all chosen recordings, for labs without Calliopy | the same |

- **Usually pyRIS calls Calliopy:** *Primary backup* calls its `primary_backup`, *Check backup* its `check_backup`, and what they log is shown in pyRIS while they run. If Calliopy or these
  functions are not found, the buttons ask first: *Use pyRIS alone* holds until pyRIS is closed, so Calliopy is used as soon as it is there. Who never wants Calliopy chooses *pyRIS alone* under
  *Backup by*, which is kept in the profile.
- The log shows what Calliopy or pyRIS does, with a dot after each line: green is done, yellow a warning, red an error. All errors are written once more at the end.
- **A recording comes first:** while pyRIS records anything on this computer, all of it stands still.
- **Before closing,** pyRIS asks if recordings of the last 7 days are not backed up: *Back up, then close*, *Close without backup*, or *Cancel*. It does not ask for simulated devices,
  when only the profile is changed, or as long as no backup folder is entered.

### Lab-Config

Calliopy and pyRIS read the same settings of the lab: `pyris/rigs/lab.yaml` in Lab-Config, the folder with the private settings of the lab
([more](setups-and-devices.md#private-settings)).

| Entry | Meaning |
|---|---|
| `backup_folders` | one or several folders on a server. They must exist |
| `backup_by` | `explog` (usual), `calliopy` or `pyris`. A user can choose another one on the page |
| `explog` | the ExpLog as an SQLite file. Empty: the Python package `calliopy_config` of Lab-Config connects to it |
| `calliopy_python` | the Python that has Calliopy. Empty: `.venv` in Lab-Config, else that of pyRIS |

If there is no Lab-Config, *Choose lab-config…* on the page, as in the start window, chooses its folder or makes it from a template with all of these entries as examples.
With a common Lab-Config on a server enter `calliopy_python`: an `.venv` there is not looked for.

### Where the recorded data are

`data/recorded_data.json` in the folder of pyRIS lists every program of the setup, Main and Listeners, with all folders it saves into and what is in them. pyRIS keeps it up to date;
the page shows it. This is the one place where Calliopy looks. All files of a recording begin with `file_prefix` and the stack ID, whatever their format. `"here": false` is a
program on another computer: each computer backs up its own files, because the other one may be recording.

pyRIS calls `calliopy.backup.primary_backup` and `calliopy.backup.check_backup`; what they get is described in
[calliopy_backup.py](../src/pyris/engine/calliopy_backup.py). As long as Calliopy does not have them, the page says so, and asks before pyRIS makes the backup alone.

### pyRIS alone

After `primary_backup` and `check_backup` of the lab's MATLAB code.

- **Primary backup** copies all files of these recordings on this computer, details included, to every backup folder, as `<user>/<mouse>/S1-T350012_ch525.wid`.
  The log says what is done while it runs. *Stop* ends it; the next backup goes on from there.
  - It first checks that there is enough space, with the reserve of the setup.
  - A file gets its name only when its copy is complete and, with *Compare whole files*, was read again and is the same.
  - Nothing in the backup is written over. If a file of that name has something else in it, the log says so in an ERROR line.
- **Check backup** changes nothing. For every file it says whether it is missing in a backup folder, differs (size, content, time), is in the folder of
  another user or mouse, or is there more than once. For stack IDs that you enter it also lists what is only in the backup, and what has a single copy left.
- **User and mouse** come from the file of the [stack ID](#stack-ids), which has had the mouse ID since these buttons exist, else from `_acq.json` or `_rois.json`.
  Without them the folder is `no_user` or `no_mouse_ID`, and the log warns. If the ePhys is main, the file of the stack ID does not have them.
- **A mouse of somebody else:** if the backup has the folder of the mouse under another user, the files go there, and the log says so. If several other users have
  a mouse of that name, they go to the user who recorded, with a warning.
- **All computers of a setup, from any of them:** the button also asks the other computers that belong to the setup (Main and Listeners, see
  [Pages and computers](setups-and-devices.md#pages-and-computers)) to do the same with their files, in the same way (also with Calliopy), and its log shows what they do. Everything with the same stack
  ID comes to the same folder.
  - Each computer copies its own files, when it does not record. pyRIS has to be open there. If it is not, the log says so, and that
    part is done when it is opened within 7 days.
  - They reach each other by small files in `.pyris_backup` in the first backup folder. Until a real backup folder is entered, and for simulated setups, only
    the computer with the button does something.
- **Images that ended too early:** Check backup compares the size of `.bin` and `.lvd` of each recording in the backup. If the `.bin` is at most 5 times as large,
  but not in all recordings of the same mouse and day, it is an error. The MATLAB code compared the recordings of one experiment, which pyRIS does not know yet
  ([issue 354](https://github.com/KellerLabFMI/pyRIS/issues/354)).
- Recordings that were started by hand and have no stack ID are not included.
- **The backup folders** are `backup_folders` in the lab's private `pyris/rigs/lab.yaml`, one or several. Until they are entered there, a dummy on the same computer
  (`data/backup_dummy_server`) is used, which is no backup; the log warns.
- **Combined files,** everything with one stack ID: `S1-T350012.nwb` is always copied, beside the separate files, because these may be deleted on the computer later. One that was made again
  takes the place of the older copy, unless it is smaller. `S1-T350012.h5` is prepared, but locked until that format is in use.
