# The window

What the two-photon and the widefield window have in common. The auxiliary recorder and the VR controller have fewer pages.

**On this page:** [Parts of the window](#parts-of-the-window) · [Starting and closing](#starting-and-closing) · [Reporting an error](#reporting-an-error) · [Requesting a feature or reporting an issue](#requesting-a-feature-or-reporting-an-issue) · [Cleaning up](#cleaning-up) · [Profiles](#profiles) ·
[Images and contrast](#images-and-contrast) · [Which channels are saved](#which-channels-are-saved) · [Recording](#recording) ·
[Mouse ID and notes](#mouse-id-and-notes) · [Devices and test outputs](#devices-and-test-outputs) · [Settings](#settings) ·
[Data viewer for any folder](#data-viewer-for-any-folder) · [Files of other microscopes, and NWB](#files-of-other-microscopes-and-nwb) · [Results of other programs](#results-of-suite2p-caiman-inscopix-kilosort-and-phy) · [Borders between panels](#borders-between-panels) · [Windows of their own](#windows-of-their-own) · [Look](#look)

## Parts of the window

From top to bottom:

| Part | What it shows |
|---|---|
| Top bar | what the program is doing, in words: "Idle", "Live, not saving", "Recording" with the file name and a counter of saved frames, then "Saved" or "Saved with N frames lost" |
| Top bar, right | how busy the computer is, see below |
| Problem strip | every error and every data problem, in red, until you press Acknowledge: lost frames, a refused start, a device error, settings that could not be saved |
| Main buttons | Record (also possible during Live, which it ends first), Live, Stop, Snapshot |
| Page list, left | the pages as icons. Rest the mouse on one for its name; the button above them or Ctrl+B shows all names. The usual order is the same on every computer. Drag a page up or down to put it elsewhere (or right click, *Move up*, *Move down*, *Usual order*); the order is kept in your profile. A page whose device is not here is locked and always stands below the others; the mouse shows on which machine it is. *Channels*, *Devices* and *Settings* are apart, at the lower border. *Quests* and *Optics* can be on every machine of a setup, and are switched on or off for each machine in *Settings, Pages*; *Quests* waits while its computer records |
| Footer | frames, rate, write queue, dropped frames (counted while recording), free disk |

Red means an error or data at risk, nothing else. A text that ends in "…" is shown in full when the mouse rests on it.

**On a small screen,** or where Windows shows everything larger (1920 x 1080 at 125 %), a page that needs more room than there is gets scroll
bars. Everything around it stays in view. Where something can be scrolled, the mouse wheel scrolls and leaves the fields as they are, also a laser
power or a holding current that comes under the mouse. Click a field first to change it with the wheel.

![A problem stays until acknowledged](screenshots/problem.png)

**How busy the computer is.** CPU and RAM in %, each for pyRIS and in brackets for the whole computer. Beside them the space left on the
drive of the save folder, and below it the MB/s that all programs together write there.

- Cameras that save to other drives add a column for each drive, up to four.
- A value turns red at 90 % of the whole computer. A drive turns red when it is 90 % full or busy, or cannot be reached; then its name
  stands before it.
- Rest the mouse on a number to see which drive it is, and more.
- CPU is of all cores together, as in the Task Manager under Details.

## Starting and closing

- **Starting:** once setup and profile are chosen, a checklist shows that every device has answered and every output is in its start
  state: lights and lasers off, shutters closed, LED drivers in TTL mode. It moves no stage and opens no shutter. The main window can be
  used beside it.
- **Closing:** a checklist shows every step of the shutdown: settings kept, files closed, lights and lasers off, shutters closed, every
  device released. Green is done and confirmed. Red is failed, with what to check.
- Both close by themselves after 2 s if all is well, and stay open if a step failed.
- The iris of the logo opens at the start and closes at the end, for about a second. A click skips it. It is violet until a user is chosen,
  and closes in the accent colour of that user's theme.
- **Size of the window:** the first time you use a window it fills the screen (maximised). Make it smaller, or move it, and update your profile: it
  then opens like that, on the same monitor. *Train models*, the *Data viewer* for any folder and several setups in one window belong to no profile; they
  open as you last closed them on this computer.

## Reporting an error

- **After an error:** press *Report…* in the red problem strip. **After a crash:** the next start of pyRIS asks whether you want to report it.
- A window shows the report: the error, where in the program it happened, the last steps, the versions and the setup. Say what you did, change what you like, and
  press *Open on GitHub*. The browser opens with the report as a new issue; it is sent when you press *Create* there, with your own GitHub account. pyRIS sends
  nothing by itself.
- **Everybody can read the issues.** Folders, servers, computers, users, mice, recordings, stack IDs and serial numbers are taken out before you see the text, and
  once more from what you write. Look through it all the same: pyRIS cannot know every name.
- **A security problem** does not belong in a public issue. Report it [privately](../SECURITY.md).
- **While something is recorded** the report can be written, but the browser opens only when the recording has ended.
- **The end of the log,** its last 100 lines up to the error, stands below the report. It is too long for a link, so pyRIS copies it when GitHub opens: select the marked line
  there and press Ctrl+V. If you do not want it in the issue, delete the marked line in pyRIS or on GitHub.
- On a computer without a browser or GitHub account, *Copy* takes the text along, with the end of the log.

![The report of a problem](screenshots/report.png)

## Requesting a feature or reporting an issue

Is something missing in pyRIS, or a device that you have? Or does something not work as it should, though pyRIS shows no error? Press the light bulb at the top of the window (also in the start window and in the data viewer), or
*Not listed? Request it* while you define a new setup. Choose at the top of the window:

- **Feature request:** say what is missing and what it is for.
- **Issue:** say what does not work and when it happens. The last steps, the end of the log, the setup and the versions are there already.

If you change the choice, what you have written for the other one is kept until you close the window. Then press *Open on GitHub*. It goes the same way as the report of an
error: you send it with your own GitHub account, everybody can read it, and what is private is taken out.

![A request for a feature](screenshots/request.png)

![An issue](screenshots/request_issue.png)

## Cleaning up

*Clean up* is in the start window and in *Settings*. It shows how much is in the pyRIS folder, of which kind, and opens the folder of a line.

- **Deleted, and only when you press *Clean up now*:** log files of earlier starts, and temporary files that a crash or a killed job has left behind.
- **Never deleted:** recordings and their details, snapshots, laser power logs, PSFs, 3D reconstructions, places, labels, networks, users with their profiles, settings and
  calibrations. What pyRIS does not know is not deleted either.
- Above 10 GB pyRIS says so, about a minute after its start. The usual reason is a save folder in the pyRIS folder: choose one on another drive.
- To keep the folder small for good, choose another drive in *Settings, General, Folder for the details of recordings*, too. Move the old ones there by hand.
- While anything is recorded on this computer nothing is counted or deleted.
- As before, log files older than 90 days, or beyond 500 MB, are deleted when pyRIS starts.

## Users, profiles and themes

Choose the user first, then the setup. That opens the profile this user has on this setup.

| Belongs to | What |
|---|---|
| the user, on every setup | the theme, own themes |
| the user on one setup (the profile) | everything else: imaging, channels, folders, colours, devices, optics, order of the pages, place of the window, detached windows |
| the animal or experiment, in no profile | mouse ID, notes, stimulation plan |

- **New user:** enter a name and choose a theme: Carbon, Graphite or Chalk.
- **The default theme** is preselected there and is seen before a user is chosen. It is Carbon, or what the lab enters for all its setups in
  `pyris/rigs/lab.yaml` of its [private settings](setups-and-devices.md#private-settings): `default_theme: graphite`. A user who has chosen a theme keeps it.
- **A theme of your own:** profile button in the top bar, *Theme*, *Make your own theme…* (also in the window for a new user). It begins with one of
  the three themes; change any colour with its button or its hex code, look at the preview, and save it under a name. *Change own theme* and
  *Delete own theme* are in the same menu. The three themes of pyRIS stay as they are.
  - What a colour means stays: OK is green, warnings are yellow to orange, errors and the stop of a stage are red, and the accent is not red.
  - Text must be readable, also on black, because images and graphs are black in every theme. A light theme is therefore not possible.
  - Colours of wavelengths, traces and images do not belong to a theme.
- **A user who is new to a setup** starts there with the settings of the setup. Only the theme and the own themes come along.
- **Several profiles on one setup,** for different uses: *New profile* in the start window, or *Save as new profile* with the profile
  button in the top bar. The first one is called Standard.
- **The profile button** also updates the profile, changes to another profile or user, and changes the theme. After another theme the window is then opened
  again, with the devices.
- **Closing** asks when settings were changed, except in a profile that your Windows account may not change.
- `uv run pyris --rig SETUP --profile USER` (or `USER/PROFILE`) skips the questions.

**From another computer:** a profile can hold something that pyRIS runs: a trigger script, the library of a maker, or a bitfile. If it was not entered on
this computer and the setup does not have it either, pyRIS shows it and asks before it opens the profile. It asks once on each computer, and again after a change.

### Export and import

All data of a user go into one zip file: the theme, own themes, all profiles of all setups and the choices of the data viewer. Keep it, share it, mail it to yourself, or bring it to
another computer or back after a reset.

- **Export:** in the start window choose the user, then *Export or import*, *Export the chosen user…*. Or press the profile button, *Export all data of this user…*. The names of
  folders on this computer are in it, so mind whom you send it.
- **Import:** *Export or import*, *Import a user…*. Choose the name of the user here and, for each profile, the setup that gets it. A profile of a setup with another name
  fits every setup of the same kind.
- **If there is already such a user,** pyRIS says what would be replaced. What is replaced is kept in the folder `.replaced` of the user.
- **Before anything is written,** the window lists everything that is left out.

> **An import never changes the wiring, the devices or the limits of a setup,** such as those of lasers and stages. What the file says about them is left out, and the window
> says so. If the file was made with another wiring, what depends on it (exposure and region, stimulation, optics) is left out too.

A trigger script comes along. pyRIS shows it and asks before it opens the profile for the first time, as for every profile from another computer.

Folders that are not on this computer are left out, and so are switches that would start something by themselves or delete raw data. Set these again by hand.

### On the NAS

Profiles are saved on this computer and copied to the NAS, so a user finds them on every PC. pyRIS opens without the NAS too,
and copies them later. If a profile was changed on two PCs meanwhile, the one saved last is used; the other one is kept in
the folder `.replaced` of the user, and the start window says so. If the server allows your Windows account only to read a user, that user's profiles can be opened but not
changed. Which folders are needed and which rights: [a page for your IT team](file-server.md). The folder on the NAS is still a dummy
([how to enter the real one](setups-and-devices.md#private-settings)).

## Images and contrast

- **Colours:** images are shown in the colour of their channel (ch525 green, ch610 red), those of two-photon setups in grey. While grey channels lie on top of each other, they have the colour of their wavelength. Change it with the colour button beside the
  histogram. For a colour of your own, type its hex code (`#ff8800`) under the list and press Enter, or pick it with "Other colour…".
  It is the same in live view, recording, data viewer and opto stimulation.
- **Limits:** drag the two edges on the histogram for black and white. Drag the handle on the curve between them for the gamma: up
  brightens dark parts, a double click gives a straight curve.
- **Zoom:** the histogram shows all possible values. The magnifier beside "Full range" zooms it to the limits, which also makes room for
  the handle if they are close together.
- **Auto contrast** (on at the start): the image follows its brightness all the time. The limits drawn in the histogram move only when they
  are off by more than 8 % of its axis. Dragging a limit switches it off.
- **Live images of the two-photon** have the values of black and white below the histogram, and *Auto* goes from the darkest to the brightest pixel. See
  [Viewer and Settings](two-photon.md#viewer-and-settings).

- **Back after a zoom:** the mouse wheel zooms an image or graph, dragging moves it. Then a small house appears in its upper left corner;
  it shows everything again and goes away. It is the same in every image and graph that can be zoomed.

All of this is display only and never changes the files.

## Which channels are saved

Each channel has a tick at the top right, such as "Record ch525" (two-photon: in Settings, *Recording*). Only ticked channels are saved.

- A channel without its tick stays on screen, with "Not saving" in grey above its image, and gets no file.
- It shows only what its camera or PMT gives now. Without live view or recording, its image, histogram and trace are empty.
- The ticks cannot be changed during a recording. All are set again when the program starts.
- **No tick at all: a recording without images.** *Record without images* gives everything else as usual: the start trigger, the stack ID, the stimulation,
  and with them the auxiliary recorder and the [ephys](ephys.md). Use it to record ephys alone, or to try the other programs.
  - Widefield: cameras and LEDs run for the live view. Untick *Live view during recording* too, and they stay off.
  - Two-photon: the scanner runs, because its shutter line is the start trigger. Laser and PMTs are as you set them.
  - *Recordings* lists it as "No images".
  - If the [ephys is main](ephys.md#main-and-listener), the button says *Record EEG only*: the imaging does nothing then, and *Live* can go on.

## Recording

- *Stop* during a recording asks first: Keep recording, or Stop recording.
- **Long recordings** are split into files of 5 min, each with its own stack ID. On rig2-2p and rig4-2p the scan stops and starts again between two files of a time series: about 2 s without images, and an
  auxiliary file for each. What the auxiliary recorder starts with the shutter starts anew with each file. Other setups go on without a gap. If a finished file has an
  error or more than 1 % lost frames, the recording ends.
- **No stack ID for the next file**, because the file server is away: the recording goes on in the same file, with a message in the log, and
  changes the file next time. No frame is lost.
- **The limit** is in Settings, Storage, *Limit the length of a file*, for widefield, two-photon and fiber photometry. It is on unless you
  switch it off, and the page says how long and how large such a file is. Off: a recording is one file. The formats have no largest size, but
  the lab's MATLAB reader for `.wid` refuses a file that is larger than the memory of the PC less 5 GB, and lost frames are then only judged
  at the end. The auxiliary recorder has no limit of its own: it begins a new file with each file of the main program.
- **Data viewer while recording:** finished files can be played while the next ones are recorded. It pauses whenever the recording needs
  the time.
- **Copy button** beside every stack ID (top bar, overview of several setups, lists of recordings, open recording in the data viewer): copies the
  number alone, for your notes. For a recording in several files the top bar copies all of them, "350012, 350013".
- **Recordings page:** today's recordings with their status, and below them *Primary backup* and *Check backup* with their log: the [backup](files.md#backup) by Calliopy or by pyRIS.
- **Data viewer:** plays a finished recording and plots the mean of the ROIs you draw (rectangle, circle, polygon). *Images*, "ΔF/F" shows
  every pixel divided by its median over the recording (baseline 1). Settings, Display can open it whenever a recording has ended (off by
  default). Everything else that was recorded with the same stack ID is shown in line with the images: EEG, LFP, patch clamp, the traces of fibers and of
  the photometry, the channels of the auxiliary recorder, pupil and body parts, digital inputs, events, spikes and stimulation. See [In line with the
  images](ephys.md#in-line-with-the-images). *Files of this recording* lists every file with this stack ID, and what it is.
- **Traces in the data viewer:** the panel under the images opens with the first ROI and goes with the last one, so that the images have the room. *Hide traces* and
  *Show traces* close and open it at any time, for example to see the stimulation without an ROI. It stays closed for a z series without a time series, and is lower
  for one with. A recording without images always has it.
- **Flip an image:** the two buttons at the right above each image turn it over, left to right or top to bottom. Only the view: files and traces stay as they are. It is kept for this channel
  of the setup. A button is highlighted while the image is shown the other way round than the camera recorded it.
- **Several cameras open the same way round** (widefield): all are shown as the first one lies, so a camera that sees the brain in a mirror or upside down is flipped. pyRIS knows this from the last alignment of the
  setup, or finds it by the blood vessels within some seconds. If it is not sure, the image stays as recorded. The buttons of the first image flip all; those of another image only that one, until it is aligned.
- **Channels of several cameras** (button *Align channels*, widefield): puts them over each other, so that an ROI lies at the same place of the brain in each. See
  [Align the channels](widefield.md#align-the-channels).
- **Auto ROIs of a widefield recording:** a grid or another template of ROIs, placed by a network of your lab or by hand. See [Auto ROIs](widefield.md#auto-rois).
- **Brain regions in the data viewer:** the regions that were saved with a widefield recording, as ROIs. See [Brain areas](widefield.md#brain-areas).
- **Responses in the data viewer:** if a recording has stimulation, digital inputs or events, a button beside the traces shows the
  [mean response around each trigger](stimulation.md#mean-response-around-each-trigger), for the ROIs and for all other signals.
- **Estimated spikes in the data viewer** (button *Estimate spikes* beside the traces): when each ROI was active, from its calcium trace. They are only made when
  you press it, and the next recording begins without them. Draw an ROI on a cell and choose the *Indicator* of each channel, which sets its decay time. The
  channels can have different ones, for example GCaMP6f and jRGECO1a. Those the lab has used come first. *None* is for a channel without calcium, and
  *Other* for a decay time of your own.
  - A spike makes the light jump up, and it decays with a known time. The plot shows the jumps that explain the trace best (OASIS, without any penalty).
  - Every frame counts, so *Downsample to* goes to 100 % while the button is on, and back afterwards. Long recordings then take a while to read.
  - The decay need not be exact: a factor of two hardly changes the result. Two frames per decay time are the least it needs.
  - **It is no count of spikes.** How much light one spike gives is not known, so do not compare the height between cells. Noise also gives small jumps.
  - Light from around the cell (neuropil) is not taken off. In widefield an ROI holds many cells, and the plot shows their activity together.
  - The button is there for time series, not for z series. It is for the screen only, nothing is saved.
- **Average in the data viewer:** the images are the mean of so many frames (1 to 200), up to the one that is chosen, as in the live view of the two-photon. For
  widefield, two-photon and fiber recordings, all channels alike, also as ΔF/F. Every frame of the file counts, whatever *Downsample to* leaves out. The file and
  the traces keep every frame.
- **Behaviour camera in the data viewer:** its image at the time in view is beside those of the microscope, with the pupil and the body parts.
  [More](behaviour-camera.md#in-the-data-viewer)
- **Data viewer without images:** a recording of ephys, auxiliary channels, photometry or the behaviour camera alone is in the list too, with what it has under
  *Channels*. Its signals then stand under each other on the whole page. One with stimulation alone is in the list until pyRIS is closed, afterwards use *Open file*
  with any of its files.

![Recordings](screenshots/recordings.png)
![Data viewer with regions and traces](screenshots/playback.png)
![Data viewer with ΔF/F images](screenshots/playback_dff.png)

## Mouse ID and notes

- The **mouse ID** is empty at every start. Recording without one asks first.
- It is saved under `session` in the `_acq.json` of a recording, if that file is switched on in Settings, *Storage*, with the open user
  profile as experimenter. Two-photon recordings have the mouse in their `_rois.json` too.
- *Settings, Display, Session details and notes* (off by default) adds a form with experimenter, project, experiment, awake or
  anesthetized and notes, and a note for every recording on the Imaging page.

## Devices and test outputs

The page *Channels* has the tabs **Inputs** and **Outputs**. Each lists all lines of this program, with the board of each (*Device*: its name in NI MAX and its model),
because a setup can have several boards.

- *Inputs*: if the auxiliary recorder runs in this window, its channels are here, with names, values, key and description that
  you can change ([how](auxiliary-and-vr.md)). *Other inputs* are read by the devices and not recorded, such as the exposure output of a camera. A recorder on another computer has its
  inputs on its own page *Channels*.
- *Outputs*: all lines that the boards give, and *Test outputs* beside them.
- *Device* and *Module* above each table show only the lines of one board or one part of the setup, such as *Shutters* or *Light sources*.
- The pencils change the name, the line, the board and the description. Each is seen while the mouse is on its cell. Then press *Apply*. A name or a description counts at once, also in *Test outputs*. A line or a board
  of a device counts after a restart; lines for stimulation and valves at once. A line that another output has is refused. Where all lines of a device are on one
  board, another board counts for all of them.
- *Add output*: a line of your own with a name, for whatever you connect, or a line that pyRIS knows and that has none yet. It is low except when you try it in
  *Test outputs*. On the board of the stimulation it is also a module of the page *Stimulation*, where it gets its pulses. *Remove* asks once. What a device needs, such as the line of an LED,
  goes only with the device (*Change setup* in the start window).
- All of this, what the function generators are set to, and the two filters are kept in the open user profile: for this user on this setup. Without a profile they are in `settings.yaml` of the
  setup. After a start nothing is on because of it. If somebody changes a cable, each profile that has a line of its own has to be changed too; the start window shows where a profile
  differs from the setup.

The Devices page has a card for each device, with its address and status, *Connect all*, and the log with INFO, WARN and ERROR.
*Try untested devices…* is a checklist for devices that pyRIS has never been used with, and ends in a report: see [Untested devices](setups-and-devices.md#untested-devices).

*Test outputs*, on the tab *Outputs*, switches light sources, shutters and trigger lines by hand to check the wiring. All of them go off with *All off*, when you
leave the tab or the page, and before Live or a recording. To see an output at an input of the recorder, take the panel into a window of its own: it stays on
as long as that is seen.

Each output has a **function generator**: choose a wave in place of *Steady*, enter its numbers below, and press *Start*. Several outputs can run at the same time,
each with its own wave. A changed number applies at once; all waves then begin anew together.

| Output | Waves | Highest frequency | Shortest time high or low |
|---|---|---|---|
| Lights, camera triggers, markers | square, pulses | 1000 Hz | 0.1 ms |
| Opto laser | square, pulses | 1000 Hz; 5 Hz if a shutter switches it | its shortest pulse; opening and closing time of the shutter |
| Shutters | square, pulses | 5 Hz | its opening time, at least 20 ms |
| pyRIS start trigger out | square, pulses | 1 Hz | 50 ms |
| Galvos | sine, triangle; square, ramp up, ramp down | 100 Hz; 20 Hz | |

- What is beyond these limits is refused. A galvo also stays within its voltage limit, and a square wave or ramp within its *Largest step*.
- Each pulse of the start trigger starts a recording in every program that listens, as a real one does.
- A board without a clock for its digital lines (USB-6001, USB-6009) gives waves of up to 5 Hz, timed by the computer.
- Inputs have no function generator: the board only reads them.

### Outputs that can do damage

The outputs of a two-photon microscope, the lines for stimulation, the valves, and the outputs that you have added can damage a device or give a stimulus that nobody expects. Each of them is
switched on only after two questions: a warning, which recommends to disconnect the line from everything (*I understand*), and *Are you sure you want to continue?* Enter and Escape mean no.
You are asked again after you have left the page.

- One of them at a time, and for 1 minute at most. All go off before Live, listening and a recording.
- Not while the recorder listens, and not while a stimulation is armed.
- Two-photon: the shutter opens only while the shutter of the laser is closed or its power is 0 %, because the beam stands still. Nothing else can be tried while a PMT is on. The mirrors of a
  MEMS scan head are not in the panel, because a wave that is not made for them breaks them.

| Output | Limits |
|---|---|
| Laser shutter | 5 Hz, its opening time |
| Galvos | their voltage limit, 100 Hz; square and ramps 20 Hz |
| Piezo | its voltage limits, sine or triangle, 5 Hz |
| Monitor lines, TTL of the opto laser, own outputs at the scanner board | 5 Hz, 50 ms |
| Stimulation, digital | 1000 Hz, 0.1 ms |
| Stimulation with a current or a mirror, own analog outputs | 0.1 V |
| Sound | one tone of 2 s, 0.1 V |
| Valves | 5 Hz, never longer than *longest* on the page Training |

![Devices](screenshots/devices.png)

## Settings

- The sections are in a list on the left, with *Restore defaults*, *Cancel* and *Apply*.
- Storage and Display apply at once, settings of devices after a restart.
- Applied sections are kept in `settings.yaml` in the setup's folder. It is read over `rig.yaml` at the start, so the comments in `rig.yaml`
  stay.
- A grey setting belongs to a device: change it in `devices/`.

![Settings](screenshots/settings_2_cameras.png)

### Filters and illumination

Settings, *Filters* (widefield and two-photon): the emission filter of each channel, its width, and the light. They are written into
[every recording](files.md#filters-and-illumination).

- **Each user confirms them once** with *Confirm filters*, after a look at the microscope. Until then *Filters not confirmed* stands beside the main buttons,
  and *Check filters* opens the section. Recording is possible all the same.
- The values belong to the setup, because the filters are in the microscope: they are the same for all users and profiles. If somebody changes one, or the LED of a
  channel is another one, or a channel is new, every user is asked again.
- **What stands there at first:** the number in the name of the channel is its filter (`ch525`: 525 nm), and the light is that of its LED. A channel that is named after its LED
  (`ch405` with a 405 nm LED) says *Not entered*: enter its filter.
- *No filter*: there is none in front of this camera or detector. The width may stay open.
- Two-photon: the light is the imaging laser. Its wavelength is written into each file as it is at the recording, so it is not entered here.
- They are kept in `filters.yaml` in the setup's folder, with simulated devices in `filters_simulated.yaml`. The page *Optics* is a calculation of its own and changes nothing here.

![Filters and illumination that were not confirmed yet](screenshots/settings_filters.png)

## Data viewer for any folder

Start pyRIS, choose who you are, and press **Data viewer** in place of *Next*. No setup is needed, and no device is used, so it also works on a computer
that belongs to no setup. The page *Data viewer* of every imaging setup is the same one, with the same functions, for images of any kind of setup.

- **Folder,** above the list: choose one, or paste its path. On a setup the field is empty at the start, which means the folders of that setup; the x in the field goes
  back to them. The list shows its recordings and those in all folders below it, newest first, with the folder that each
  is in. *With subfolders* leaves the ones below out. A large folder fills the list while it is looked through; the newest 1,000 are shown.
- Click a recording to open it. On a setup the newest recording of its own folders opens by itself; in a chosen folder nothing does.
- **Your choices** for the 3D view, the hologram, the search for cells, the signals and the size of a pixel are the same on every setup and here, and follow you to other
  computers with your profiles.
- What belongs to one stack ID is put together, also when images, auxiliary recorder and records are in different folders below the chosen one. Choose a folder
  above all of them. A copy of a recording is listed as a recording of its own.
- Files that only end like a recording are left out of the list: masks of cells, results of DeepLabCut, videos without the files of the behaviour camera.
  *Open file* tries to open any file.
- The folder is only read. Without a setup, the folder and the colours are kept for each user on this computer.
- What only a setup has: its flips of the view (without a setup images are shown as in the files) and the recordings of linked computers.
- While a program on the same computer records, the viewer waits. On a setup, finished files of the running recording can be seen meanwhile.

## Files of other microscopes, and NWB

The data viewer also opens recordings that were not made with pyRIS. Choose their folder above the list, or use *Open file*. Images,
ROIs, traces, ΔF/F, z series with their check, *Average each depth*, *Deconvolve*, *Hologram* and *3D*, and the search for cells work as with recordings of pyRIS.
The files are only read.

| | Files | Tried with |
|---|---|---|
| Bruker two-photon (Prairie View) | the `.xml` of the recording, or any file of a cycle, with the `.ome.tif` images beside it; the voltage recording becomes signals | real files |
| Zeiss | `.czi`; `.lsm` | `.czi`: real files |
| Nikon | `.nd2` | real files |
| TIFF | `.tif`, `.tiff`, `.btf`: OME, ImageJ, ScanImage, MetaMorph (`.stk`), plain ones, and numbered files with one image each | ImageJ: a real file; others: files made by the tests |
| Leica | `.lif`, `.lof` | not with a real file |
| Olympus, Evident | `.oib`, `.oif` with its folder; `.oir` * with its other files in the same folder | `.oif`; `.oir`: five real files with time, depth, wavelengths or one large image |
| DICOM * | `.dcm`, `.ima`: scanners, ultrasound and others. All files of a series in a folder are one recording: images of the same place are a time series, others a z series | single images and short series that come with pydicom; a scan with depth and time: made-up files |
| Femtonics (MESc, MES) | `.mesc`, and `.mes` of MES up to version 7 | `.mesc`: short real time series; everything else: made-up files |
| Imaris | `.ims`, from version 5.5 on | files made by the tests |
| PicoQuant (SymPhoTime, Leica and others) | `.ptu` with images, with [lifetimes](flim.md#lifetimes-in-the-data-viewer) | time series and single images: real files; z series: made by the tests |
| Becker & Hickl (SPCM) | `.sdt` with images, with lifetimes | one and two boards: real files; several images of a board: made by the tests |
| FLIMage | `.flim`, with lifetimes; at least 10 numbered files with one image each are one time series | two channels, `Linear`: real files; z series and other orders of the numbers: made by the tests |
| Trodes (SpikeGadgets) | `.rec`: electrodes, digital and analog inputs, motion sensors | files made by the tests |
| NWB | `.nwb`: image series, all signals with a time, trials, ROI masks, spike times of units | real files with signals; images, ROIs and units: files made by the tests |
| Inscopix | `.isxd`: images, also of several planes or two colors in turn, and exported GPIO. Inputs of the same time in the same folder are shown with the images | short real files; GPIO: files that Inscopix's own program exported |
| Scanbox | `.sbx` with its `.mat`; TTL inputs | one short real file; two channels and planes: made-up files |
| Doric | `.doric` of Studio 5 and 6: photometry and all other signals, digital inputs as events, images | short real files; images: made-up files |
| OME-Zarr * | a folder `.zarr`, versions 0.1 to 0.5: open a file at its top (`.zattrs`, `.zgroup` or `zarr.json`), or choose the folder around it. Series and plates | version 0.5: four real recordings; older versions, series and plates: made-up files |
| SpikeGLX | `.meta` with its `.bin`: Neuropixels probes, NI board, OneBox; all files of a run are one recording | short real files of each |
| Open Ephys | `structure.oebin` with its folders; the older `.continuous` | short real files, versions 0.4 to 0.6 |
| Intan * | `.rhd`, `.rhs`: one file, one for each minute, or `info.rhd` with its `.dat` files | short real files of each kind |
| Axon (pCLAMP) * | `.abf`, versions 1 and 2: every sweep at its own time, tags as events | 60 real files |
| Neuralynx * | `.ncs`; all in the folder are one recording, with events and spikes | short real files, Cheetah 1 to 6 |
| Blackrock * | `.ns1` to `.ns9` and `.nev` with the same name | short real files, versions 2.1 to 3.0 |
| Plexon * | `.plx`. A `.pl2` can only be read with the maker's library: save it as `.plx` in Offline Sorter or PlexUtil | real files |
| Spike2 (CED) * | `.smr`, `.smrx` | `.smr`: real files; `.smrx`: one real file |
| Lab Streaming Layer * | `.xdf` of LabRecorder: every stream of numbers is a signal, every stream of words is events, all at one time | four short real files |
| fNIRS | `.snirf`: light or hemoglobin of each source and detector (`S1-D2 690`: source 1, detector 2, 690 nm), other inputs, stimuli | three real files |
| TDT * | `.tsq` with `.tev`, `.tbk` and `.sev`, also of fiber photometry. The files do not say the unit of the values | short real files |

\* These need the extra `uv sync --extra other-file-formats`, together with the other extras of the setup.

fMRI, EEG and results of DeepLabCut have [a page of their own](human-recordings.md).

- **Time series or z series?** If there are more times than depths, each depth is a time series, and *Layer* chooses it, as with a piezo. Otherwise it is
  a z series, or several one after the other. ImageJ calls all images "slices" if nobody has told it what they are: more than 200 without a step in z are taken
  for times. Positions, scenes and the images of a Leica project are chosen with *Layer*, too.
- **Show as z series:** a file that names no frame rate may hold depths and not times, as a plain TIFF does. The button below the images shows them as a z series, once you have entered the step in z.
  It counts until another file is opened; the file is not changed.
- **Size of a pixel, step in z and frame rate** come from the file. What the file does not say stays unknown, and the line above the images says so. *Deconvolve* asks for what it needs of it.
- **Values** of 8 and 16 bits stay as they are. Others (32 bits, decimals) are shown in 16 bits, multiplied by a power of ten if needed; the line above the images says
  by how much. ΔF/F does not change by it.
- **Whole slides** and other images above 67 million pixels are shown at a smaller size, if the file has one.
- **Bruker:** the voltage recording is lined up with the first image of its cycle if the scan has started it, otherwise only roughly, by the times in the `.xml`. The
  signals line says which. Raw data that Prairie View has not converted to TIFF yet cannot be opened. Pulses of *Mark Points* are not shown.
- **Femtonics:** each measurement (`MUnit`, in `.mes` files `DF`) of the file is a *Layer*, those that MESc keeps as a reference come last. Values and the way up are those of MESc: some files have
  the values upside down, others with the dark level of the detector. Where that makes some negative, they are halved, so that all fit into 16 bits.
  - *Line and point scans:* the line of each time is shown at least 16 pixels high, so that ROIs can be drawn on it. *Chessboards and ribbons:* the ROIs lie side by side in one
    image, as in the file. *Volumes and several layers:* each depth is a time series.
  - Analog inputs and all other curves of a `.mesc` file become signals. Their names begin with the measurement, and those of the first one shown are lined up with its images.
  - If MESc paused during a recording, the line above the images says when and for how long. ROIs drawn in MESc are not shown.
- **NWB:** signals and images have the times of the file, counted from the first image. Trials can be chosen as events, for the mean response around them. Images are
  taken as [time, x, y], as the standard says; a file that has them the other way round is seen mirrored at its diagonal. *ROIs of NWB* shows the ROI masks of these images.
  Sorted units are events, a row for each. Not shown: images that are in a file beside it.
- **Electrodes and patch clamp:** each recording is listed once, whichever of its files you open. Digital inputs, comments and spikes in the file are events, for the mean response around them.
  Where a recording has pauses, sweeps or lost samples, the traces have a gap at the right time; if the file does not say how long a pause was, a message says so.
  Digital lines are not searched for in files above 2 GB. They are then only shown as a signal. SpikeGLX: a compressed `.cbin` has to be unpacked with mtscomp first.
- **DICOM:** files without an ending are not found; give them the ending `.dcm`. The name of the person in the files is not shown.
- **Olympus `.oir`:** maps of several places and scans along a line cannot be shown.
- **Inscopix:** `.gpio` and `.imu`, as the box writes them, cannot be read. Export them as `.isxd` in Inscopix Data Processing. Images with two colors in turn have two channels: the file does not say in words which one is green.
  The size of a pixel is not shown, because the file has that of the sensor, not that in the brain.
- **Trodes:** also recordings of loggers without a cable, once Trodes or its *DataLoggerGUI* has made a `.rec` file of them. The electrodes are named by their nTrode, `3-1` is the first one of
  nTrode 3; of the other inputs, those that were displayed in Trodes are there. A Trodes file has no images. Missing samples, as of a radio link, leave a gap at the right
  time, and a message says how many. A recording in several parts is opened part by part. Position tracking and spikes that Trodes keeps in files beside it are not shown.
- **In the list,** a TIFF counts as a recording if it has more than one image. Figures and masks are left out. A `.ptu` counts if it has images; the photons that pyRIS has saved beside its
  own images are not listed, *Open file* opens their recording.

### Results of Suite2p, CaImAn, Inscopix, Kilosort and Phy

What these programs have found is shown with the recording that it belongs to. It is not a recording of its own, and nothing in it is changed.

| | Files | What you see | Tried with |
|---|---|---|---|
| Suite2p | the folder `suite2p` with `plane0`, ... | *ROIs of Suite2p*; brightness, brightness without neuropil, and estimated spikes of each cell. Only what counts as a cell (`iscell.npy`) | real files |
| CaImAn | `.hdf5` | *ROIs of CaImAn*; ΔF/F, traces without noise and estimated spikes of each accepted cell | real files |
| Inscopix | `.isxd` with cells or events | *ROIs of Inscopix*; the trace of each cell that was not rejected, and its events | one real pair of images and cells; events: a file that Inscopix's own program wrote |
| Kilosort, Phy | the folder with `params.py` | each unit as a row of events, named by its group and its strongest electrode, and its spikes per second. Units called "noise" are left out | real files of Kilosort 2.5 and 4, without their raw data |

- **Found by itself:** if the folder is beside the recording, or below it in a folder with a usual name such as `suite2p`, `kilosort4` or `analysis`. Cells must be of images with the same size and number (Inscopix: of the same time);
  if Suite2p names another file beside this one, they are not shown. Units must name the raw data of this recording in `params.py`.
- **Chosen by you:** press *Show with it* under *Files of this recording*, then *Add file*, and choose `stat.npy`, the `.hdf5`, the `.isxd` or `params.py`. This is kept for the recording. *Take out* removes it again.
- **ROIs:** press *ROIs of Suite2p* below the images. They are ROIs like those that you draw: pyRIS reads their traces from the images as well. The program's own traces are under *Signals*.
- **Several files sorted together:** the files that come before this one in `params.py` have to be beside it, because the times count through all of them.

## Borders between panels

- Drag the short line between two panels or images; they change their sizes when you let go. A double click on it brings back the usual ones.
- A column of settings keeps the width it was given when the window gets larger; images and graphs share the rest. A column does not get
  narrower than what is in it needs.
- The profile keeps the borders.

## Windows of their own

- Right click on an image, a plot, a panel, a table or a log, or on a page in the list on the left, and choose *Detach*. This works on every page of
  every window, also in *Train models*, the *Data viewer*, *Spine3D* and *Hologram*, and in the overview of several setups.
- Any number of them can be out, in any size, maximised or full screen (F11, Esc goes back), on any monitor.
- The arrow into the frame, or closing the window, returns it to its place, in its old size.
- Windows that come close snap to each other or to the main window.
- The profile keeps which ones are out, where and on which monitor, and opens them there again. If that monitor is missing, they open on
  one that is there.

## Look

There is one look, the lab style: dark grey, sky-blue accent, Source Sans 3 and JetBrains Mono. It follows the Keller lab GUI guidelines
v2.0.0 (KellerLabFMI/lab-standards) and comes only from the `labstyle/` folder, an unchanged copy from that repository. To change it,
change it there and copy the folder again. Never edit `labstyle/` here.

`uv run python tools/screenshots.py` takes pictures of all pages with simulated devices, in `data/screenshots`, and renews those of these
pages. With a folder behind it, the pictures go only there; `--parts` takes some of them. The
[screenshot library](https://claude.ai/artifact/5m3kWZwCQPbDZN8vHnHeM8) shows them all.
