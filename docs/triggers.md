# Triggers and behaviour events

Let something that happens in the experiment start something else: light when the mouse begins to run, water when a neuron fires, a puff at a lick. No programming is needed, but a [script of your own](#your-own-trigger) is possible too.

> **Tried with simulated devices only.** Look at each trigger with an oscilloscope before an animal is connected.

| What it starts | Where you choose the trigger |
|---|---|
| a [stimulation](stimulation.md) or a [sound](sensory-stimuli.md) | page *Stimulation* or *Sensory stimuli*, panel *Starts with* |
| [water, an air puff, or an event of your own](#behaviour-events) | page *Training*, view *Behaviour events*, panel *Given when* |

The program of the [auxiliary recorder](auxiliary-recorder.md) finds the triggers, so the line that it switches has to be on that computer.

## Choose a trigger

![A module that waits for a lick](screenshots/stim_trigger.png)

| What starts it | The trigger comes when |
|---|---|
| **The recording** | the start signal rises. The board starts itself, so this is exact |
| **At fixed times** (behaviour events) | a time after the start is reached, then at equal intervals |
| **A trace** | any trace goes above or below a level, or comes between two, and stays there for some ms |
| **Running onset, visual onset, mismatch** | as for [Photoconversion](stimulation.md#photoconversion). The setup names their inputs |
| **Make my own** | [your script](#your-own-trigger) says so |

- ***Not before*, *At least between two*, *Highest number*** count for each recording. A trigger that comes too soon, or while the last pulses still run, is left out and counted.
- **Only in a recording.** What is there already at its start gives no trigger; the trace has to change.
- **Several modules** can wait at once, each for its own trigger.

<details>
<summary>What does not go together</summary>

Digital lines and analog outputs of a board have one clock each. On one of them, all modules either start with the recording or wait for triggers, and only one plays at a time. If they do not fit, pyRIS says it when you arm. ECT and tDCS are armed for one recording and come once in it, also with a trigger.

</details>

## What can be used

Every trace of the auxiliary recorder, and the newest values of everything else that is recorded:

| Source | Values | How often |
|---|---|---|
| Widefield | mean of the image of each channel | up to 30 per second: the images on the screen |
| Two-photon | mean of each ROI, for each channel; without ROIs that of the whole image | every frame |
| Fibers | mean of each fiber | every frame |
| [Ephys](ephys.md) | every channel as the mean of 1 ms; how often each detector has found something | 1000 per second |
| [Behaviour camera](behaviour-camera.md) | x, y and likelihood of each body part, and what follows from them, such as the pupil | every image that is tracked |
| [VR controller](vr-controller.md) | running, visual flow, rotation, perturbation, in volts | about 80 per second |
| Virtual reality | stimulus on, condition, position, and so on | every picture |
| Photometry | the detector for each light | every pulse of a light |
| [Bonsai](bonsai.md) | values and events that a workflow sends | whenever one comes |
| [Harp board](harp.md), [microcontroller](microcontrollers.md) | digital and analog inputs, encoder, camera triggers | every change; analog values up to 1000 per second |

The program that records it must be open: as a page in the same window, or on [another computer](#data-of-other-computers). Its values are then in the list *Trace*.

<details>
<summary>What to know about these values</summary>

- A value stays until the next one comes. A level is found when the first value beyond it arrives.
- *nan* means that there is no value yet, or that the camera found nothing. A level never counts then.
- Images give no values while the display pauses for the recording.
- **Behaviour camera:** a network that is slower than the camera gives them 3 s late, unless [all images](behaviour-camera.md#which-images-are-saved) are saved or its *Highest rate* is low enough.
- Only the newest values come this way. The files are written as always, and nothing here can slow them down.

</details>

## Behaviour events

Water, a puff or anything else on a line, whenever its trigger comes. For rewards that depend on trials, see [Training with licks](training.md).

![Behaviour events](screenshots/behaviour_events.png)

1. *Add event*: air puff, water A, water B, or *Make my own…* for another line.
2. Enter its line and how long it is open.
3. Choose the trigger in *Given when*.
4. *Give once* tries it. *Arm* gives it in the next recordings, until you press *Disarm*.

*Stop all events* closes all of them; the recording goes on. The board times how long a line is open. While events are armed, the training cannot use the same line, and the other way round.

## Your own trigger

Choose *Make my own…* and write a short Python script, or drop a `.py` file.

![The window for a script](screenshots/trigger_script.png)

```python
SECONDS = 1.0  # so much of each trace


def trigger(Lick, Running, new):
    licks = Lick[-new:].max() > 2.0
    rests = abs(Running[-1] - Running[0]) < 0.05
    return licks and rests
```

- **Names:** the table at the right has everything that is recorded, with its name for the script, unit, and value now. Write what you need into the brackets of `trigger(...)`.
- **Each trace** is a numpy array with the last second (or `SECONDS`). The newest sample is the last one. All are equally long.
- **The trigger comes when the answer changes from `False` to `True`.** pyRIS calls the function about every 5 ms.
- **`Lick[-new:]`, not `Lick[-1]`:** a short pulse can lie between two calls. `new` says how many samples were not there at the last call.
- **`memory`** is a dict for what you want to keep from call to call. It is empty again with each recording.
- ***Try it*** runs the script on what was just recorded, and marks where the trigger would have come. Nothing is given.

The script runs in a process of its own. An error, or an answer that takes more than 5 s, ends the script with a message, never the recording.

> **A script is a program,** and pyRIS does not check what it does. Use only scripts that you have read.

## Data of other computers

What is recorded on the Main or on another Aux computer can start something here. Both need a network cable to the same network.

1. **There,** in each program that has the data: *Settings, Triggers*, *Give the data of this program to other computers*.
2. **Here:** enter their names in *Computers whose data can start something here*, with `;` between them. `localhost` stands for other pyRIS programs on this computer.
3. Restart the programs. The line below says whether each computer answers, and how long the network takes. The firewalls have to let the port through, and the next two.

- **It only reads.** Nothing can be changed through it. But any computer of the network that asks gets the data, so this is off until you switch it on.
- **No recording waits for the network.** If the connection is lost, no trigger comes from there, and an error says so.

<details>
<summary>All traces of an auxiliary recorder on another computer</summary>

Choose *Traces of: Another computer* in *Starts with*. Its samples are then looked through in place of those of the recorder here, so both need the start signal. Time 0 is the start signal at both. Their clocks can differ by about 0.1 s after an hour, which matters for *Not before* and for times in the files, not for how late a trigger is.

</details>

## How late

Usually 3 to 7 ms from the sample to the order to the board. pyRIS measures it for each trigger and shows it on the page. If that is too late, use the [closed loop](ephys-signals.md#closed-loop) of the ephys, about 0.5 ms.

| Part | Time |
|---|---|
| Waiting for the next samples | up to 5 ms |
| Your own script | about 0.2 ms, if it only looks at a few traces |
| Another computer | about 0.3 ms, if the network is free |
| A value of another source | how old it is when it comes, see below |
| The board starts | not measured yet |

<details>
<summary>All measurements (simulated boards on Linux)</summary>

600 licks for each case, from the lick in the trace to the order to the board. "Another program" means two programs that talk over the network inside one computer, so a cable and a switch come on top.

| Trigger | Median | 95 % within | Slowest |
|---|---|---|---|
| Level, own recorder | 3.4 ms | 5.5 ms | 7.0 ms |
| Level, recorder of another program | 3.7 ms | 5.9 ms | 6.3 ms |
| Script, own recorder | 3.7 ms | 5.8 ms | 7.2 ms |
| Script, recorder of another program | 4.0 ms | 6.2 ms | 6.9 ms |

How old the values of other sources are when they can be used. The wait for the next samples of the recorder comes on top.

| Source | Median | 95 % within | Slowest | Median, from another program |
|---|---|---|---|---|
| VR controller | 2.7 ms | 5.0 ms | 7.0 ms | 3.0 ms |
| Two-photon ROIs | 2.9 ms | 5.3 ms | 6.0 ms | 3.0 ms |
| Widefield | 3.0 ms | 5.3 ms | 6.6 ms | 3.2 ms |
| Fibers | 3.1 ms | 5.4 ms | 6.5 ms | 3.3 ms |
| Ephys | 5.1 ms | 8.7 ms | 12.0 ms | 5.3 ms |
| Behaviour camera | 6.4 ms | 9.4 ms | 25.2 ms | 6.7 ms |
| Photometry | 6.9 ms | 14.1 ms | 15.7 ms | 7.2 ms |

- For images it counts from when pyRIS gets them. Exposure and transfer come on top.
- Ephys and photometry only have the count of their samples: the quickest one of the last 10 s counts as not late.
- The simulated tracking of the behaviour camera takes hardly any time. A real network takes longer.
- With a script the page counts from the newest sample that the script had. The event itself can be up to 5 ms older.
- While something waits for a trigger, the inputs are read every 5 ms (`analog_in.trigger_block_ms`), otherwise every 50 ms.
- Real boards, two computers and the virtual reality have not been measured.

</details>

## Files

| File | Content |
|---|---|
| `<recording>_estim.csv` | the pulses of the modules. `event_s` is the time of the trigger, `on_s` the time at which the board was told to play |
| `<recording>_events.csv` | the behaviour events: time, event, line, how long it was open, time of its trigger, and what started it |
| `<recording>_trigger_<module>.py` | your script, as it was used |

The rule is also in the `.ach` file. **To know when something really came,** record a copy of its line on an input.
