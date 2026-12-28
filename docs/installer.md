# Installing with the installer

The installer brings pyRIS with its own Python and all packages: no uv, no git, no command line. It is made for Windows 10 and 11 and Windows Server 2016 or
newer, 64 bit. It runs as fast as a pyRIS that was [installed with uv](setups-and-devices.md#installing-and-starting); only its first start takes some seconds longer.

1. Install the drivers of your devices: the last column of [this table](setups-and-devices.md#installing-and-starting). The installer brings no drivers.
2. Download `pyRIS-<version>-setup.exe` from the [releases](https://github.com/KellerLabFMI/pyRIS/releases).
3. Open it. [Windows warns](#windows-warns); see below.
4. Choose for whom it is, and the folder. `C:\pyRIS` is a good place: everybody who works at the setup must be able to write there, so do not take `Program Files`.
5. Tick the [packages of makers](#packages-of-makers) that your devices need.
6. Start pyRIS from the Start menu.

## Windows warns

The installer has no digital signature yet. So Windows does not know who made it, and warns:

| What you see | What to do |
|---|---|
| Edge or Chrome: the file "isn't commonly downloaded" or was blocked | in the list of downloads: the three dots or the arrow beside the file, **Keep**, and if it asks again **Keep anyway** |
| a blue window, **Windows protected your PC**, with only the button *Don't run* | click **More info**. It says *Unknown publisher*. Then **Run anyway** |
| *Do you want to allow this app from an unknown publisher to make changes to your device?* | comes only if you install for all users. **Yes** |
| *Smart App Control blocked an app* (some computers with Windows 11), or your IT department blocks it | it cannot be allowed for one program. [Install pyRIS with uv](setups-and-devices.md#installing-and-starting), or ask your IT department |

Do this only with a file from the releases of `KellerLabFMI/pyRIS`. To be sure that it is the right one, compare its checksum with the one that stands in the
release. In PowerShell:

```
Get-FileHash .\pyRIS-0.1.0-setup.exe
```

## Packages of makers

Some packages contain libraries of the makers that may not be handed on together with pyRIS, or whose source code is not published. The installer downloads them from PyPI, where the makers publish
them, and checks that they are the files that this pyRIS was made with.

| Tick | For |
|---|---|
| Cameras of pco | pco.edge, pco.panda |
| GenICam cameras | cameras of Basler, FLIR and Allied Vision, for imaging and as behaviour camera |
| XDAQ of KonteX | electrodes and Neuropixels 2.0 at an XDAQ |
| EEG amplifiers for people | OpenBCI, g.tec, Muse and others, through BrainFlow |
| Micromanipulators of Sensapex | uMp-3, uMp-4 |
| Spike2 files of CED | opening `.smrx` files in the Data viewer |

Everything else that `uv sync --extra ...` names on other pages is in the installer already.

**Later:** start the installer again and tick what is missing.

**Without a network:** the message names the address of each file. Download it on another computer, put it into the folder `packages` of pyRIS, and start the
installer again.

## Updating

Close pyRIS and open the new installer. It does not start while pyRIS runs or still finishes a recording, and it never closes pyRIS.

- Users, profiles, your own setups, logs and recordings stay.
- A settings file of a setup or a device that came with pyRIS and that **you changed** stays as you made it. The installer lists these files. The new version of each
  is in the folder `shipped`, to compare.

## Removing

Windows Settings, Apps, pyRIS, Uninstall. Users, settings, setups, logs and whatever was recorded in the folder of pyRIS stay there. Delete the folder by hand if
you do not need them.

## If something does not work

- `pyris-console.exe` in the folder of pyRIS is the same program with a command line. `pyris-console --check` loads every part and says what is missing,
  `pyris-console --version` says which version it is.
- What pyRIS did is in the folder `logs`.

## Licences

pyRIS is free software (GPL-3.0). The folder `licences` of an installed pyRIS has the licence of each package that came with it, and `SOURCES.md` there says where the
source code is. If a package with another licence is added, no installer is made until a person has looked at it (`packaging/prepare.py`).

## Making the installer

On GitHub: *Actions*, *Installer*, *Run workflow*, with the version. It takes the packages of `uv.lock`, packs them with PyInstaller, makes the installer with
Inno Setup, and tries it on a computer without pyRIS: installing, loading every part, the safeguard after a crash, a setup with simulated devices, updating and
removing. It publishes nothing. A person takes the file from the run and puts it, with its checksum, into a release. The files are in `packaging/`.
