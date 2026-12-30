# Backup

Copy recordings to your server and check the copies, on the page **Recordings**, below the list. The backup takes the details of a recording too, such as `_stim.csv`, which are in another folder and easily forgotten.

![The page Recordings, with the backup below the list](screenshots/recordings.png)

| Button | |
|---|---|
| **Primary backup** | copies what is not there yet. Nothing in the backup is ever written over |
| **Check backup** | changes nothing. It says which file is missing, different, or in the wrong folder |

## Make one

1. Choose which recordings: made today, of the last 7 days, all in the save folders, or by stack ID (`350012, 350020-350031`).
2. Press *Primary backup*. The first time pyRIS asks for a folder on your server, if your [private settings](lab-config.md#what-goes-into-labyaml) do not name one.
3. Watch the log. A dot stands after each line: green is done, yellow a warning, red an error. All errors are repeated at the end.

Each file goes to `<user>/<mouse>/S1-T350012_ch525.wid`. **Enter the subject ID when you record,** otherwise the folder is `no_mouse_ID`.

- **A recording comes first.** While pyRIS records on this computer, the backup stands still.
- **When you close pyRIS,** it asks if recordings of the last 7 days have no backup yet.
- ***Stop*** ends a backup. The next one goes on from there.
- Recordings that were started by hand and have no stack ID are not included.

## Who makes the backup

*Backup by*, beside the buttons:

| Choice | Copies | Sorted by |
|---|---|---|
| *pyRIS alone* | all chosen recordings. **The right choice for labs without Calliopy** | user and mouse as pyRIS knows them |
| Calliopy with ExpLog (usual at the Keller lab) | only recordings that are in the ExpLog | user and mouse of the ExpLog |
| Calliopy without ExpLog | all chosen recordings | user and mouse as pyRIS knows them |

Calliopy is the Keller lab's program for processing recordings, and the ExpLog its list of experiments. As long as Calliopy, or its functions for backups, are not found, pyRIS makes the backup itself and says so.

## All computers at once

The button also asks the other computers of the setup to back up their files. All files with one stack ID come into the same folder, and the log shows what the others do.

- pyRIS has to be open there. If it is not, the log says so, and that part is done when it is opened within 7 days.
- Each computer copies only its own files, and only while it does not record.

## Details

<details>
<summary>How pyRIS copies and checks</summary>

- It first checks that there is enough space.
- A file gets its name only when its copy is complete. With *Compare whole files* it is also read again and compared by its [checksum](files.md#checksums).
- If a file of that name has something else in it, the log has an ERROR line, and the file in the backup stays.
- *Check backup* compares size, content and time, and finds files that are under another user or mouse or there more than once. For stack IDs that you enter, it also lists what is only in the backup, and what has a single copy left.
- **Images that ended too early:** it compares the sizes of `.bin` and `.lvd` of each recording. If the `.bin` is at most 5 times as large, but not in all recordings of the same mouse and day, it is an error.
- **User and mouse** come from the file of the [stack ID](files.md#stack-ids), else from `_acq.json` or `_rois.json`. If ephys is the Main, the file of the stack ID does not have them.
- **The mouse belongs to somebody else:** if the backup has its folder under another user, the files go there, and the log says so. If several users have a mouse of that name, they go to the user who recorded, with a warning.
- **The combined file** `S1-T350012.nwb` is always copied beside the separate files. One that was made again takes the place of the older copy, unless it is smaller.

</details>

<details>
<summary>Settings for the whole lab</summary>

In [`lab.yaml`](lab-config.md#what-goes-into-labyaml) of your private settings. Calliopy and pyRIS read the same entries.

| Entry | Meaning |
|---|---|
| `storage_path` | where pyRIS copies to: a folder on a server, or a list of them. They must exist |
| `backup_by` | `explog` (usual), `calliopy` or `pyris`. A user can choose another one on the page |
| `enforce_calliopy` | `true`: only Calliopy makes the backup. If it is missing, nothing is copied. The buttons then ask you to check `calliopy_python` and `explog`; *Check again* looks once more, and goes on if Calliopy is there |
| `explog` | the ExpLog as an SQLite file. Empty: the Python package `calliopy_config` of lab-config connects to it |
| `calliopy_python` | the Python that has Calliopy. Empty: `.venv` in lab-config, else that of pyRIS. Needed with a common lab-config on a server, because an `.venv` there is not looked for |

Without `storage_path`, the folder that you choose on the page holds for this computer (`data/backup_storage.json`).

</details>

<details>
<summary>For programmers: how the computers and Calliopy work together</summary>

- `data/recorded_data.json` in the pyRIS folder, which the button *Recorded data…* shows, lists every program of the setup with all folders that it saves into and what is in them. Calliopy looks only there. `"here": false` is a program on another computer.
- pyRIS calls `calliopy.backup.primary_backup` and `calliopy.backup.check_backup`. What they get is described in [calliopy_backup.py](../src/pyris/engine/calliopy_backup.py).
- The computers reach each other by small files in `.pyris_backup` in the first folder of `storage_path`, or without one in the [shared folder of the Main](several-computers.md). Without either, and for simulated setups, only the computer with the button does something.

</details>
