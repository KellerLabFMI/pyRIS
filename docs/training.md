# Training with licks

Give the mouse water or an air puff for its licks. It is the view *Training with licks* of the page **Training**, on the computer of the [auxiliary recorder](auxiliary-recorder.md).

![Training](screenshots/auxrec_training.png)

> Only run with simulated valves. Try it: `uv run pyris --rig rig4-2p-aux --simulate`

The other view, [Behaviour events](triggers.md#behaviour-events), gives water, a puff or an event of your own whenever its trigger comes, without trials.

## First use at a setup

1. **Board:** choose it in *Settings, Training*.
2. **Lick detector:** connect it to an input of the recorder and add that input on the *Channels* page.
3. **Valves:** enter the line of each under *Water and air puffs*: a counter (`Dev1/ctr0`), or port0 of an X Series board (`Dev1/port0/line8`).
4. **Without a mouse,** check *Give once*, *Stop training*, and that all valves close when the program closes.
5. **Drop size:** enter how long the valve is open, press *Test* with 100 openings, and weigh the water.

> **One line, one program.** If the 2D tunnel of the virtual reality opens the valve itself, do not enter its line here. If the training should open it, connect the reward signal of the virtual reality to an input, and use that signal as the beginning of a trial.

## How a trial works

```mermaid
flowchart LR
    A[Trial begins<br/>signal, or random pause] --> B[Delay] --> C[Time window] --> D{What does<br/>the mouse do?}
    D -->|lick at spout A| E[water, puff or nothing]
    D -->|lick at spout B| F[water, puff or nothing]
    D -->|no lick| G[water, puff or nothing]
```

| Setting | What it does |
|---|---|
| *A trial begins with* | *A signal at an input*, *After a random pause*, or *No trials, only free licks* |
| *Kinds of trials* | each has its own signal voltages (or share of the trials), and what is given for a lick at spout A, at spout B, and for no lick, each with a probability |
| *What the mouse gets* | the first lick decides at once, or it is given at the end of the window, or always |
| *Licks count after*, *Time to lick* | the window. *No limit*: the trial lasts until the mouse licks where it gets something |
| *Free water in* | part of the trials in which the water comes without a lick |
| *More after (s)* | more rewards in one trial, for a mouse that stays in a reward zone |
| *The trial ends when its signal ends* | nothing is given once the signal is over |
| *A lick outside of the trials gives* | water or a puff for licks between the trials. After water, no puff for the time that is set: the mouse is drinking |
| *At least between two* | an opening that would come sooner is left out |
| *Highest number of rewards* | the training ends by itself |

Water comes up to about 0.1 s after the lick, because the inputs are read in blocks. How long a valve is open is timed by the board.

## Settings for common tasks

| Task | Settings |
|---|---|
| Free licking | *No trials, only free licks*. Lick outside of the trials → water |
| Lick for one stimulus, not for the other | *Signal*, two kinds (1.2 to 1.3 V and 2.2 to 2.3 V). First kind: lick → water, no lick → puff. Second kind: the other way round. *At the end of the window* |
| Lick left or right | *After a random pause*, two kinds with share 1: lick A → water A, and lick B → water B. *Time to lick*: no limit |
| Choice between two sides after a cue | *After a random pause*, a line for the cue, *Licks count after* the grace period, two kinds: the right side → water, the other side and no lick → puff. *Free water in* 10 % |
| Lick at a perturbation | *Signal* of the perturbation. Lick → water with a probability, lick outside → puff with a probability |
| Free water after a perturbation | the same, with *No lick* → water with a probability, *At the end of the window* |
| Water at random times | *After a random pause*, *Given at once*, *Highest number of rewards* |
| Reward zone in the tunnel | *Signal* of the zone, *Given at once*, *Licks count after* the time in the zone, *More after (s)*, *The trial ends when its signal ends* |
| Water on a signal of another computer | *Signal*, *Given at once* |

These are the tasks of the lab's earlier LabVIEW programs. Those also played tones from the computer; here the cue is a line that a buzzer or a light can use.

## By hand

- ***Give once*:** one opening. During a training it is counted and written to the file.
- ***Test*:** many openings, to weigh the water.
- ***Flush*:** open for up to 30 s, to fill or clean the tube. *Close* ends it at once.

## Files

In the save folder of the recorder. Each line is one event: time in s, event, trial, kind, spout or output, and why.

| File | What is in it |
|---|---|
| `training_<date>_<time>.csv` | the whole training, with all settings in its first lines |
| `<recording>_training.csv` | the events during one recording. Time 0 is its start trigger |

The training does not need a recording, and a recording goes on when the training stops. A valve that fails ends the training with a message, not the recording.

**Record the lick detector and a copy of the valve line** with the recorder: these traces show what really happened.
