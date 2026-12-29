# Files

What a recording leaves on the disk, where it is, and what every file is for.

| Section | |
|---|---|
| [At a glance](#at-a-glance) | one recording, its files |
| [Where they are](#where-they-are) | save folder and folder for details |
| [Names](#names) | prefix, stack ID, endings |
| [Every file](#every-file) | look up an ending |
| [Lost frames](#lost-frames) | how pyRIS shows them |
| [Stack IDs](#stack-ids) | one number for all computers |
| [Checksums](#checksums) | is a file still what it was? |
| [Formats](#formats) | one choice for the whole lab |
| [Compression](#compression) | smaller widefield files |

Pages of their own: [NWB](nwb.md), the format that other programs read, and [Backup](backup.md).

## At a glance

A widefield recording with stack ID 350012 on two computers may look like this:

```
Imaging computer                        Aux computer with ephys and behaviour camera
  S1-T350012_ch525.wid    images          S1-T350012_EEG.dat      signals
  S1-T350012_ch525.wii    settings        S1-T350012_EEG.oebin    settings
  S1-T350012_ch610.wid                    S1-T350012_….avi        video
  S1-T350012_ch610.wii

  records/350/S1-T350012_stim.csv         pulses that were given
  records/350/S1-T350012_brain.json       brain areas
```

Everything that belongs together has the **same stack ID**. The [Data viewer](data-viewer.md) finds it and shows it on one time axis.

**Raw data are written once and never changed.** What you compute later goes into other files.

## Where they are

| Folder | What is in it |
|---|---|
| **save folder**, on the page of each program | the raw data with their settings, for example `.wid` with `.wii` |
| **folder for the details** (*Settings, General*), usually `data/records` in the pyRIS folder | everything else, in subfolders of 1000 stack IDs: `350/S1-T350012_rois.json` |

- Each program has its own save folder. Several may use the same one: their files have different endings, and none writes over a file that is there.
- The line below the folder says at once if nothing can be written there or if there is too little space.
- Before each recording pyRIS writes and deletes a small test file in every folder. If that fails, or a server does not answer within 15 s, nothing starts and no stack ID is used.

> **The details are only on this computer** until you make a [backup](backup.md), which copies them too. If you copy recordings by hand, take the folder for the details with you.

## Names

```
S1-T 350012 _ch525 .wid
 │     │      │     └ kind of file
 │     │      └ what is in it: channel, board, table
 │     └ stack ID
 └ prefix
```

**Another prefix:** *Settings, General, File name prefix*. Enter the same on the Main and on all Aux computers, otherwise the Data viewer does not put their files together. For all computers at once, enter it in your [private settings](lab-config.md#what-goes-into-labyaml), as `file_prefix: 'Mouse-'`. It then cannot be changed in the program.

Letters, digits and `-`, at most 30; no digit at the end, because the stack ID follows. Older recordings keep their names, and the Data viewer opens them all the same.

<details>
<summary>Another ending for the raw files, such as .raw</summary>

A setup that was made in the start window can have an ending of its own in place of `.wid`, `.bin`, `.lvd` and `.dat`: *Settings, General, Ending of the raw files*, after a restart. In a rig file written by hand it is `raw_ending: raw`.

- Only the name changes, not the content. Programs that look for the usual ending do not find the file.
- **Keep the settings file beside it** (`.wii`, `.ini`, `.ach`, `.oebin`). It says which ending the raw file has, and the Data viewer finds the recording by it.
- If the settings file is lost, give the raw file its usual ending. It can then be opened.
- Endings of other files (`.h5`, `.json`, `.tif`) are refused. Fiber movies stay `.tif`.

</details>

## Every file

### Images and signals

| File | From | Content |
|---|---|---|
| `_ch525.wid` | widefield, miniscope | images of one channel. pco cameras write a time stamp into the first 14 pixels |
| `_ch525.wii` | beside the `.wid` | settings: mode, binning, LED, readout, trigger offset, number of frames |
| `_ch525.bin` | two-photon | images of one channel, with the lines of the flyback |
| `_ch525.ini` | beside the `.bin` | [settings](#the-ini-file) |
| `_ch525.nwb` | widefield, two-photon | [images and settings in one file](nwb.md#images-straight-into-nwb), in place of the two above |
| `.tif`, `_config.h5`, `_aux.h5` | [fiber photometry](fiber.md#files) | images, settings, signals |
| `.lvd`, `.ach` | [auxiliary recorder](auxiliary-recorder.md), [photometry](photometry.md) | signals, and their settings |
| `.dat`, `.npy`, `.oebin` | [ephys](ephys.md#files) | signals, times, settings |
| `.avi` or `_eye…`, `_times.csv`, `_points.csv` | [behaviour camera](behaviour-camera.md#files) | video, time of each image, body parts |
| `S1-T350012.nwb` | any | [the whole recording in one file](nwb.md#one-file-of-the-whole-recording) |

**In MATLAB,** the readers of the lab open them as before: `load_wid_data` (`.wid`), `load_bin` (`.bin`), `readini` (`.ini`), `load_EEG.m` (ephys). The [Data viewer](data-viewer.md) opens all of them without MATLAB.

### What happened during the recording

| File | Content |
|---|---|
| `_stim.csv` | every laser pulse: time, target, galvo volts, power, and the frame of each camera |
| `_estim.csv` | pulses of ECT, TMS, DBS, transcranial, tTIS and tDCS stimulation and of your own modules: see [Stimulation](stimulation.md#what-is-saved) |
| `_opto.yaml`, `_galvo_calibration.yaml` | the stimulation plan, and the calibration used |
| `_events.csv`, `_trigger_….py` | [behaviour events](triggers.md#files) with the time of their trigger, and scripts that were used as triggers |
| `_training.csv` | [training](training.md#files): trials, licks, water, air puffs |
| `_bonsai.csv` | messages from and to [Bonsai](bonsai.md#file) |
| `_harp.csv`, `_inputs.csv` | inputs and camera triggers of a [Harp board](harp.md#inputs) or a [microcontroller](microcontrollers.md#inputs) |
| `_miniscope.csv` | for each image: time, orientation of the head, light, gain, focus. See [Miniscope](miniscope.md#files) |

### About the images

| File | Content |
|---|---|
| `_frames.csv` | only when [frames were lost](#lost-frames): which ones |
| `_framelog.csv` | optional: [details of each frame](#details-of-each-frame) |
| `_rois.json` | two-photon: saved locations, stage position, mouse |
| `_ref_ch525.png` | two-photon: mean image of each channel (and piezo layer), 16 bit |
| `_brain.json` | widefield: [brain areas](brain-areas.md), in pixels of the sensor |
| `-aligned_ch525.wid`, `.wii`, `_frames.csv` | only if you asked for it in the data viewer: a [copy with all cameras the same way round](widefield-rois.md#align-the-channels) |
| `_channels.json` | how the [channels were aligned](widefield-rois.md#align-the-channels) in the data viewer |
| `_ch525-corrected.wid` | only if you made it: a [corrected copy](miniscope.md#corrected-copy) of a miniscope recording |
| `.h5` | optional: a lossless [compressed copy](#compression) of a `.wid` |
| `_acq.json` | optional, off at first: all that pyRIS knows about the recording, in one text file |

### Details of each frame

`_framelog.csv` has one row for each image. New setups make it by themselves; otherwise tick *Settings, Storage, Save the details of each frame in a table*.

| Setup | Columns |
|---|---|
| all | begin and end, blank or not, saturated pixels |
| widefield | also camera counter, arrival, and how long the opto laser or another stimulation was on in it |
| two-photon | also scans averaged, stage, depth, piezo, laser power, wavelength and shutter, gain of the PMTs, light of the opto laser |

### The .ini file

The settings of a two-photon recording. The keys of the lab's earlier program are there as before; those of pyRIS start with `pyris.`:

- the stage position, and the location if it was one of several,
- whether the view was flipped (the pixels in the file never are),
- `pyris.scan.*`: region, rates, layers, gains, laser power, and for a z series its depths with the power and gain at each,
- with a [laser for three photons](three-photon.md): `pyris.laser_pulse_nj` at the surface and `laser_pulse_mhz`; with an attenuation length also `laser_pulse_nj_at_focus` (an estimate), `attenuation_um` and `depth_below_surface_um`; `pyris.laser_clock_mhz` as counted before the scan,
- `pyris.scan.turn_recorded_us`, if a part of the turns of the mirror was recorded: the outer pixels had more light then,
- `pyris.scan.pmt_by_hand`: what somebody entered for detectors that pyRIS does not set.

In MATLAB: `ini = readini(file); ini.pyris.scan`

<details>
<summary>z series in calliope</summary>

With `FPGA.framesperzstep` above 0, calliope takes a file as a z series and divides it into depths of `FPGA.framesperlayer` frames. It needs at least 5 depths. With piezo layers that number includes the frames of all layers, so its mean images mix the layers.

Files of pyRIS from before this key was added need the line `FPGA.framesperlayer="..."`, with the number of `FPGA.framesperzstep` (times `piezo.nbrlayers`), in a copy of their `.ini`.

</details>

### Measurements

| Folder | Content |
|---|---|
| `data/psf/<date>_<time>` | one [PSF measurement](two-photon.md#psf): `psf_measured.tif` (average of the beads, with the size of the bead still in it), `psf_fitted.tif` (without it), both also as `.bin` with `.ini` (divide by `pyris.scale`), the raw images `stack_<channel>.tif`, and `psf.json`. `psf_log.csv` beside the folders has one line for each measurement |
| `data/laser_power` | [laser power](two-photon.md#laser-power): one `.json` for each measurement, and `laser_power_log.csv` with every reading |

## Lost frames

If the computer or a cable was too slow, an image can be missing. pyRIS never hides this:

1. A window warns after the recording.
2. **A blank frame stands in the place of each lost one,** so all times stay right.
3. `_frames.csv` says which frames these are.

<details>
<summary>If the computer was cut off during a recording</summary>

While a recording runs, the numbers of lost frames are also in `data/lost_frames/S1-T<stackID>.txt` in the pyRIS folder (widefield: one for each camera). The file is deleted once the recording is complete.

If you find one there, its recording was cut off. An empty file means that no frame had been lost until then.

</details>

## Stack IDs

One number for each recording, the same on all computers and in all file names.

For a lab, pyRIS takes the numbers from one folder on a file server, `stack_id_folder` in the [private settings](lab-config.md) of the Main:

```
<folder>/350/350000.json ... 350999.json
<folder>/351/351000.json ...
```

> **Never delete these files,** or numbers are given out again. All setups must use the same folder, not synchronised copies of it.

- **No number is given twice.** To take a number is to create its file, which a server allows only once. The file says which setup, computer and user took it, and when.
- **The server does not answer** within 15 s: no recording starts. There are no spare numbers on the computer.
- **The first number** in an empty folder is 350000 (`stack_id_first`, the same for all setups). A lab can [enter another one](enforced-settings.md#the-first-stack-id).
- A number that was taken but not used stays unused.
- **Test numbers.** Without a folder, and always with simulated devices, pyRIS counts from 1 for this computer only. The Imaging page then says *Test stack IDs*.

<details>
<summary>For programs of your own that record along</summary>

A program that listens finds the stack IDs of the running recording in `current_stackid.json` in the [shared folder of the Main](several-computers.md) (`data/shared/<setup>/`), one for each file so far:

```
{"stack_ids": [350000, 350001], "recording": "S1-T350000", "setup": "rig1-wf-2c", "file_min": 5.0, "written": "2026-12-22T22:31:04.512+01:00"}
```

- The first number is there before the start trigger rises for the first time, each next one before it rises again. So the n-th rise belongs to the n-th number.
- `written` tells a new file from that of an earlier recording.
- `file_min` is the length of a file in minutes, 0 if the recording stays in one file. The next number is written a minute before it is needed, or half a file. The two-photon programs do not have `file_min`: they write the next number when a file begins.
- Open the file only briefly. If pyRIS cannot write it, the recording goes on with a warning.

</details>

<details>
<summary>Which computer has recorded what</summary>

Each program leaves two small notes in a folder that all setups share (`notes_folder` in [`lab.yaml`](lab-config.md#what-goes-into-labyaml)):

```
<folder>/350/350012/rig4-2p_imaging_in.json     it takes part; the imaging program also names the others of the setup
<folder>/350/350012/rig4-2p_imaging_out.json    its files are closed: names, folder, sizes, checksums, and problems
```

- **Only `_in`:** the program has not finished, for instance because it was ended.
- The notes never disturb a recording. Files are read for their checksums only while nothing is recorded on that computer.
- If the server does not answer, the notes wait in `data/recording_notes/waiting` and are sent later.
- With simulated devices they stay on the computer, in `data/recording_notes/test`.

</details>

## Checksums

A checksum is a fingerprint of a file. If it is still the same, so is the file. Every new user is asked once which kind to use; change it under the profile button, *Checksums*.

| | |
|---|---|
| **BLAKE3** (usual) | the fastest |
| **SHA-256** | slower, but Windows can check it without pyRIS: `certutil -hashfile <file> SHA256` |
| **both** | slowest: two independent checks of every file |

Every checksum is saved with its kind, so older files stay checkable after a change.

## Formats

A lab can set its formats once for all setups, under `formats` in [`lab.yaml`](lab-config.md#what-goes-into-labyaml). They hold from the next start on, come before *Settings* and profiles, and are locked there. What is not entered stays the choice of each user.

```yaml
formats:
  widefield: nwb
  behaviour_camera: avi_finest
  compressed_copy: zstd
```

<details>
<summary>All entries</summary>

| Entry | Formats | Files that go with it |
|---|---|---|
| `widefield`, `miniscope` | `wid`, `nwb` | `.wii`, with `nwb` none |
| `two_photon` | `bin`, `nwb` | `.ini`, with `nwb` none |
| `fibers` | `tif` | `_config.h5`, `_aux.h5` |
| `photometry` | `lvd` | `.ach`, `_photometry.csv` |
| `auxiliary_recorder` | `lvd` | `.ach`, `.vrd` of the virtual reality |
| `patch_clamp` | `dat` | `.npy`, `.oebin` |
| `electrodes` (EEG, LFP, tetrodes, Neuropixels) | `dat` | `.npy`, `.oebin`, `_DIs.npy`, `_DIt.npy` |
| `behaviour_camera` | `avi`, `avi_finest`, `avi_coarse`, `eye` (uncompressed) | `_times.csv`, `_points.csv`, `.json` |
| `compressed_copy` | `none`, `zstd`, `gzip`: a lossless `.h5` beside the `.wid`, made while recording | |
| `details_file` | `true`, `false`: `_acq.json` beside the images | |
| `nwb_file` | `true`, `false`: one NWB file of each recording, made after it. The raw files stay | |

- Where only one format stands, pyRIS can write no other yet. The entry keeps the lab at this format when there is a choice later.
- With an ending of its own: `widefield: {format: wid, ending: raw}`. Not for `tif`, `avi` and `eye`, which other programs open by their ending.
- A setup with the setting in its own private `rig.yaml` keeps that one.
- A wrong value or an entry that this version does not know is reported at the start.

</details>

## Compression

A lossless copy of a widefield movie, for the archive. While recording: *Settings, Storage*. Afterwards, on the command line:

```
uv run pyris-compress D:\RawData\<user>\AB_260101_001 --codec zstd
uv run pyris-compress --to-wid file.h5     # back to .wid
uv run pyris-compress --plugin-path        # folder for MATLAB's HDF5_PLUGIN_PATH
```

The copy is compared with the original. `gzip` opens in MATLAB with a plain `h5read`. `zstd` is faster but needs the plugin.
