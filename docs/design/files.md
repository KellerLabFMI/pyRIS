# Files

Design, and the reasons for it: folders, stack IDs, NWB, checksums, compression, long recordings, backup. Part of the [specification](../specification.md).

**On this page:** [Files](#files) · [Stack IDs](#stack-ids) · [Long recordings in several files](#long-recordings-in-several-files) · [Compression](#compression) · [Notes, and one file of all computers](#notes-and-one-file-of-all-computers) · [Backup](#backup)

## Files

See the tables in `files.md`. The `.wid` layout was checked on the existing recordings in the lab's recordings `SM_*` and `MH_*` (read only): no file header; per frame `uint16 line_length, uint16 n_lines` then the pixels line by line (1200, 1107 → 2,656,804 bytes per record); pco BCD time stamp in the first 14 pixels (counter, date, time with µs). The `.wii` keeps the existing first lines (`FrameRate`, `ExpTime (90% duty cycle)`, `ROI_Constant`, `ROI_height`, `ROI_width`, the last three written as 0 as in the existing files) and adds new keys after them.

Other endings (issue #533, `engine/endings.py`): `raw_ending` in the settings of each program, empty for the usual one. The settings file beside the raw one keeps its ending and says that of the raw file, only if it is not the usual one; `format_of` and `raw_beside` read it, and everything that asks for a kind of file asks them, never `path.suffix`. For usual endings no file is opened. The `.wii` of a movie with another ending is written at its start too, because nothing else would say what it is after a crash. The field is in Settings only for setups with `rig.made_in_pyris`: the lab's programs look for the usual endings.

Board time of a frame: `preroll + frame x cycle_ticks + camera trigger offset` (in `_acq.json`).

Exposure log (engine/exposure_log.py, optional, `board.camera_exposure_in`): each camera's "Status Expos" output (pco.edge 4.2 CL: SMA #4, 3.3 V LVTTL; set by the program to timing "first line", which rises at each frame's exposure start, 50-150 ns plus at most one line time after the trigger edge on SMA #1; "global" timing would give no pulse when the exposure is shorter than the readout) goes to a board counter input. The camera ignores a trigger that arrives while it is busy (pco.edge user manual 7.1), which is why the log is needed; the counter is sampled on the AO clock, so every exposure has a board tick and is matched to the trigger that started it (within `exposure_match_us` after the trigger delay). The camera process then writes every frame to the channel and frame number of its trigger. A trigger that started no exposure, or a frame lost on the way (camera image counter), gets a blank frame (all zeros, status `blank` in `*_frames.csv`, `Frames_blank` in the `.wii`), so frame n is always cycle n and multiplexed channels never swap. Without the log the camera counter still shows lost frames, but an ignored trigger is invisible and, when multiplexed, swaps the channels of every later frame. Exposures without a trigger are reported. A log that is empty or runs short (output not wired) falls back to arrival order and says so.

## Stack IDs

*Code:* `engine/stackid.py`

- One file per number, 1000 per subfolder, in a folder on the NAS. A number is taken with `open(name, "x")` (create, or fail if it exists), which the file server does in one step. Listing the highest subfolder only gives the first guess: an outdated list costs another try, never a number twice.
- The folder is never made by the program: a wrong path would start again at the first number.
- An empty folder starts at 350000 (`stack_id_first`). Georg gave the number, for all pyRIS setups; the LabVIEW setups, which count on their own, were at 290,668 on 2026-12-13. Setups that share the folder must have the same start: a higher one on one setup would move the count of all.
- `in_time`: a file server that is gone can hold a call for minutes, so the start of a recording gives up after 15 s.
- Simulated devices never touch the lab's folder or the file for the auxiliary program.
- Left for later: spare numbers on the computer for when the NAS is down.

## Long recordings in several files

- `storage.limit_file` (on) and `storage.max_file_min` (5 min), read through `file_minutes()` in `engine/files.py`, for all engines. The fields in Settings come from `file_limit()` in `gui/settings_page.py`. With the limit off, or a time of 0, a recording is one file.
- With the limit on, a longer recording continues in a new file with the next stack ID. The board plays one waveform and the cameras run once for the whole recording; only the writer thread of each camera changes files, at the same frame number in every channel (`engine/recorder.py`), so no frame, LED pulse or laser pulse is touched. A second thread flushes and describes the old file meanwhile.
- The engine takes the next stack ID 60 s (or half a file) before it is needed, in a thread, because the file server can be slow, and tries again every second. If there is none at the change, the frames wait for 1 s in memory, and then the recording goes on in the same file until the next change (`_stay_in_file`): it never ends because of a stack ID. The engine decides this for all cameras; the writer asks for it, and goes on in its file if it hears nothing. .wii, .ini, `_config.h5` and `_acq.json` have the true number of frames then. Files that were closed before still say how many files were planned. The start signal has its short drop at each change all the same, so the auxiliary programs are told the number of the running file once more. Two auxiliary files cannot have one name: the second keeps its temporary one, with the stack ID inside. An ID taken for a file that was not needed (stop just before the change) stays unused; the log says so. IDs whose files already exist are passed over.
- A recording that is started by an ephys setup is divided by it (`engine/ephys/series.py`), see "Files of a long recording" in the section ephys. If that runs on the other computer, the imaging takes the length of the files and their stack IDs from its file (`stackid.Led`). If no number comes until half of the time before the change is over, it takes one itself.
- Every file is like that of a recording started by hand: .wid, .wii, frames csv (frame from 0), `_acq.json`, and the stimulation log with times from its own first trigger. `_acq.json` "recording" and the .wii say which file of which recording it is and its first frame. `arrival_s` and the camera counter run on over all files, so a loss between two files is seen. The acquisition-active output stays high from the first to the last file.
- When a file is finished the frames are checked. More than `storage.max_lost_percent` (1 %) lost ends the recording; the few frames already in the next file are kept. Camera, board and write errors end it at once.
- What is not raw data never ends or holds it. The details of a finished file (`_acq.json`, stimulation log, reference images) are saved once their folders have answered (`files.SavedLater`): with a full system disk or a file server that hangs they are tried again every 10 s and at the end. Tables beside the images (`growing.LinesBeside`, list of lost frames) are written by threads of their own.
- Online compression: one process per channel takes the files one after the other.
- The data viewer offers during a recording only its finished files and never opens one by itself. It reads at most 80 MB/s, and pauses for 10 s when more than 4 frames wait in a camera or for the disk (`Engine._playback_waits`). `display.playback_after_recording` shows the data viewer when a recording has ended (off by default).
- Finished files are closed without forcing them to disk while the recording goes on: doing so made up to 57 frames wait in the write queue (2 x 99.8 Hz, full frame); without it the change of file is not visible in the arrival times.
- Measured on this PC, simulated cameras: drive D: writes about 1 GB/s. 2 x 99.8 Hz full frame needs 1.7 GB/s; the difference collects in memory, and between 90 and 135 s the write queue (4 GB per camera) was full. Use a drive per camera, an ROI or binning for longer recordings at that rate. 330 s in minimal crosstalk (2 x 25 Hz full frame, 0.42 GB/s, file change at 300 s, data viewer open): at most 1 frame waiting, none lost.

## Compression

The `.wid` is always written, unless images go straight into NWB ([Notes, and one file of all computers](#notes-and-one-file-of-all-computers)), which has no compressed copy. Online compression (off by default, switched on in Settings, *Storage*; the Imaging page only says that it is on) is a separate low-priority process that reads the growing file from disk; if the CPU cannot keep up it simply finishes later, so it can never drop frames. Output HDF5, one chunk per frame, Blosc2-zstd with bit shuffle (about 2x on simulated data; real data will differ) or gzip (readable by plain MATLAB). Each copy is verified byte for byte against the `.wid` before the raw file may be deleted (off by default).

## Notes, and one file of all computers

*Code:* `engine/notes.py`, `engine/combine.py`

- The raw formats stay. An `.h5` that is being written the usual way cannot be opened any more if the program is killed, a `.wid` can. So the HDF5 library is never at work while images are recorded: see the next part.
- An engine calls `notes.sign_in` once a recording runs and `notes.sign_out` when its files are closed. Both only put it into a list and never raise. The thread first writes to `data/recording_notes/waiting`, then the checksums (it gives up as soon as `helpers.recording()`), then to the shared folder.
- A listener signs in as soon as it knows the stack ID. A recording without one has no notes.
- `combine` reads each large file once as numbers and "the rest" (`Layout`: what is before, between and after the numbers), so an original is the two put together again. A file that does not fit, because it is damaged or of an unknown kind, is kept as bytes.
- `.wid` and `.bin` are left out by default (`LEFT`, wish of the lab): only their name, checksum, times and the way to them from the `.h5` are in it.
- The times come from `recorded.everything`, as in the data viewer. If the auxiliary recorder has the exposures of the camera (`CamExp`), their distance gives its clock, not the length of the start trigger, which is right only to one image (`lineup.by_exposures`). The time of every single exposure is not used.
- Files of the older programs say less, and `engine/lineup.py` finds it: the times of the images of Iris in the galvo signal of the auxiliary recorder (read as calliope's `get_frame_times` does it), the start of an EEG of Open Ephys by the pattern of the sync pulses (`ADC1` and `EEGsync`), and lost widefield images by the counter in the pco time stamp. What does not fit is not used, and `clocks/<name>` says so.
- What NWB has no type for (`engine/nwbtypes/`, issue #705): photons and their decays (`PhotonArrivals`, `LifetimeDecays`) and the EEG of people (`ScalpElectricalSeries`) have types of ours in `ndx-pyris.extensions.yaml`; fibre photometry has those of the published ndx-fiber-photometry. In December 2026 the catalogue of extensions had none for lifetimes. A type that is out only gets optional fields; anything else needs a new version. A `.ptu` is not kept twice: photons and markers are rows, the head, the tail and the overflows of the counter are beside them in `general/pyris/originals`, and the file comes out again byte for byte. `ptu.read_records` also takes a path inside an NWB file (`S1-T5.nwb/S1-T5_photons.ptu`).
- NWB: the lab's part is in `general/pyris`. pynwb does not read a file with a group of its own in `/scratch`.
- Every engine test that looks at its files with `found_of` also combines them, and compares what is restored (tests/test_recorded.py).

### Images straight into NWB

*Code:* `engine/nwbmovie.py`

- `storage.record_nwb`, on for setups made in the start window (`newrig.empty`), off everywhere else, not for fibers.
- pynwb makes the file with room for the planned images (one chunk per image, allocated at once, never filled) and closes it. The writer thread then writes each image as plain bytes at its place, as into a `.wid`. At the end h5py shortens the data set. The list of the places is in front of the images, so that the room behind the last one is given back.
- Making a file takes 0.04 to 0.15 s, so the next file of a recording is made in a thread when its stack ID is known (`Ahead`), and deleted if it is not needed.
- More images than planned (no stack ID for the next file) go into `_2.nwb`.
- Another thread notes about once a second how many images there are. After a kill, `recover` looks for the last image that is not empty and closes the file.
- Images are not turned to [image, x, y] during a recording: that cost a third of the speed at the disk. `combine.py` turns them.
- The data viewer reads the images as plain bytes too (`Images`). HDF5 is only asked once where they are.
- Free space: on Windows the planned files have their room already (`takes_all_room`), so it is not counted twice.
- `tools/performance.py` measures the data viewer, the live view and the live tracking for both kinds of file.

### NWB file of each recording

*Code:* `engine/nwb.py`

- `nwb: true` is written into the `rig.yaml` of a setup made in the start window (`newrig.empty`). Everywhere else the default is false: setups of the lab, and those made before this was there.
- One program makes the file: that of the window with the images (`nwb.can`), not a page in it, not a Listener. It asks when its own notes are written.
- What is to be made is a small file in `data/nwb`. A process of its own with low priority makes it, one at a time on a computer (`busy`), with `combine(..., images=True)`.
- It stops between two pieces of 32 MB while anything is recorded here (`helpers.recording`). Measured on Linux with 4 cores: at most 0.2 s after the start.
- Chunks are compressed with several cores (`combine._put`) and written as they are; HDF5 itself uses one. What is read back is what decides, not how it was written.

- `combine.examine` compares: each original as it comes out of the file, its checksums from before, and the separate file beside it if there is one. Every check goes into `<base>_check.log`, which is itself no part of the recording (`_is_combined`).
- The separate files are deleted only by the user (`nwb.delete_separate`), only with `nwb: true`, after a check of this very file (size and time) in which all was right, if the file is complete and a copy of it on another drive (`same_drive`) was compared in the same check. Each one must still have the size and time that it had when it was compared.

### Checksums

*Code:* `engine/checksums.py`

- The kind is that of the user (`users/<user>/user.yaml`), BLAKE3 without a user. It stands as the name of the value, in a note (`"blake3": "..."`) as in the attributes of an original.
- `combine` checks a file with the kinds of its note, and keeps them beside the chosen ones. The compressed copy of a `.wid` compares two files with BLAKE2b and keeps nothing.

## Backup

*Code:* `engine/calliopy_backup.py`, `engine/backup.py`, `engine/backup_links.py`, `engine/data_paths.py`, `engine/lab_config.py`, `gui/backup_panel.py`

- Calliopy makes the backup, with the ExpLog as the usual way. pyRIS only calls it: `engine/calliopy_call.py`, standard library only, is run by the Python that has Calliopy, and its log comes back line by line. If Calliopy or its functions are missing, pyRIS makes the backup itself (`calliopy_backup.really`) and says so on the page and in the log. With `enforce_calliopy` in Lab-Config it never does: the buttons then ask to check the configuration of Calliopy, and nothing is copied before it is found.
- While `helpers.recording()`, the whole process of Calliopy is suspended (Windows: `NtSuspendProcess`, else `SIGSTOP`), so Calliopy needs to know nothing about recordings. It ends when pyRIS ends.
- `data/recorded_data.json` is written in a thread, never while recording, by each window for its programs; what other computers save comes from `linked.py`.
- Before closing: a recording of the last 7 days counts as not backed up if no backup of this computer has finished it (`data/backed_up.json`) or a file of it is newer than that backup.

The following is the backup by pyRIS itself.

- After `primary_backup` and `check_backup` of the lab's MATLAB code. The experiment database that they ask for user and animal is replaced by the file of the stack ID (`experimenter`, `mouse`): all computers read the same, so their files come into one folder. If that folder cannot be reached, nothing is copied.
- One thread for each job. `Job._wait` is called before every piece of 4 MB: it waits while `helpers.recording()`, and ends the job after *Stop*.
- Copied as `<name>.<computer>.part`, compared by the kind of [checksum](../files.md#checksums) that the user has chosen, then renamed. Never written over, except a combined file by a newer one that is not smaller, and `_check.log` by one that begins with the old one.
- Left out of the MATLAB code: the confirmation of the folders in a dialog, emails, data that should have been deleted, folders that are not in the database, and the archive. The sizes of `.bin` and `.lvd` are compared within a mouse and day, not an experiment. "Three copies" is only told if they are in the same backup folder.
- Other computers of the setup (`streams.linked`: what the rig files name, from any side) are asked by a file in `.pyris_backup` of the first folder of `storage_path`, or of the Main's shared folder if Lab-Config has none, and answer there with their log. Nothing is read from another computer, because it may be recording. While a computer records it neither looks for requests nor answers, except once that it waits. The window looks every 5 s, in a thread.
- `S1-T<number>.nwb` is always copied: it may be the only copy left on the computer. `COMBINED_IN_USE` unlocks `S1-T<number>.h5`. Both are copied beside the original files, never in their place.
