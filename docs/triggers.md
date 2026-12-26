# Triggers and behaviour events

A stimulation module, an air puff, water or an event of your own can wait for a **trigger**: something that happens in the recorded traces.

- **Stimulation:** choose it on the page [Stimulation](stimulation.md), panel *Starts with*.
- **Behaviour events:** choose it on the page *Training*, view [Behaviour events](#behaviour-events), panel *Given when*.

Triggers are found by the [auxiliary recorder](auxiliary-and-vr.md#auxiliary-recorder), so the line has to be on the auxiliary computer. pyRIS on the imaging computer does not see the
traces: there everything starts with the recording.

> **Tried with simulated devices only.** Look at each trigger with an oscilloscope before an animal is connected. What to check is in the `TODO.md` of each setup.

## What can be a trigger

![A module that waits for a lick](screenshots/stim_trigger.png)

| What starts it | The trigger comes when |
|---|---|
| The recording | the start trigger rises. The board starts itself, so this is exact |
| At fixed times (behaviour events) | a time after the start is reached, then at equal intervals |
| A trace | any trace of the auxiliary recorder goes above or below a voltage, or comes between two, and stays there for some ms |
| Running onset, visual onset, mismatch | as for [Photoconversion](stimulation.md#photoconversion). The setup names their inputs |
| Make my own | [your script](#your-own-trigger) says so |

- **Not before, At least between two, Highest number** count for each recording. A trigger that comes too soon, or while the pulses of the last one still run, is left out and counted.
- **Only in a recording.** What is there already at its start gives no trigger; the trace has to change.
- **Several modules** can wait at once, each for its own trigger. If two use the same part of a board (its digital lines, or its analog outputs), only one plays at a time.
- **Digital lines and analog outputs have one clock each.** So on one part of a board all modules either start with the recording or wait for triggers. If they do not fit, pyRIS says it when you arm.
- **ECT and tDCS** are armed for one recording and come once in it, also with a trigger.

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

- **Names:** the table at the right has everything that is recorded, with the name for the script, what it is, and its value now. The names are those of your *Channels* page.
  Write what you need into the brackets of `trigger(...)`.
- **Each trace** is a numpy array in volts, with the last second (or `SECONDS`). The newest sample is the last one.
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
- Rewards that depend on trials and on what the mouse does are in the view *Training with licks*.

## How late

A trigger is found by the program, not by the board. pyRIS measures the delay from the sample with the trigger to the order to the board, for each trigger, and shows it on the page. The
times of both are in the file.

| Part | Time |
|---|---|
| Waiting for the next samples | up to 5 ms: while something waits for a trigger, the inputs are read every 5 ms (`analog_in.trigger_block_ms`), otherwise every 50 ms |
| Your own script | about 0.2 ms, if it only looks at a few traces |
| Traces of another computer | about 0.3 ms, if the network is free |
| The board starts | not measured yet |

Measured with 600 licks for each case, from the lick in the trace to the order to the board. Simulated boards on Linux; for "another computer" two programs that talk over the network inside one
computer, so a cable and a switch come on top. Two computers and real boards have not been measured.

| Trigger | Median | 95 % within | Slowest |
|---|---|---|---|
| Level, own recorder | 3.4 ms | 5.5 ms | 7.0 ms |
| Level, recorder of another program | 3.7 ms | 5.9 ms | 6.3 ms |
| Script, own recorder | 3.7 ms | 5.8 ms | 7.2 ms |
| Script, recorder of another program | 4.0 ms | 6.2 ms | 6.9 ms |

With a script the page counts from the newest sample that the script had, because only the script knows what made it say yes. The event itself can be up to 5 ms older.

If 5 ms is too late, use the closed loop of the [ePhys program](ephys.md#closed-loop), about 0.5 ms.

## Traces of another computer

The recorder can be on another computer than the line. Both need the start trigger, and a network cable to the same network.

1. At the recorder: *Settings, Triggers*, *Give the traces of this recorder to another computer*.
2. At the computer with the line: enter the name of the first computer in *Computer whose traces can start something here*. Restart both programs.
3. The line below says whether the traces come, and how long the network takes. The firewalls have to let the port through.
4. In *Starts with* choose *Traces of: Another computer*.

- **The recorder never waits for the network.** If the other computer does not keep up, the connection is ended and made anew.
- **It only reads.** Nothing can be changed at the recorder. Any computer of the network that asks gets the traces, so this is off until you switch it on.
- **If the connection is lost,** no trigger comes, and an error says so.
- **Two clocks:** time 0 is the start trigger at both computers. Their clocks can differ by about 0.1 s after an hour, which matters for *Not before* and for times in the files, not for how
  late a trigger is.

## Files

| File | Content |
|---|---|
| `<recording>_estim.csv` | the pulses of the modules. `event_s` is the time of the trigger, `on_s` the time at which the board was told to play |
| `<recording>_events.csv` | the behaviour events: time, event, line, how long it was open, time of its trigger, and what started it |
| `<recording>_trigger_<module>.py` | your script, as it was used |

The rule is also in the `.ach` file. To know when something really came, record a copy of its line on an input.
