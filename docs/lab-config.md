# Private settings of a lab

pyRIS is public. Names of computers, folders on your file server and similar things therefore live in a folder of your own, called **lab-config**.

You need it once you record with real hardware, so that each computer knows which setup it is. To try pyRIS you do not need it.

| Private, in lab-config | Public, in pyRIS |
|---|---|
| Windows names of the computers | devices |
| folders on the file server and on each computer | wiring and ports |
| what your lab wants for all its setups, such as file names and backups | limits |

> **Passwords and tokens** belong into neither. pyRIS needs none; if that ever changes, they go into environment variables of the computer.

## Make one

1. In the start window press *Choose lab-config* and choose a folder on your file server.
2. Press *Make a template here*. The folder gets a README that says what belongs where, a `lab.yaml` for all setups, and one file for each computer, with examples behind a `#`. Files that exist are never changed.
3. Open the file of a computer, enter its Windows name, remove the `#` where you need a line, and **delete the line `template: true`**. Until then the file counts as missing.
4. Start pyRIS again.

On the other computers only step 1 is needed.

**What pyRIS does with it.** Each computer keeps a copy in `data/lab-config` and renews it when pyRIS starts. If the server does not answer within 3 s, pyRIS uses the copy and says so in the start window. So always change the common folder, never the copy. A change counts from the next start on, never during a recording.

<details>
<summary>With git instead of a common folder</summary>

Keep lab-config as a private repository, and clone it beside the pyRIS folder, or name its folder in the environment variable `LAB_CONFIG`. pyRIS looks at `LAB_CONFIG` first, then at the folder chosen in the start window, then for a clone beside itself.

The lab that wrote pyRIS does this with its private repository [lab-config](https://github.com/KellerLabFMI/lab-config).

</details>

**Who may change it?** Everybody who can write in the folder changes the settings of all setups. So let only a few people write there ([rights on a file server](file-server.md#the-folders)). If you want more, pyRIS can accept only what [an admin has signed](signed-lab-config.md). That is off by default.

**Start values or fixed?** Most entries are start values that a user can still change. What nobody may change goes under `enforce`: [Settings that nobody can change](enforced-settings.md).

## What goes into the file of a computer

One file for each computer: `pyris/rigs/<setup>/rig.yaml`, named after the setup that this computer opens. It is merged over the public file of the same setup and may contain any of its settings.

```yaml
rig:
  computers: [PC-NAME]        # the Windows name; once, for all that runs on it
parts:
  vrcontrol:                  # a part of the setup: the folder inside it
    ball: {resource: 'USB0::...'}
  behaviour:
    camera: {name: cam0}
```

If the file is missing, or still a template, the hardware of the setup is not used, and the start window says what to do.

<details>
<summary>Parts, units and programs in the folder of another setup</summary>

- A unit of a part is written `vrcontrol/A`.
- A program that is in the folder of another setup gets its whole place. For example, the EEG of rig2-wf-1c runs on the Aux computer, so its section `rig2-wf-1c/eeg` is in the file of rig2-wf-1c-aux.
- A section whose name fits nothing on that computer is not used. The start window says so.
- A file for one part alone (`pyris/rigs/rig1-wf-2c-aux/behaviour/rig.yaml`) is not read.
- `--simulate` works without private settings, and so does `--config`, which reads only the file that it names. Where [only a signed lab-config counts](signed-lab-config.md), `--config` needs `--simulate`.

</details>

## What goes into lab.yaml

`pyris/rigs/lab.yaml` holds for all setups together. Every entry is optional.

| Entry | What it does | More |
|---|---|---|
| `user_folder` | a folder on the server for the users with their profiles, so that they find their settings on every computer. It must exist and be writable. At the first start everything is copied there | [Users](users.md), [rights on the server](file-server.md) |
| `user_names` | how the name of a new user has to look, or a list of the names that are allowed. Users that exist keep theirs | [Users](users.md) |
| `update_at_start` | whether `pyRIS.bat` updates pyRIS: `always`, `ask` or `never` | [Installing](installing.md#start-with-a-double-click) |
| `file_prefix` | the start of all file names | [Files](files.md#names) |
| `default_theme` | the theme of everybody who has not chosen one: `carbon`, `graphite` or `chalk`. Without it: Carbon | [Themes](users.md#themes) |
| `formats` | the [file formats](files.md#formats) for all setups | |
| `devices` | what the lab has, see [below](#show-only-the-hardware-of-your-lab) | |
| `rooms` | the names of the rooms, see [below](#devices-rooms-and-brain-regions-of-your-own) | |
| `quest_folder` | a common folder for the answers of the [Quests](quests.md) | |
| `notes_folder` | where notes are kept | |
| `enforce` | settings that nobody can change, such as limits and the first stack ID | [Enforced settings](enforced-settings.md) |
| `storage_path`, `enforce_calliopy`, `backup_by`, `explog`, `calliopy_python` | where recordings are copied to, and which program does it | [Backup](backup.md) |

Folders that are entered here cannot be changed on the *Settings* page, and no profile keeps them. A new address in `lab.yaml` therefore reaches every user.

### Show only the hardware of your lab

With the tick *Only hardware of this lab*, the window for a new setup offers

- every device that a setup of the lab names, if the computer of that setup has a private file that is filled in,
- every device in the list `devices` of `lab.yaml`, for what is on the shelf:

  ```yaml
  devices: [kinetix, ni-pcie-6363, obis-473]  # names of the files in devices/, without .yaml
  ```

- what needs no further hardware, such as signals, and other tasks of an NI board as soon as the lab has one.

It is only a filter. Without a lab-config, everything is shown.

### Devices, rooms and brain regions of your own

- **Devices and signals:** put a file like those in `devices/` of pyRIS into `pyris/devices/` of the lab-config. It appears in all lists as if it were part of pyRIS, for example a signal with the channel name that your analysis looks for. A file with the same name as one of pyRIS takes its place. It can only use drivers that pyRIS has. A file with a mistake is left out, and the start window says why.
- **Rooms** of the setups have their names in `lab.yaml`: `rooms: {rig5: Rig 5}`.
- **Brain regions** are files in `pyris/brain-map/`, see [Brain areas](brain-areas.md).
