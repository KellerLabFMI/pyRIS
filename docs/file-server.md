# Folders on a file server: a page for your IT team

pyRIS runs without a file server. With one, everybody finds the same profiles on every setup, and stack IDs are unique in the whole lab. This page says which folders pyRIS uses there and which rights they need. Its middle part, [For the IT team](#for-the-it-team), can be passed on as it is.

> Not tested on a real file server yet: how pyRIS behaves when a server refuses to write was tested with an imitated one. Try the [check at the end](#check-it) before you rely on it.

**On this page:** [What you get](#what-you-get) · [For the IT team](#for-the-it-team) · [One account for each person, or one for the setup](#one-account-for-each-person-or-one-for-the-setup) · [Several Windows accounts on one computer](#several-windows-accounts-on-one-computer) · [Check it](#check-it)

## What you get

- **Everybody can read and use all profiles.** So a colleague can record with your settings.
- **Each person can change only their own.** If a Windows account may not write the folder of a user, pyRIS says so when that user is chosen. The profiles can be opened, and what is changed holds until pyRIS is closed, or is saved as a copy.
- **Nothing waits for the server.** pyRIS works with the copy on its own computer. A folder that is refused, or a server that is away, never stops a recording or the closing of the program.

These rights are the real protection: without them everybody can change everybody's profiles. A lab can also switch on a [PIN for users](window.md#pin). It works without rights on the server, but it only prevents mistakes.

## For the IT team

pyRIS is a program that records data at microscopes. It uses ordinary files in shared folders: no database, no service on the server, no administrator rights. It reaches the server with the Windows account that is signed in.

### The folders

You need only those that the lab wants to use. All must exist, because pyRIS never makes the top folder itself.

| Folder | Entry in pyRIS | Who reads | Who writes |
|---|---|---|---|
| Users and their profiles | `user_folder` | everybody | **each person only in their own subfolder** |
| Stack IDs (running numbers) | `stack_id_folder` | everybody | everybody who records. No clean-up may ever delete files here: their numbers would be given out again |
| Notes about recordings | `notes_folder` | everybody | everybody who records |
| Places of the mice (two-photon) | `mouse_folder` | everybody | everybody who records |
| Quests (labelling images) | `quest_folder` | everybody | everybody who takes part |
| Backup of the recordings | `storage_path` | everybody | everybody who records |
| lab-config (private settings of the lab) | chosen in the start window | everybody | only those who look after the setups. pyRIS can also [accept only what they signed](signed-lab-config.md) |

- **"Writes" means Modify**, not only Write. pyRIS writes a new file beside the old one and then puts it in its place, so that a file is never half written. That needs the right to delete.
- All folders except the backup are small: many files of a few kB.
- Snapshots or backups of the server are welcome in all of them.

### The folder of the users

Each user has one subfolder, with everything that belongs to them, also what was deleted or replaced:

```
pyris-users\
    Anna\            only Anna's account writes here
    Bert\            only Bert's account writes here
```

The name of the subfolder is the name that the person chooses in pyRIS. It need not be the name of the Windows account.

The simplest way is that people make their own subfolder, as with home folders. pyRIS does it when a new user is created. Whoever makes it becomes its owner and may write in it, all others only read.

| On `pyris-users` | Right | Applies to |
|---|---|---|
| SYSTEM, administrators | Full control | this folder, subfolders and files |
| the group of the lab | Read & execute | this folder, subfolders and files |
| the group of the lab | Create folders / append data | **this folder only** |
| CREATOR OWNER | Modify | subfolders and files only |

- Switch off the inheritance from the folder above, and take away other entries that let the group write.
- For the share itself, *Change* is enough. Without *Full Control* there, nobody can change the rights of their own folder by mistake.

The same as commands, to be tried on an empty folder first. `LAB\microscopy` stands for the group. The numbers are SYSTEM, administrators and CREATOR OWNER in every language of Windows.

```
pushd D:\pyris-users
icacls . /inheritance:r
icacls . /grant "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F"
icacls . /grant "LAB\microscopy:(OI)(CI)RX" "LAB\microscopy:(AD)"
icacls . /grant "*S-1-3-0:(OI)(CI)(IO)M"
```

<details>
<summary>If the subfolders are to be made by you</summary>

Leave out *Create folders* and make a subfolder for each person, with Modify for their account on this folder, subfolders and files. Until it is there, a new user works on one computer only, and pyRIS says so. It tries again by itself.

</details>

<details>
<summary>If there are already files in the folder</summary>

They belong to whoever copied them, and then their user cannot write them. Give each subfolder to its person, and check that it inherits the entries above:

```
pushd D:\pyris-users
icacls Anna /setowner LAB\anna /T
icacls Anna /reset /T
```

</details>

<details>
<summary>On a Linux server or a NAS with its own user interface</summary>

The aim is the same: everybody may read, everybody may make a folder at the top, and only the owner writes in it. With plain Unix rights:

```
chgrp microscopy /srv/pyris-users
chmod 3775 /srv/pyris-users        # the group makes folders; only the owner renames or deletes them
```

New folders need the mode 755 and new files 644, in Samba `create mask = 0644` and `directory mask = 0755`. On a NAS with Windows rights (ACL), enter the table above.

</details>

## One account for each person, or one for the setup

The server knows only Windows accounts, not users of pyRIS.

| At the setup | What the server can do | What to use |
|---|---|---|
| each person signs in to Windows | each writes only in their own folder | the rights above |
| all use one account of the setup | it cannot tell the people apart | that account needs Modify in all folders of the users. Everybody can then change all profiles. Against mistakes the lab can switch on a [PIN](window.md#pin) |

If only some people have accounts of their own, give Modify in the folders of the others to the account of the setup.

## Several Windows accounts on one computer

Several accounts can each have a pyRIS of their own on the same computer.

- **Profiles** come from the common folder, so each sees all users.
- **Stack IDs** cannot be given out twice, also if two accounts ask at the same moment.
- **Only one pyRIS can use the devices.** If another account has the setup open, the start window names that account. If a recording goes on there after a crash, pyRIS says so and waits. This information is in `%ProgramData%\pyRIS`, where every account may write.
- **What belongs to the setup is not shared by itself.** Calibrations of galvos and optics, settings made without a user, answers of the first checks of a device and a setup made in the start window are in the folder of each pyRIS. After a calibration in one account, the others still have the old one.

  So one pyRIS for all accounts is the better choice: a folder such as `D:\pyRIS` in which all of them may write (Modify), and a shortcut to it for each account.
- **Laser power** (two-photon): with a pyRIS for each account, enter the same folder for the measurements in `power_meter: {folder: D:\laser_power}` of the [private settings](setups-and-devices.md#private-settings). Otherwise each account knows only its own measurements.

## Check it

1. Enter the folder as `user_folder` in `lab.yaml` of your [private settings](setups-and-devices.md#private-settings).
2. Sign in as one person, start pyRIS and make a user. The start window has to say *Profiles are the same as on the NAS*.
3. Sign in as another person and choose the first user. pyRIS has to say that this Windows account may only read the folder.
4. Look at the server: each user has a folder, and its owner is the right account.

| What pyRIS says | What to do |
|---|---|
| *Only on this computer: … The file server does not let this Windows account write there* | the subfolder is missing and cannot be made, or belongs to somebody else: check its owner and the entry CREATOR OWNER |
| *This Windows account may only read the folder of …* for your own user | the folder belongs to another account: give it to yours |
| *NAS not reached* | the address, the network, or the right to read. pyRIS tries again every 30 s |
