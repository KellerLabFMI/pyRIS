# Auxiliary recorder

Records all signals that belong to an experiment but are not images: running, visual flow, perturbations, licks, copies of lights. It starts by itself whenever the imaging starts.

![Auxiliary recorder](screenshots/auxrec_record.png)

> Not run with a real board yet. Try it: `uv run pyris --rig rig4-2p-aux --simulate`

It is a page of its own on the computer that has its board: beside the imaging, or on [another computer](several-computers.md).

## How it records

It is always a **Listener**. It reads its inputs all the time and waits.

```mermaid
sequenceDiagram
    participant M as Main (imaging)
    participant A as Auxiliary recorder
    A->>A: Listen: reads all inputs
    M->>A: start signal goes high
    A->>A: saves, from 1 s before
    M->>A: start signal goes low
    A->>A: ends 1 s after, writes the file
```

1. Press *Listen*, if it does not listen already.
2. Start the recording on the Main. There is nothing to press here.

- ***Before the signal*, *After the signal*:** the seconds that are saved around the recording, up to 60.
- **Each file of a long recording** gets its own auxiliary file. Nothing is missing between them.
- **Stack ID** is that of the Main. If there is no new number, the recording is kept as `aux_<date>_<time>`, with a message that stays until you acknowledge it.
- **Files:** `S1-T<stack ID>.lvd` with all samples and `.ach` with the settings, in the format of the LabVIEW program AuxRec.
- **If the window crashes,** a recording goes on until the start signal ends, and its files are completed. The `.ach` says what happened. Stimulation, training and behaviour events end with the window. This does not hold for a LabJack or a Measurement Computing board that also drives the valves. [More](troubleshooting.md#a-recording-goes-on)

## Choose the channels

On the page [**Channels**](channels.md), tab *Inputs*, one row for each input. Rest the mouse on a cell and click its pencil to type. Press *Apply*: it counts at once, without a restart.

| Column | |
|---|---|
| **Input** | an input of the board, such as `ai3`. One that the board does not have is refused |
| **Name** | one of the known signals, which also fills in values and description, or a new name |
| **Values** | limits and steps of the signal, for example `[0 5]` or `[-10:0.1:10]` |
| ***Show*** | drawn on the Record page. Can be changed during a recording |
| ***Save*** | in the files. Ticking it also ticks *Show*, which you can take off again. A channel that is shown but not saved says so above its trace |

The recorder reads the inputs of one board, which is chosen in *Settings, Board*. The **trigger channel** is always saved and keeps its name (`shutter`), because analysis programs look for it.

**Is the cable right?** *Test inputs* shows what each input reads now, its lowest and highest value in the last 2 s, and one signal. Knock on the ball, or cover the sensor, and see which channel moves. Valves and lines for stimulation have [their tests](channels.md#outputs-that-can-do-damage) on the tab *Outputs*.

## Sampling rate

In *Settings, Board*. The highest rate that your board can give stands above the field. Most boards read their inputs one after the other, so **all channels in the table share it**, also those that are neither shown nor saved.

<details>
<summary>High rates</summary>

- Above 10,000 Hz for each channel a tip works out what that means for your board: the time between two inputs, crosstalk, and the size of the file.
- Above 2,000 Hz the page draws the lowest and the highest value of each millisecond. The file has every sample.
- A rate or a channel that is too much for the board is refused, and everything stays as it was.

</details>

## What else runs here

The computer of the auxiliary recorder often does more than record:

| Page | |
|---|---|
| [Stimulation](stimulation.md) | pulses for ECT, TMS, opto and so on, started by the start signal |
| [Sensory stimuli](sensory-stimuli.md) | sound, air puff, virtual reality |
| [Training](training.md) | water and air puffs for licks |
| [Triggers](triggers.md) | any trace starts a stimulation, water, or an event of your own |
| [Bonsai](bonsai.md), [Harp](harp.md), [microcontrollers](microcontrollers.md), [other boards](other-boards.md) | more hardware |

<details>
<summary>Where settings are kept, what the .ach file adds</summary>

- The table, the trigger and your own names are in the open user profile, or in `settings.yaml` of the setup if there is none.
- The `.ach` file names the channels that were left out (`pyris.channels_not_saved`).
- Outputs are not switched on the page Channels here. Valves have their test on the Training page.
- The known signals are files in `keller-lab-setups/devices/signal-*.yaml`.

</details>
