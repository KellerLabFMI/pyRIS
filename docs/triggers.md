# Triggers and behaviour events

A stimulation module, an air puff, water or an event of your own can wait for a **trigger**: something that happens in what is recorded.

- **Stimulation:** choose it on the page [Stimulation](stimulation.md), panel *Starts with*.
- **Behaviour events:** choose it on the page *Training*, view [Behaviour events](#behaviour-events), panel *Given when*. The air puff is also on the page [*Sensory stimuli*](stimulation.md#air-puff).

Triggers are found by the program with the [auxiliary recorder](auxiliary-and-vr.md#auxiliary-recorder), so the line has to be on that computer, usually the Aux computer. In the other programs
everything starts with the recording. What they record can be used all the same, see [What can be used](#what-can-be-used).

> **Tried with simulated devices only.** Look at each trigger with an oscilloscope before an animal is connected. What to check is in the `TODO.md` of each setup.

## What can be a trigger

![A module that waits for a lick](screenshots/stim_trigger.png)

| What starts it | The trigger comes when |
|---|---|
| The recording | the start trigger rises. The board starts itself, so this is exact |
| At fixed times (behaviour events) | a time after the start is reached, then at equal intervals |
| A trace | any trace of the auxiliary recorder, or a value of another [source](#what-can-be-used), goes above or below a level, or comes between two, and stays there for some ms |
| Running onset, visual onset, mismatch | as for [Photoconversion](stimulation.md#photoconversion). The setup names their inputs |
| Make my own | [your script](#your-own-trigger) says so |

- **Not before, At least between two, Highest number** count for each recording. A trigger that comes too soon, or while the pulses of the last one still run, is left out and counted.
- **Only in a recording.** What is there already at its start gives no trigger; the trace has to change.
- **Several modules** can wait at once, each for its own trigger. If two use the same part of a board (its digital lines, or its analog outputs), only one plays at a time.
- **Digital lines and analog outputs have one clock each.** So on one part of a board all modules either start with the recording or wait for triggers. If they do not fit, pyRIS says it when you arm.
- **ECT and tDCS** are armed for one recording and come once in it, also with a trigger.

## What can be used

Beside the traces of the auxiliary recorder, each program gives its newest values:

| Source | Values | How often |
|---|---|---|
| Imaging, widefield | mean of the image of each channel | up to 30 per second: the images on the screen. None while the display pauses for the recording |
| Imaging, two-photon | mean of each ROI, for each channel; without ROIs that of the whole image | every frame, also while only the traces pause. None while the images pause for the recording |
| Imaging, fibers | mean of each fiber | every frame |
| [Electrophysiology](ephys.md) and patch clamp | every channel as the mean of 1 ms; how often each detector has found something | 1000 per second |
| [Behaviour camera](behaviour-camera.md) | x, y and how sure the tracking is, for each body part, and what follows from them, such as the pupil | every image that is tracked. A network that is slower than the camera gives them 3 s late, unless [all images](behaviour-camera.md#which-images-are-saved) are saved or its *Highest rate* is low enough |
| [VR controller](auxiliary-and-vr.md) | running, visual flow, rotation, perturbation, in volts | about 80 per second |
| Virtual reality | stimulus on, condition, position, and so on | every picture |
| Photometry | the detector for each light | every pulse of a light |
| [Bonsai](bonsai.md), if the setup has it | values and events that a workflow sends | whenever one comes |
| [Harp Behavior board](harp.md), if the setup has one | nose ports, digital and analog inputs, encoder, camera triggers | every change; analog values up to 1000 per second |
| [Microcontroller](microcontrollers.md), if the setup has one | digital and analog inputs, encoder, camera triggers | every change; analog values up to 1000 per second |

- **The program must be open:** a page in the same window, or a program on [another computer](#data-of-other-computers). Its values are then in the list *Trace*, and in the table of the script.
- **The table has all sources,** or only the one that you choose above it. How late each one is stands in its line, measured while you look, see [How late](#how-late).
- **A value stays until the next one comes.** So a level is found when the first value beyond it arrives.
- **Not a number (nan)** means that there is no value yet, or that the camera found nothing. A level never counts then.
- **Only the newest values** come this way, for triggers. The files are written as always, and nothing here can slow them down. Nothing is read unless a trigger, or a window that shows them, needs it.

## Your own trigger

Choose *Make my own…*. A window opens for a short Python script. Type it, or drop a `.py` file.

![The window for a script](screenshots/trigger_script.png)

```python
SECONDS = 1.0  # so much of each trace


def trigger(Lick, Running, new):
    licks = Lick[-new:].max() > 2.0
    rests = abs(Running[-1] - Running[0]) < 0.05
    return licks and rests
```

- **Names:** the table at the right has everything that is recorded, one source after the other, with the name for the script, what it is, its unit, and its value now. The traces have the names of your
  *Channels* page. Write what you need into the brackets of `trigger(...)`.
- **Sources that are missing** are listed below, with the reason: a page that is not open, or a computer that is not connected.
- **Each trace** is a numpy array with the last second (or `SECONDS`). The newest sample is the last one. All of them have the samples of the auxiliary recorder, so they are equally long: a value of
  another source is repeated until the next one is there.
- **The trigger comes when the answer changes from `False` to `True`.** pyRIS calls the function whenever new samples were read, about every 5 ms.
- **`Lick[-new:]`, not `Lick[-1]`:** a short pulse can lie between two calls. `new` says how many samples were not there at the last call.
- **`memory`** is a dict for what you want to keep from call to call. It is empty again with each recording.
- **Try it** runs the script on what was just recorded, and marks where the trigger would have come. Nothing is given.

The script runs in a process of its own. An error, or an answer that takes more than 5 s, ends the script with a message, never the recording. It is saved beside the recording as
`_trigger_<module>.py`.

**A script is a program,** and pyRIS does not check what it does. Use only scripts that you have read.

## Behaviour events

![Behaviour events](screenshots/behaviour_events.png)

1. *Add event*: air puff, water A, water B, or *Make my own…* for another line (a name, how long it may be open at most).
2. Enter its line and how long it is open. The lines of air puff and water are those of the [training](training.md).
3. Choose the trigger in *Given when*.
4. *Give once* tries it. *Arm* gives it in the next recordings, whenever its trigger comes, until you press *Disarm*.

- The board times how long the line is open. *Stop all events* closes all of them; the recording goes on.
- A line belongs to one part of the program. While events are armed, the training cannot use the same line, and the other way round.
- The air puff is also on the page *Sensory stimuli*, [*Air puff*](stimulation.md#air-puff): the same one, with the same settings. On the auxiliary computer the rewards are there too.
- Rewards that depend on trials and on what the mouse does are in the view *Training with licks*.

## How late

A trigger is found by the program, not by the board. pyRIS measures the delay from the sample with the trigger to the order to the board, for each trigger, and shows it on the page. The
times of both are in the file.

| Part | Time |
|---|---|
| Waiting for the next samples | up to 5 ms: while something waits for a trigger, the inputs are read every 5 ms (`analog_in.trigger_block_ms`), otherwise every 50 ms |
| Your own script | about 0.2 ms, if it only looks at a few traces |
| Another computer | about 0.3 ms, if the network is free |
| A value of another source | how old it is when it comes, see below |
| The board starts | not measured yet |

Measured with 600 licks for each case, from the lick in the trace to the order to the board. Simulated boards on Linux; for "another computer" two programs that talk over the network inside one
computer, so a cable and a switch come on top. Two computers and real boards have not been measured.

| Trigger | Median | 95 % within | Slowest |
|---|---|---|---|
| Level, own recorder | 3.4 ms | 5.5 ms | 7.0 ms |
| Level, recorder of another program | 3.7 ms | 5.9 ms | 6.3 ms |
| Script, own recorder | 3.7 ms | 5.8 ms | 7.2 ms |
| Script, recorder of another program | 4.0 ms | 6.2 ms | 6.9 ms |

How old the values of the other sources are when they can be used, each for 15 s, with the same simulated devices. "From another program" is again the network inside one computer.

| Source | Median | 95 % within | Slowest | Median, from another program |
|---|---|---|---|---|
| VR controller | 2.7 ms | 5.0 ms | 7.0 ms | 3.0 ms |
| Two-photon ROIs | 2.9 ms | 5.3 ms | 6.0 ms | 3.0 ms |
| Widefield | 3.0 ms | 5.3 ms | 6.6 ms | 3.2 ms |
| Fibers | 3.1 ms | 5.4 ms | 6.5 ms | 3.3 ms |
| Electrophysiology | 5.1 ms | 8.7 ms | 12.0 ms | 5.3 ms |
| Behaviour camera | 6.4 ms | 9.4 ms | 25.2 ms | 6.7 ms |
| Photometry | 6.9 ms | 14.1 ms | 15.7 ms | 7.2 ms |

- **From when it counts:** for images, from when pyRIS gets them from the camera or the board. The exposure and the transfer come on top.
- **Electrophysiology and photometry** only have the count of their samples: the quickest one of the last 10 s counts as not late.
- **Behaviour camera:** the simulated tracking takes hardly any time. A real network takes longer, and the table shows how long.
- **Virtual reality** needs a display and has not been measured.
- The wait for the next samples of the recorder, up to 5 ms, comes on top for all of them.

With a script the page counts from the newest sample that the script had, because only the script knows what made it say yes. The event itself can be up to 5 ms older.

If 5 ms is too late, use the closed loop of the [ephys program](ephys.md#closed-loop), about 0.5 ms.

## Data of other computers

What is recorded on Main or on another Aux computer can start something here. The computers need a network cable to the same network.

1. In each program that has the data: *Settings, Triggers*, *Give the data of this program to other computers*.
2. At the computer with the line: enter the names of the others in *Computers whose data can start something here*, with `;` between them. `localhost` stands for other pyRIS programs on this computer.
   Restart the programs.
3. The line below says whether each computer answers, and how long the network takes. The firewalls have to let the port through, and the next two: several programs of one computer take one each.
4. The values are now in the list *Trace*, and in the table of the script, with the computer that they come from.

For the traces of an **auxiliary recorder** on another computer choose *Traces of: Another computer* in *Starts with*. Then its samples are looked through in place of those of the recorder here, so both
need the start trigger.

- **No recording waits for the network.** If the other computer does not keep up, it gets no values for a while, or has to connect again.
- **It only reads.** Nothing can be changed through it. Any computer of the network that asks gets the data, so this is off until you switch it on.
- **If the connection is lost,** no trigger comes from there, and an error says so.
- **Two clocks,** only with *Traces of: Another computer*: time 0 is the start trigger at both computers. Their clocks can differ by about 0.1 s after an hour, which matters for *Not before* and for times in the files, not for how
  late a trigger is.

## Files

| File | Content |
|---|---|
| `<recording>_estim.csv` | the pulses of the modules. `event_s` is the time of the trigger, `on_s` the time at which the board was told to play |
| `<recording>_events.csv` | the behaviour events: time, event, line, how long it was open, time of its trigger, and what started it |
| `<recording>_trigger_<module>.py` | your script, as it was used |

The rule is also in the `.ach` file. To know when something really came, record a copy of its line on an input.
