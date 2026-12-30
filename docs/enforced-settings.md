# Settings that nobody can change

A value in [lab-config](lab-config.md) is normally a start value: a user can enter another one on the page *Settings*, and their profile keeps it. What you write under `enforce` is **locked for everybody**. It comes before Settings, profiles and the last session.

This is optional. pyRIS enforces nothing by itself.

**On this page:** [Lock a setting](#lock-a-setting) · [What to enforce](#what-to-enforce) · [The first stack ID](#the-first-stack-id) · [Take it out again](#take-it-out-again) · [Details](#details)

## Lock a setting

1. Open the file of lab-config that fits:

   | Where `enforce` stands | For what it counts |
   |---|---|
   | `pyris/rigs/lab.yaml` | all setups that have the setting |
   | `pyris/rigs/<setup>/rig.yaml` | this setup. It comes before `lab.yaml` |
   | the same file, in a section below `parts:` | this program or unit |

2. Write the setting as in the `rig.yaml` of the setup:

   ```yaml
   enforce:
     laser: {max_power_mw: 50}
     storage: {limit_file: true, max_file_min: 5}
     leds: {0: {current_percent: 60}}     # the first LED
   ```

   Cameras, LEDs and detectors have numbers, beginning with 0. Any other list is entered as a whole.

3. Start pyRIS again and look at the start window. It names every entry that locks nothing, for example because of a typing error.

In the window the input is then locked and says why.

> **Limits are different.** A limit (power, gain, voltage, travel of the stage, switching of the LEDs) is not locked: a user, a setup or a device can be stricter, but never less strict.

## What to enforce

Ask of each setting: could a wrong value damage something, or mix up data?

**Yes, as a limit**

| What | How |
|---|---|
| Laser power at the sample | `power: {max_power_mw: 75}`, `laser: {max_power_mw: 50}` |
| Gain of the detectors | `detector: {max_percent: 90}` |
| LEDs | `led_limits: {max_rate_hz: 1000, min_on_us: 100}` |
| Mirrors and piezo | `galvo: {limit_v: 5, max_step_v: 10}`, `piezo: {limit_v: [0, 10]}` |
| Travel of the stage | `stage: {axes: {z_fine: {min: -500, max: 500}}}`, for each setup in its own file |

**Yes, as a fixed value**

| What | How | |
|---|---|---|
| First stack ID | `stack_id_first: 500000` | in `lab.yaml`, before the first recording, see [below](#the-first-stack-id) |
| Save folder | `save_folder: 'D:/RawData'` | if one computer saves elsewhere, in the file of its setup |
| Wiring and devices | `board: {laser_line: port0/line3}`, `hardware: {board: ni-pcie-6363}` | once a setup has passed its checklist |

**Without `enforce`**, because pyRIS locks them as soon as lab-config has them

| What | Advice |
|---|---|
| Folder of the stack IDs, folder of the mice, `file_prefix` | enter them |
| Folder of the backup (`storage_path`), backup only by Calliopy (`enforce_calliopy`) | enter them, if the lab has them |
| [Formats of the recordings](files.md#formats) (`formats`) | enter them, because the analysis reads these files |

**Leave open**

- Calibrations, such as µm per volt and the power curve: they are measured again.
- Exposure, frame rate, regions, z series, stimulation, theme, contrast and the order of the pages are the choice of the user. They cannot be enforced, and the start window says so.

## The first stack ID

An empty folder of stack IDs starts at 350000. With `stack_id_first` your lab starts elsewhere.

- Enter it in `lab.yaml`, not for one setup, because all setups share the folder.
- If another program of the lab counts too, choose a number that it will not reach.
- A number is never given twice, whatever is entered: pyRIS goes on after the highest number in the folder, and a higher first number makes it jump there.
- Simulated devices go on with their test numbers from 1.

## Take it out again

Delete the entry. It counts from the next start of pyRIS on. Profiles do not keep an enforced value, so users have their own choice back.

Whoever can write in lab-config can also take an entry out. To leave that to admins, have lab-config [signed](signed-lab-config.md).

## Details

- **An enforced `save_folder`** holds for every camera and every kind of recording. Folders of their own are switched off.
- **What a file in `devices/` says about its device**, such as the pixels of a camera, comes before `enforce`, except for limits.
- **A value that cannot be used**, such as a word where a number belongs, stops the setup from opening, and pyRIS names the file. So a limit is never missing unnoticed.
- **Another way to change a locked setting**, such as the page *Channels*, is refused with the name of the setting.
