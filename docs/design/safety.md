# Safety and errors

Design, and the reasons for it: what goes dark and when, what happens after a failure, log, reports, what to check at a setup. Part of the [specification](../specification.md).

**On this page:** [Safety](#safety) · [Files that are written anew, and unexpected errors](#files-that-are-written-anew-and-unexpected-errors) · [Log file and command line](#log-file-and-command-line) · [Reports of errors](#reports-of-errors) · [To check on the rig](#to-check-on-the-rig)

## Safety

- All TTLs low and galvos parked on stop, on errors (board thread `finally`), and on close.
- Laser emission off at stop and close. Power above `laser.max_power_mw` is refused, never clipped.
- Emission is switched on only after every check of a run has passed, and off again if its start fails. A laser that does not confirm "off" is reported as an error (its TTL line is low all the same).
- Manual laser in the calibration tab is off by default; it uses the power set there.
- Page Channels (`gui/in_out.py`): the tabs Inputs and Outputs (Shreyas, 2026-12-27), filled when the page is first seen, because that loads the drivers. `catalogue.in_and_out` makes the lists from the `wiring` of the drivers and `Engine.outputs`; a terminal or counter that gives a signal has `gives` in its `Wire`. `catalogue.device_of` names the board.
- Test outputs (page Channels, `Engine.outputs`, `set_output`; also of the ephys, there through `Core.test`): every digital output by hand, only while idle. They go off when the tab or the page is left and before every run. The button shows the state the board has confirmed.
- Outputs with a `risk` (`engine/auxrec/hand_tests.py`, `engine/twophoton/hand_tests.py`, those that a user has added): `set_output` refuses them without `sure`, which the panel gives only after both dialogs of `gui/risk_dialog.py` (Shreyas, 2026-12-27). One at a time, 60 s at most (`TRAIN_S`). The auxiliary recorder plays them from the memory of its board. Those of the scanner's board belong to its driver in the acquisition process, which also ends the time.
- Table of the outputs (`gui/in_out.py`, `engine/line_edits.py`): names and descriptions are in `line_notes`, lines at their place in the settings, outputs that a user has added in `extra_outputs` (one that was removed is None), signals of the function generator in `test_signals`, filters in `channels_shown`. All go through `save_overrides`, so into the profile of the user on this setup. Changes of a device wait in `_pending` for a restart.
- Function generator (same panel, `engine/function_generator.py`): each output that is on can have a wave. The board plays them all from its sample clock (`HandWaves`), not a timer; exceptions, for a look at a wire only: boards without a clock for their digital lines, and the start trigger and sync pulse of the ephys, which software sets (up to 5 Hz). `limits()` has a highest frequency and a shortest time high or low for each kind of output; beyond them a wave is refused, by the engine and again by the board. The pulse outputs of the ephys play a finite train of 60 s from their counters.
- Every change of an output meanwhile stops the waves and starts them again, so a light switched off is off at once. A light that pulses keeps its automatic shutter open. A manual shutter that a wave moved is closed at the end.
- Galvos: each axis with its own shape, frequency, amplitude and offset (default `calibration.center_v`), refused beyond `galvo.limit_v`; square and ramps up to 20 Hz (a choice, not from a data sheet) and with jumps up to `galvo.max_step_v`. An axis without a wave waits at the centre. The laser stays as it is, so off unless it is switched on by hand. Afterwards the galvos are parked.
- Largest step of the galvos (`galvo.max_step_v`, widefield and fiber photometry): no mirror is moved further than this at once. A longer way is made in equal steps, each followed by `galvo.settle_us`, and the laser is off from the first step until the mirrors stand still at the end. In a run the steps are samples of the board: a move begins earlier if the next pulse needs it, and a plan without enough dark time for it is refused before the start. While nothing runs (aiming, parking, after Stop) the steps are timed by software. Twice `galvo.limit_v` or more (the default, 20 V) divides nothing. Two moves can still be longer: the first one after the program opens and the one after Stop, if the board cannot measure its own analog outputs (`_hw_galvos`), because then the place of the mirrors is not known, or only as of the last samples counted. The two-photon scan heads do not have this setting.
- Test inputs (`gui/input_tests.py`, Channels pages of the auxiliary recorder and of the ephys): only looks at what is read anyway, four times per second and only while the page is seen; with a closed loop that needs the computer as rarely as the other plots (`live_view.due`). The outputs of the ephys are on the other tab.
- The test pulse of the Opto page is a board waveform (`pulse_generator`), so its length does not depend on the window.
- PMTs, laser power, imaging laser and opto laser belong to the process of the window, the lights of the fibre photometry to the one that records. `engine/guard.py` starts a small process that waits for the end of the program, and of a recording that goes on. If the program did not say that all of them are off, it opens each with its driver and closes it again, which leaves it in its safe state, and tries again for 30 s if a device does not answer. It never touches a stage. What it did is told at the next start. Nothing is started for simulated devices.
- **Windows signs out or restarts:** it is asked to wait (`gui/session_end.py`), while something is recorded until the user has stopped it, otherwise until the window has gone through its shutdown checklist.
- **A crash leaves a trace:** `logs/pyris_….crash` says where every thread was, and the next start tells that the program had not been closed. Windows cuts nothing off by itself: when the PC loses power, the board's power-up state decides, so set all lines low in NI MAX.
- The board process ending, or a camera that gets no frames for 3 s, is reported during the run, not after it.
- Windows does not go to sleep during a recording.

### If the program crashes or is killed, a recording goes on to its planned end

(`engine/alone.py`, `tests/test_alone.py`)

Because the cameras, the board and the two-photon scan have processes of their own. They notice within a second that the window is gone. A small window (`gui/alone_panel.py`) then tells until when it records, and has a button that stops it. Afterwards, and at once if nothing was recorded, the processes close the files, switch the outputs off and end. A pyRIS that is started meanwhile waits for it. Not without the window: a two-photon z series (the program moves the stage) and the stack ID of a next file, so the recording goes on in the present file. `_acq.json` and the reference image are then missing; the pulses of the stimulation are written as planned when each file begins. The ephys core ends with its window, because its currents need somebody who looks. A camera that gives no image for 10 s ends by itself. The auxiliary recorder and the photometry with a detector go on until the start signal has ended.

### One device that fails does not end what the others record

(`tests/test_one_failure.py`)

A camera that is lost, whose process dies or whose disk is full ends its own files; the other cameras go on to the planned end, and `_acq.json` names in `channels_not_recorded` what is missing in a file. When no camera is left, the recording ends. If the process of the board dies, it is started again (three times at most), and that switches all its lines off; a recording cannot go on without it. *Connect all* starts the process of a lost camera again.

### Shutdown checklist

(Shreyas, 2026-12-23; `engine/shutdown.py`, `gui/shutdown_panel.py`)

Closing the main window hides it and shows what is being done, step by step: settings or profile kept, recording stopped and its files closed, lights, shutters and board, opto laser, LED drivers, each camera, data viewer, compression, no process left behind; two-photon: scan, imaging laser shutter, laser power 0, PMTs, opto laser, files, stage, scanner and digitizer. If nothing failed the panel closes by itself after 2 s. If a step failed it stays, with what to check, until somebody closes it; the program ends with it.

- Green means confirmed: a process says that its device closed without an error, a driver raised none. Grey ("Not used") is a device that was never connected; it does not keep the panel open. A device that was lost during the session is red: nobody knows what it does now.
- A step that fails does not keep the others from being done. Light goes off first, waiting for files and compression comes later.
- A process that does not answer for 10 s is ended, which is red. Files are waited for as long as they are being written.
- A recording that is shorter than planned because of the closing is no failure; lost frames and write errors are.
- Closing waits for the compression of the last recordings. When only the profile is changed it goes on in the background.
- Several setups in one window end at the same time, each with its own list.
- The panel says what the devices have reported. It does not measure light: an LED switched to CW by hand is not seen, for example.
- Every engine has `shutdown(checklist)`; its steps go through `Checklist.work`.

### Startup checklist

(`engine/startup.py`, `gui/startup_panel.py`)

After a setup and a profile were opened, also when only the profile is changed, the same kind of panel shows that every device is there and every output in its start state. Widefield: line assignments, lights, shutters and board, LED drivers (TTL mode at their set current), opto laser off, each camera. Two-photon: scanner (shutter closed, galvo parked, resonance off), imaging laser shutter, laser power 0, PMTs off, opto laser off, digitizer, stage. Auxiliary recorder: its board; its stimulation lines are not touched before a module is armed or somebody tries one by hand.

- The devices open by themselves when the engine is made, and their drivers switch off what they can while they open. The steps wait for that (60 s at most), switch off once more and take only a confirmed answer as done.
- It never moves a stage, never homes one and never opens a shutter. (A Thorlabs rotation mount for the laser power turns once while it opens, because it cannot know its angle; the laser's shutter is closed before.) The check itself sends nothing to the stage; its position is read all the time, as before.
- The gain of the PMTs goes to the start value of the profile (`default_percent`), as before; the PMTs stay off.
- An opto laser on the auxiliary board is not in the list: pyRIS does not connect to it, and only the Stimulation page speaks of it.
- The main window takes no clicks until the check is over; "Stop checking" goes on without it. If a step failed the panel stays, and the main window can be used beside it: Connect all on its Devices page tries the missing devices again (auxiliary recorder: Connect).
- Closing the program ends the check first, so that two checklists never switch the same devices.
- Every engine has `startup(checklist)` from `StartsUp`; it gives `_startup_steps()`.

## Files that are written anew, and unexpected errors

- Settings, profiles, optics, calibrations, the map of the stage, the logs of power and PSF and the file for auxiliary programs go through `engine/savefile.py`: written beside the old file, which is then replaced as a whole. Windows refuses that while another program has the old one open, so it is tried for half a second; after that the old file is still complete and the window says that it could not be saved.
- An error that no code expected goes to the log and the problem strip of every open window (`tell_unexpected_errors` in `gui/base_window.py`), because a program that is not started from a console shows it nowhere else. The program goes on.
- An empty save folder is refused at Record: it would be the folder of the program.
- Save folders (`engine/files.py`, the same for all engines): `raw_folder` gives the folder of a source (its own in the optional section `save_folders`, source: folder, otherwise `save_folder`), `check_folders` writes a test file in each folder before the stack ID is taken (also in `records_folder`), and gives up on a file server after 15 s. `FolderWatch` does the same for the windows in a thread, without making the folder. While a recording runs, nothing waits for a file server: free space is asked in threads (`SPACE`), and starting one of four units looks after the others meanwhile (`in_time(meanwhile=)`). The auxiliary recorder keeps the folder that was checked when it began to listen.

## Log file and command line

*Code:* `engine/journal.py`, `engine/words.py`, `gui/actions.py`

- Each start of the program writes one file, `logs/pyris_<date>_<time>_<process>.log` in the pyRIS folder (not in git), in every mode. A file goes on in a next one at 20 MB; files over 90 days, or beyond 500 MB together, are deleted at the start.
- Kinds of lines: ACTION (pressed, chosen, typed), COMMAND, then DONE or REFUSED (a method of an engine that a window or a job calls, with the result or the error and how long it took), DEVICE (what is sent to the board, a camera or a driver), CHECK (steps of the checklist), INFO, WARN and ERROR (messages of the engines), TIME (see below), TRACE (an error that no code expected).
- TIME (engine/pace.py) says how quickly the program runs. At the start: each step, and the sum without the logo and without waiting for the user. For each window, once a minute during live and recording, every 10 minutes when idle, and when it begins to do something else: how long its updates (planned every 33 ms) took, the longest time from one to the next, the most frames that waited to be written, dropped frames, and the memory of the program. At once: a window that stood still for over half a second. To compare two versions, use `tools/performance.py`.
- Command line: with `--debug` the lines of the file, else one in short words per command (`words.py`) and the messages.
- `@commands(but=...)` on a class writes all its public methods, new ones too. A method that only answers, or that a timer calls, goes into `but`. Put a new command into `words.WORDS`; without that it is shown by its name.
- The same command again within half a second (a slider) leaves only the last one. Nothing is written per frame.
- The caller only puts a line into a queue. A thread each writes the file and the command line, so that neither a slow disk nor a Windows command line in which text is marked holds up the program. The camera and scan processes write no log; their messages come from the engine.

## Reports of errors

*Code:* `engine/report.py`, `gui/report_window.py`, `gui/problem_strip.py`

- Shreyas, 2026-12-26: after a crash or an error there is a way to make an issue on GitHub directly. It is a link to GitHub's form with the text filled in, so the person sends it with their own account, and no token lies on the computers.
- `gui/problem_strip.py` is the strip of `labstyle` with the button; use it in every window. An error that nobody expected keeps its traceback (`report.remember`). Where no window with a strip is open, a box asks.
- A crash (`journal.crashes`: a `.running` file without its program) is offered once at the next start. An error that ends the program, or its shutdown, is kept the same way (`journal.ended_by`): at that moment the devices come first, so no window holds up the end.
- **Nothing private:** a report is made only of what `report.py` chooses. From the log file it takes names of buttons and commands, never values. `clean()` then takes out paths, servers, addresses, computers, recordings, numbers of six digits and more, and the names that the settings, the users, the private settings and the typed fields of the log have. What the person writes goes through it as well before the link is opened. Rather too much is taken out than too little.
- **Length:** GitHub refuses links over about 8,200 characters, and forgets the text of those over about 5,500 if the person has to sign in first (tried on 2026-12-26). The oldest steps are left out first. Windows Server 2022 opens links of 12,000 characters.
- **The last 100 lines of the log** (Shreyas, 2026-12-27) do not fit into a link. They are shown below the report, copied to the clipboard when GitHub opens, and pasted by the person in the place of a marked line. They are the lines of the file up to the error, without what was typed, chosen or given to a command, and cleaned like the rest.
- **Requests for a feature** (Shreyas, 2026-12-27: pyRIS is for other laboratories too) go the same way: `RequestButton` in the bar of every window, in the start window and in the window for a new setup. A new window needs it as well.
- **Issues in the person's own words** (a wish of the lab, 2026-12-29) are made with the same button: the person chooses *Feature request* or *Issue* at the top of the window. An issue (`report.of_issue`) has what the report of an error has, except what pyRIS says. What was written for the one choice comes back when the person returns to it.
- The text is made in a thread, the window blocks nothing, and no browser is started while anything is recorded on the computer.

## To check on the rig

1. pco: ROI coordinates with binning 2 and 4 (`PcoCamera.configure`), that `image(0)` in fifo mode removes the oldest image, the real line time and trigger delay (`sensor.trigger_delay_us`), and the minimum time between triggers (`sensor.frame_overhead_us`).
2. NI board: model, port0 width, line wiring (`board.*`), and that 100 kHz streaming has no underflow with the PC busy (raise `board.buffer_s` if needed).
3. LED rise/fall times against `led_limits.min_on_us` and the guard time.
4. OBIS: digital modulation mode and the commands in `ObisLaser.COMMANDS`.
5. Galvo scale and limits (`galvo.limit_v`, `galvo.park_v`, `galvo.settle_us`, `galvo.max_step_v`).
6. Write speed of the data disk (`storage.disk_mb_per_s`; 1.0 GB/s measured on the PC this was written on, a RAID behind a PERC H730P; Windows takes more for a while by keeping it in memory): 2 cameras x 1200 x 1108 x 2 bytes x 100 Hz = 530 MB/s.
7. Meaning of `ROI_Constant`, `ROI_height`, `ROI_width` in the existing `.wii` files.
8. Exposure outputs: the PFI wiring from each camera's SMA #4, that `configureHWIO_4_statusExpos` works with the rig's firmware, and whether counter sample 0 is board tick 0 or 1 (`NiBoard._hw_play`).
9. pyRIS start trigger out: that the auxiliary program sees the 10 ms drop between files (otherwise raise `board.recording_trigger_gap_ms`).
10. Without opto: digital outputs on their own clock (needs a board whose port0 is hardware timed, M or X series).
11. Test outputs on the page Channels: go through all of them once with a scope or by eye. A camera trigger switched by hand starts no picture, because the cameras are armed only for a run. Function generator: frequency and pulse length of each kind of output with a scope. Galvos: start with a small amplitude and check amplitude and frequency against the manual of the scan head.
12. Prime 95B: frames started by the board (edge trigger), the shortest time between two triggers, region steps, and what PyVCAM reports while it waits for a trigger (`drivers/camera/photometrics.py`).
13. pco.panda: its name as the camera gives it, trigger delay, shortest time between triggers for small regions.
14. NI boards on USB: that `do_max_rate` is given, and that streaming on four of them at once has no underflow.
15. Cameras that run at their own rate, with an oscilloscope on the exposure output and the LED line: the LED goes on after the readout and off before the exposure of the first row ends; it keeps its state between the bursts and at the start; no pulse comes out of the camera before its first exposure; the first image has the number 1; the frame period that the pco says is the one on the oscilloscope.
