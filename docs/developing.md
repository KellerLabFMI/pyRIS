# For developers

How to add a device, a setup or a stimulation module, and what has to stay true.

| Section | |
|---|---|
| [Start](#start) | run the program and its tests |
| [How the program is built](#how-the-program-is-built) | the folders |
| [Rules that may not break](#rules-that-may-not-break) | |
| [A new device](#a-new-device) | driver, file, checks |
| [Details, limits and needs](#details-and-limits-of-a-device) | what the user sees when choosing it |
| [A setup written by hand](#a-setup-written-by-hand) | |
| [Pictures in these pages](#pictures-in-these-pages) | |

Design decisions and their reasons are in the [specification](specification.md). How we work together on GitHub is in [`CLAUDE.md`](../CLAUDE.md); it holds for people and for AI agents.

## Start

```
uv sync --extra behaviour-camera --extra vr-screen --extra find-cells-spines
uv run pyris --rig rig2-wf-1c --simulate
uv run pytest tests/test_extras.py     # the tests of what you change
uv run pytest                         # all of them: long
```

Everything has a simulated version, so you need no hardware.

## How the program is built

```mermaid
flowchart TB
    G[<b>gui/</b><br/>shows, and sends commands]
    E[<b>engine/</b><br/>recording, files, timing. No Qt]
    D[<b>drivers/</b><br/>one file per kind of hardware]
    Y[<b>devices/*.yaml</b><br/>one device: its settings and limits]
    R[<b>rigs/*/rig.yaml</b><br/>one setup: which devices, how wired]
    G --> E --> D
    Y --> E
    R --> E
```

| Where | What it says | Example |
|---|---|---|
| `rig.yaml` of the setup, in `rigs/<setup>/` or `keller-lab-setups/rigs/<setup>/` | which kinds of devices the setup has, how they are wired, start values | LED 470 is on port0/line2 |
| `devices/<device>.yaml` | one device: its driver, how to recognise it, the settings that belong to it | pco.edge 4.2: 2048 x 2048, 9.76 µs per line |
| `src/pyris/drivers/<kind>/` | how to talk to a kind of hardware, one file each | `pco.py`, `photometrics.py`, `ni.py`, `obis.py` |
| `src/pyris/rigs.py` | which engine and window a kind of setup uses | widefield, two-photon, fiber, miniscope |

Settings, profiles, session and calibrations that are made on a setup are kept in its folder and not in git. The filters of the *Optics* page are in `optics.yaml` of the setup. That file is made at the first change and can be committed.

## Rules that may not break

- **Raw data and control signals come first.** Nothing may hold, slow down or end a running recording: not the display, analysis, compression or a full file server.
- **The board is the only clock.** No trigger, light or stimulus is timed by the computer.
- **Raw data are never changed.**
- **No fallback to a simulated device** when a real one is missing.
- **Nothing is guessed** about hardware or wiring. What is not known goes into the `TODO.md` of the setup.
- **Nothing private** in this repository: no names of computers or users, no folders. They belong into [lab-config](lab-config.md).

The complete list is in [`CLAUDE.md`](../CLAUDE.md). Tests check many of these rules.

## A new device

**The maker is known to pyRIS already?** Copy a file in `devices/` and change it. That is all.

**It is only a line,** such as an LED, or a sensor on an analog input? Write a file in `devices/` with `kind: led` or `kind: signal` and an `entry`. A setup gets this entry in the list of its `rig.yaml`.

**A new maker needs a driver:**

1. **Driver.** One file in `src/pyris/drivers/<kind>/`, with a class that has its own `driver` name and the methods of its kind: see `engine/camera.py`, `engine/board.py`, `engine/laser.py`.
2. **Wiring.** List in `wiring` what only the person at the setup can know: lines, ports, serial numbers (`Wire` in `engine/device.py`). A line that nobody has entered is an empty text, and the driver must not use it.
3. **Device.** Its file in `devices/`, with [details and limits](#details-and-limits-of-a-device). `what` says in one sentence what it is for.
4. **Package,** if it needs one: an extra of its own in `pyproject.toml`, named `<kind>-<maker or model>`, with the kind as its folder in `drivers/`, such as `camera-pco`. Never widen the extra of another maker. Add it to the tables in the [README](../README.md) and under [Installing](installing.md#what-each-device-needs).
5. **Checks** for its first use, in `src/pyris/drivers/checks.yaml`: under `drivers`, which program of the maker it needs and what is special about it. A new kind of device gets a few general checks until it has its own. Whatever moves, lights or drives something needs `before`, `risk` and, where a large value does damage, `most`.
6. **Simulated version,** in step with the real one.

Leave out `tried: true`. It says that pyRIS has been used with a real one: see [Untested devices](devices.md#untested-devices).

A two-photon scanner says in its file which mirrors it has (`scan.mirrors`), and the digitizer has to fit it: see [Scan mirrors](scanning.md).

## Details and limits of a device

Who puts a setup together sees them in the lists and with *Details*. They stand in the file of the device:

```yaml
details:
  Connection: "USB 3"
limits:
  - "It has no trigger input: it runs at its own rate."
source: https://...
```

- `details`: name and value, from the maker's data sheet. What `settings` say already (pixels, shutter, wavelength, highest power) is shown by itself.
- `limits`: whole sentences on what the device cannot do, and what pyRIS cannot do with it. The most important first, because three are shown below the choice.
- `source`: the data sheet. What is not known is left out.
- What has to be known before the device is plugged in is the `note` of its driver.

A device needs at least one detail or limit (`tests/test_device_details.py`).

### What a device needs from the others

It is shown when the device is chosen, and nothing is refused because of it. A new device brings its needs with it:

| For | Where |
|---|---|
| all devices of a kind | `OF_KIND` in `drivers/needs.py`. A new kind needs an entry, also if it is empty |
| a driver | `needs` of its class, a tuple of `Need` (`engine/device.py`): the words, a function that says whether it is met, the kind of device that would bring it, and for a harmless setting a `fix`, which a button enters. Leave out the `fix` where a wrong value can do damage |
| one model | `needs` in its file in `devices/`, see below |
| an NI board | its values in `drivers/ni_models.py`: what each model has, and what each task needs |

```yaml
needs:
  - words: "A scanner with two galvos."
    kind: scanner
    any: [ni_galvos]  # devices or drivers; one of them is enough
```

<details>
<summary>What is compared today</summary>

| Device | Needs |
|---|---|
| Two galvos | a value for each pixel at all outputs, and a sample for each pixel and detector |
| MEMS mirror | 256 pixels in a line, at the rate of the inputs, for all detectors |
| Resonant scanner | a value for each line; for light of the opto laser between the lines, clocked lines and two counters |
| Pockels cell or AOM of an uncaging laser | a value for each line, or for each pixel with two galvos, beside the galvos that aim it |
| Opto laser | its shortest pulse fits between two lines |
| Pockels cell for the imaging power | an output that the mirrors do not use. It is set by software, so any rate will do |
| Photon timing unit | a resonant scanner, detectors and a pulsed laser. Its pulse rate needs no check: pyRIS sets the divider |
| Patch clamp, recorded signals | the chosen rate for all signals at once |
| Lights in turn, sound, stimulation | the rate at which they are played |
| Rotary encoder | a counter that can read its two signals |

After *Look on this computer*, the page *Lines and ports* does the same with the NI boards that this computer has. A model that is not in the list is asked for its values. What it does not tell is never a reason to call it unfit.

</details>

## A setup written by hand

Most setups are made in the [start window](new-setup.md). By hand:

1. Make a folder in `rigs/` with `rig.yaml` and `TODO.md`. Those in `keller-lab-setups/rigs/` are examples.
2. Leave `ready: false` until the wiring was checked at the setup. pyRIS then uses simulated devices only.

**Several setups on one computer,** as in `keller-lab-setups/rigs/rig1-wf-1c-4x`: a folder for each inside that of the setup (`A/rig.yaml` and so on), which says only what is different, such as the serial number of the camera, the board and the save folder. See [Several setups in one window](widefield.md#several-setups-in-one-window).

*Change setup* works only for setups that were made in the window, because pyRIS writes their `rig.yaml` anew and comments are lost.

## A new stimulation module

See the module list and the example under [Stimulation](stimulation.md#adding-a-module).

## Pictures in these pages

`uv run python tools/screenshots.py` takes them from the program with simulated devices. After a visible change, take them again and commit those that a page in `docs/` shows. Check that no name of a person or computer can be read in them.
