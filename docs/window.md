# The window

Every program of pyRIS has the same frame: a bar at the top, buttons, a list of pages on the left, and a line at the bottom. Learn it once and you know it for two-photon, widefield, ephys and all others.

![The window during a recording](screenshots/twophoton_acquire.png)

| Section | |
|---|---|
| [What is where](#what-is-where) | the parts of the window, and what red means |
| [Starting and closing](#starting-and-closing) | the two checklists |
| [Users, profiles and themes](#users-profiles-and-themes) | what is kept for whom |
| [Images and contrast](#images-and-contrast) | colours, limits, zoom |
| [Recording](#recording) | what is saved, long recordings, recording without images |
| [Arrange the window](#arrange-the-window) | borders, windows of their own, order of the pages |
| [Settings](#settings) | where they are kept, and when they count |

## What is where

| Part | What it shows |
|---|---|
| **Top bar** | What the program is doing, in words: *Idle*, *Live, not saving*, *Recording* with a counter of saved frames, then *Saved*. On the right, [how busy the computer is](#how-busy-the-computer-is), and your profile |
| **Problem strip** | Every error, in red, until you press *Acknowledge*. It is only there when something is wrong |
| **Buttons** | *Record*, *Live*, *Stop*, *Snapshot*. *Record* also works during *Live*, which it ends first |
| **Pages**, on the left | Rest the mouse on an icon for its name. Ctrl+B shows all names |
| **Bottom line** | Frames, rate, frames waiting to be written, dropped frames, free disk |

**Red means an error, or data at risk.** The only other use is the button that stops a stage or a manipulator. So if nothing is red, nothing is wrong.

![A problem stays until it is acknowledged](screenshots/problem.png)

**Pages with a lock** belong to a device on another computer. Rest the mouse on one to see which. They always stand below the pages that you can open.

**On a small screen**, a page that does not fit gets scroll bars. The mouse wheel then scrolls and never changes a number by accident, such as a laser power under the mouse. To change a field with the wheel, click it first.

### How busy the computer is

Processor and memory are given twice: for pyRIS, and in brackets for the whole computer. Beside them is the drive of the save folder: the space that is left, and how many MB per second all programs together write to it.

- With several drives there is a column for each, up to four.
- A value turns red at 90 %, and also if a drive cannot be reached.
- Rest the mouse on a number for more.

## Starting and closing

**At the start** a checklist shows that every device has answered and every output is in its start state: lights and lasers off, shutters closed. It moves no stage and opens no shutter. You can already use the window beside it.

**When you close pyRIS** a second one shows each step of the shutdown: settings kept, files closed, lights and lasers off, shutters closed, devices released.

| Colour | Meaning |
|---|---|
| green | done and confirmed by the device |
| red | failed. The line says what to check |

Both go away after 2 s if all is well, and stay open if a step failed.

The first time you use a window it fills the screen. Make it smaller or move it and update your profile: it then opens there, on the same monitor.

## Users, profiles and themes

You choose a user first, then a setup. That opens **your profile** on this setup.

| Belongs to | What |
|---|---|
| you, on every setup | the theme, the kind of [checksum](files.md#checksums), and your choices in the data viewer |
| you, on one setup (the profile) | everything else: imaging, channels, folders, colours, devices, optics, order of the pages, place of the windows |
| the animal or the experiment, in no profile | mouse ID, notes, stimulation plan |

- **New to a setup?** You begin with the settings of the setup. Only what belongs to you everywhere comes along.
- **Different experiments?** Make several profiles, with *New profile* in the start window or *Save as new profile* at the profile button. The first one is called Standard.
- **The profile button**, at the right of the top bar, updates the profile, changes to another profile or user, and changes the theme. The window is then opened again, and the devices with it.
- **Closing** asks if settings were changed since.
- `uv run pyris --rig SETUP --profile USER` skips the questions. Another profile than the first is `USER/PROFILE`.

**The same user on every computer.** Profiles are saved on this computer and copied to a folder on the file server, if [your lab has named one](lab-config.md#what-goes-into-labyaml). pyRIS also opens when the server is away, and copies them later. If a profile was changed on two computers meanwhile, the one saved last counts. The other one is kept in `users/.replaced`, and the start window says so.

## Images and contrast

None of this changes the files. It is only for your eyes.

- **Colour:** each channel has one, such as green for ch525. The button beside the histogram changes it. For a colour of your own type its hex code (`#ff8800`) under the list and press Enter, or pick it with *Other colour…*. It is the same in live view, recording and data viewer.
- **Limits:** drag the two edges on the histogram for black and white.
- **Gamma:** drag the handle on the curve between them. Up brightens the dark parts. A double click makes the curve straight again.
- **Magnifier:** the histogram shows all possible values. The magnifier zooms it to your limits, which helps if they are close together.
- **Auto contrast** is on at the start: the image follows its own brightness. Dragging a limit switches it off.
- **Zoom:** the wheel zooms an image or graph, dragging moves it. A small house then appears in its upper left corner and brings everything back.

## Recording

### Choose what is saved

Each channel has a tick at the upper right, such as *Record ch525*. Only ticked channels get a file. A channel without its tick stays on screen, with *Not saving* above it. The ticks cannot be changed during a recording, and all are set again when the program starts.

<details>
<summary><b>Recording without images</b>, for example ephys alone</summary>

Untick all channels. The button then says *Record without images*. Everything else works as usual: start trigger, stack ID and stimulation, and with them the auxiliary recorder and [ephys](ephys.md).

- **Widefield:** cameras and lights run for the live view. Untick *Live view* in the panel *Recording* too, and they stay off.
- **Two-photon:** the scanner runs, because its shutter line is the start trigger. Laser and PMTs are as you set them.
- The page *Recordings* lists it as *No images*.
- If the [ephys is the Main](ephys.md#main-and-listener), the button there says *Record … only*. The imaging then does nothing, and *Live* can go on.

</details>

### Mouse ID and notes

The mouse ID is empty at every start, so that no recording gets the mouse of yesterday. If you record without one, pyRIS asks first.

*Settings, Display, Session details and notes* adds a form for experimenter, project, experiment, state of the animal and notes, and a note for each recording. It is off at first.

<details>
<summary>Where the mouse ID is saved</summary>

In `_acq.json`, if you have switched that file on in *Settings, Storage*. Two-photon recordings also have it in `_rois.json`. The user of the open profile is saved as the experimenter.

</details>

### Long recordings

A long recording is divided into files of 5 minutes. Each has its own stack ID, and no frame is lost between them.

- **Why:** a finished file is checked at once. If it has an error or more than 1 % lost frames, the recording ends, and you do not find out hours later.
- **Change it:** *Settings, Storage, Limit the length of a file*. The page says how large such a file is.
- **The file server is away** and there is no number for the next file: the recording goes on in the same file, and changes the file later. No frame is lost.

<details>
<summary>What to know before you switch the limit off</summary>

The formats have no largest size. But the lab's MATLAB reader for `.wid` refuses a file that is larger than the memory of the computer less 5 GB, and lost frames are only judged at the end. The auxiliary recorder has no limit of its own: it begins a new file with each file of the main program.

</details>

### Stop, copy, look

- *Stop* during a recording asks before it ends anything.
- The **copy button** beside a stack ID copies the number for your notes. For a recording in several files the top bar copies all of them: `350012, 350013`.
- The page *Recordings* lists the recordings of today with their state.
- The *Data viewer* can play finished files while the next ones are recorded. It waits whenever the recording needs the time.
- *Primary backup* and *Check backup*, on the same page, [copy them](backup.md) to the file server.

## Try the wiring

**Devices** has a card for each device, with its address and its state, and the log. *Connect all* looks for them again. *Try untested devices…* leads you through the [first use of a device](devices.md#untested-devices).

**Channels** lists all lines with their boards, in the tabs *Inputs* and *Outputs*. *Test outputs* there switches lights, shutters and trigger lines by hand, or gives them a wave. All of them go off when you leave the page or start *Live* or a recording. How, and the limits: [Channels and test outputs](channels.md).

![Devices](screenshots/devices.png)

## Arrange the window

**Order of the pages:** drag a page up or down in the list, or right click it. *Usual order* undoes it. *Channels*, *Devices* and *Settings* always stay at the lower border.

**Pages that you do not need:** *Quests* and *Optics* can be switched off for each computer in *Settings, Pages*.

**Borders:** drag the short line between two panels. A double click brings back the usual sizes.

**Windows of their own:** right click an image, plot, panel, table or log, or a page in the list, and choose *Detach*.

- Put them on any monitor, in any size. F11 makes one fill the screen, Esc goes back.
- Windows that come close snap to each other.
- Close the window, or press the arrow in it, to put it back.

Your profile keeps all of this. If a monitor is missing the next time, the windows open on one that is there.

## Settings

The sections are in a list on the left. *Apply* saves what you changed.

| Section | Counts |
|---|---|
| *Storage* and *Display* | at once |
| settings of devices | after pyRIS is started again |

- A **grey** setting belongs to the device itself, and is in its file in `devices/`.
- A **locked** one was entered [for the whole laboratory](lab-config.md).
- Without a profile, changes are kept in `settings.yaml` in the folder of the setup. Its `rig.yaml` is never changed, so the comments in it stay.

![Settings](screenshots/settings_2_cameras.png)
