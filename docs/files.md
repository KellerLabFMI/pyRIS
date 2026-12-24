# Files of all setups

## Stack IDs

Every setup takes its numbers from one folder on the NAS, `stack_id_folder` in the setup's file in the lab's private settings:

```
<folder>/350/350000.json ... 350999.json
<folder>/351/351000.json ...
```

- Taking a number is creating its file, which the NAS allows only once per name. So no two setups get the same number, and
  no lock can be left behind. The file says which setup, computer and user took it, and when.
- The numbers start at 350000 (`stack_id_first`, the same for all setups) in an empty folder. **Never delete these files**, or numbers are given out
  again. All setups must use the same folder, not synchronised copies of it.
- pyRIS does not make the folder itself. If it cannot be reached, or does not answer within 15 s, no recording starts. There
  are no spare numbers on the computer for that case yet.
- A number that was taken but not used stays unused.
- Without a folder, and always with simulated devices, pyRIS uses **test numbers** from 1 on, only for that computer
  (`data/stackid_test`). The Acquire page then says "Test stack IDs".

**For an auxiliary program that records along** (`current_stack_id_file`, by default `data/current_stackid.json`, one per
setup): the stack IDs of the running recording, one for each of its files so far.

```
{"stack_ids": [350000, 350001], "recording": "S1-T350000", "setup": "rig1-wf-2c", "written": "2026-12-22T22:31:04.512+01:00"}
```

The first number is there before the start trigger rises for the first time, each next one before it rises again. So
the n-th rise belongs to the n-th number. `written` tells a new file from that of an earlier recording. An auxiliary
program should open the file only briefly. If it cannot be written, the recording goes on with a warning.

## Output files

All files of one recording share the name `S1-T<stackID>`. The save folder of the Acquire page gets only the movies with their settings
(`.wid` and `.wii`, or `.bin` and `.ini`), and what is switched on in Settings, *Storage*: a file with all details (`_acq.json`, off by default) and
the compressed copy. Everything else is in the folder for the details of recordings (`records_folder`; Settings, *General*),
by default `data/records` in the pyRIS folder, in subfolders of 1000 stack IDs: `data/records/350/S1-T350012_rois.json`. Playback finds it from
the name of the movie. Recordings from before keep these files beside the movies and are read as they are. The folder is on this
computer only: include it in the backup, or enter one on the file server.

Widefield:

| File | Content |
|---|---|
| `_ch525.wid`, `_ch610.wid` | movies, byte-for-byte the existing lab format (`load_wid_data` reads them); pco BCD time stamp in the first 14 pixels (pco cameras only; a Prime 95B has none) |
| `_ch525.wii`, `_ch610.wii` | settings, existing keys first, then mode, binning, LED, readout, trigger offset, frames saved |
| `_chXXX_frames.csv` | only when frames were lost. Per frame: camera counter (gaps = lost frames), arrival time, and whether it is a blank one in the place of a lost frame. A window warns of lost frames after the recording |
| `_acq.json` | only if switched on in Settings, *Storage*; beside the movies. Everything: schedule, ROI, board clock, devices, result of the frame checks |
| `_stim.csv` | every laser pulse: time, target, galvo volts, power, and the frame of each camera |
| `_opto.yaml`, `_galvo_calibration.yaml` | the stimulation plan and calibration used |
| `.h5` | lossless compressed copy beside the `.wid`, verified against it. Only if it is switched on in Settings, *Storage*; the Acquire page then says so |

Two-photon (one pair of `.bin` and `.ini` per channel, the format of the present program):

| File | Content |
|---|---|
| `_ch525.bin`, `_ch610.bin` | movies, with the lines of the flyback |
| `_ch525.ini`, `_ch610.ini` | settings, existing keys as before; those of pyRIS start with `pyris.`: also the stage position, the location if it was one of several, and whether the view was flipped (the pixels in the file never are). At the end a block with all settings of the scan, `pyris.scan.*`: region, rates, layers, gains, laser power, and for a z series its depths with the power and gain at each. In MATLAB: `ini = readini(file); ini.pyris.scan` |
| `_acq.json` | only if switched on in Settings, *Storage*; beside the movies. Everything: plan, changes during the recording, depths, laser power and gain, stage positions, devices, result of the frame checks |
| `_frames.csv` of each movie | only when frames were lost: which ones. A blank frame is in the place of each, so the times stay right. A window warns of it after the recording |
| `_rois.json`, `_ref_ch525.png`, `_ref_ch610.png` | saved locations and stage position; the mean image of each channel (and piezo layer) as 16-bit PNG |
| `_stim.csv`, `_opto.yaml` | only with opto stimulation: every pulse with its time, frame and line; the plan |

While a recording runs, two-photon or widefield, the numbers of lost frames are also in a temporary file, `data/lost_frames/S1-T<stackID>.txt` in the pyRIS
folder (widefield: one per camera, `..._camera0.txt`). It is deleted once the recording is complete. One that is still there is from a recording during which the program or the computer
was cut off; if it is empty, no frame had been lost until then.

A PSF measurement has a folder of its own, `data/psf/<date>_<time>` (Settings, *PSF*): `psf_measured.tif` (average of the beads, still with the
size of the bead in it), `psf_fitted.tif` (the fitted Gaussian, without it), `stack_<channel>.tif` (the raw images) and `psf.json`.
The two PSFs are also there as `.bin` with an `.ini`, one frame per depth, for `load_bin`: whole numbers, which divided by `pyris.scale` give the values of the TIFF. `psf_log.csv` beside
them has one line per measurement.

Measured laser powers are in `data/laser_power` (Settings, *Power meter*): one `.json` per measurement, and `laser_power_log.csv` with a line for every
reading: date and time, wavelength, percent, mW.

Compress widefield movies afterwards, or restore a `.wid`:

```
uv run pyris-compress D:\RawData\<user>\SM_260818_001 --codec zstd
uv run pyris-compress --to-wid file.h5
uv run pyris-compress --plugin-path     # folder for MATLAB's HDF5_PLUGIN_PATH (zstd codec)
```

Design notes and the rationale for each choice: [docs/specification.md](specification.md).
