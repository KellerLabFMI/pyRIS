# When something goes wrong

## First look here

| What you see | What it means, and what to do |
|---|---|
| A **red strip** in the window | An error. Read it, solve what it says, then press *Acknowledge*. It does not go by itself, so that nobody misses it |
| A **page with a lock** | Its device is on another computer, or does not answer. Rest the mouse on the page for the reason. *Connect all* on the page *Devices* looks for the device again |
| *Simulated devices* cannot be unticked | Nobody has said yet that the wiring of this setup was checked. See [Your own setup](new-setup.md#use-the-real-devices) |
| *Private settings … are missing* | pyRIS does not find the folder with [what belongs to your lab](lab-config.md). Without it no hardware is used |
| *Test stack IDs* | No folder for the numbers is entered, or the devices are simulated. The numbers count from 1, on this computer only. See [Stack IDs](files.md#stack-ids) |
| Recording is refused | The text beside the button says why: no space, a folder that cannot be written, a server that does not answer, a stimulation that is used but not armed |
| *Saved with N frames lost* | See [Lost frames](files.md#lost-frames) |
| The images are only noise | Laser power, shutter and the PMTs (two-photon), or the LED (widefield). They are off or at 0 after each start |
| A package is missing | Install the [part of pyRIS](installing.md) for this device, and name all parts of the setup in one command |
| The drivers are there, but a device does not answer | Close the program of its maker. Most devices speak to one program at a time |

## A recording goes on

Two things that would have cost you a recording, and do not.

**The disk is full, or the file server is gone for a moment.** The raw data wait in memory, pyRIS says so, and they are written as soon as it works again. Make space, or bring the server back. How long this can last depends on the memory. If nothing more comes in, a disk that takes nothing is given up after about a minute (behaviour camera: 10 s).

**The window crashes, or is ended by force.** A small window says until when the recording goes on, and has a button that stops it. Then all files are closed and all outputs switched off. A pyRIS that you start meanwhile waits for it.

| Program | Goes on until | Not without the window |
|---|---|---|
| Widefield, two-photon time series | the planned end | the stack ID of a next file (it goes on in the present one), `_acq.json`, reference images |
| Two-photon z series | it ends at once, because the window moves the stage | |
| Auxiliary recorder, photometry with a detector, behaviour camera | the start signal ends | stimulation, training and behaviour events |
| Ephys | it ends at once, because its currents need somebody who looks | |

If a single device fails, the others go on: when one camera is lost, the other records to the end.

## The log

The page *Devices* shows the log. Each start of pyRIS also writes a file in `logs/`: what was pressed, each command with its result, what was sent to the devices, and all messages.

```
uv run pyris --debug
```

shows all of this on the command line as well.

> The log file has names of folders and computers in it. Do not attach it to an issue. Use *Report…*, which takes them out.

## Report an error

1. Press **Report…** in the red strip. After a crash, the next start of pyRIS asks whether you want to report it.
2. A window shows the report. Say what you did, and change what you like.
3. Press *Open on GitHub*. The browser opens with the report as a new issue.
4. Your clipboard has the end of the log. Select the marked line in the issue and press Ctrl+V. If you do not want the log in it, delete that line.
5. Press *Create* on GitHub.

pyRIS sends nothing by itself. It is you who sends it, with your own GitHub account.

![The report of a problem](screenshots/report.png)

**Everybody can read the issues.** Folders, servers, computers, users, mice, recordings, stack IDs and serial numbers are taken out before you see the text, and once more from what you write. Look through it all the same: pyRIS cannot know every name.

- **While something is recorded** you can write the report, but the browser opens only when the recording has ended.
- **No browser or GitHub account here?** *Copy* takes the text along, with the end of the log.
- **A security problem** does not belong in a public issue. Report it [privately](../SECURITY.md).

## Ask for a feature or a device, or report an issue

Is something missing? Or does something not work as it should, though pyRIS shows no error? Press the light bulb at the top of the window. It is also in the start window and the data viewer, and as *Not listed? Request it* while you define a new setup.

1. Choose at the top what it is:
   - **Feature request:** say what is missing and what it is for.
   - **Issue:** say what does not work and when it happens. The last steps, the end of the log, the setup and the versions are there already.
2. Give it a title of a few words, and press *Open on GitHub*. It goes the same way as the report of an error: with your own account, and without what is private.

If you change the choice, what you have written for the other one is kept until you close the window.

![An issue in your own words](screenshots/request_issue.png)

## The disk is filling up

**Clean up**, in the start window and in *Settings*, shows how much is in the pyRIS folder and of which kind.

| | |
|---|---|
| **Deleted**, when you press *Clean up now* | log files of earlier starts, and temporary files that a crash has left behind |
| **Never deleted** | recordings and their details, snapshots, laser power logs, PSFs, 3D reconstructions, places, labels, networks, users with their profiles, settings, calibrations, and everything that pyRIS does not know |

pyRIS tells you when its folder is above 10 GB. The usual reason is a save folder inside it: choose one on another drive. To keep the folder small for good, move the [details of the recordings](files.md#where-they-are) to another drive too, in *Settings, General*.

<details>
<summary>When does it count and delete?</summary>

About a minute after the start pyRIS looks at the size. While anything is recorded on this computer, nothing is counted or deleted. Log files older than 90 days, or beyond 500 MB, are deleted at the start of pyRIS without asking.

</details>
