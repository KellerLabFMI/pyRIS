# Stimulation

All stimulation is on one page, **Stim**. It is made of modules. Use one, or several together, for your experiment.
Like every page it can be [detached](window.md) into a window of its own.

![The Stim page of the auxiliary recorder](screenshots/stim.png)

| Module | What pyRIS gives | Offered |
|---|---|---|
| Opto | pulses for the laser; on the imaging computer also targets, power and a sequence | on setups with an opto laser (`hardware.opto`) |
| ECT | one trigger for the shock generator, and a relay that disconnects the EEG from 200 ms before to 200 ms after | everywhere |
| TMS | one trigger per pulse, in bursts and trains | everywhere |
| DBS | the same | everywhere |
| Transcranial | the same | everywhere |
| Patch clamp | current or voltage through the pipette, in sweeps | in the [ePhys program](ephys.md#patch-clamp), which has the amplifier |

pyRIS gives triggers. Current, strength and shape are set at the stimulator.

> **Not tried on hardware yet.** The lines and what has to be checked are in the `TODO.md` of each setup. Before an animal is connected, look at the
> triggers with an oscilloscope.

## Where the line is

Each module has its line on the board of one computer, and only pyRIS on that computer controls it. On the other computer the page says where it is
controlled, and shows no controls.

- **ECT, TMS, DBS, transcranial:** choose the computer and enter the line in the panel *Lines*, then *Apply*. Do it on both computers. The line
  belongs to one board, so it has to be entered again after a change of the computer.
- **Opto:** the computer is chosen in Settings, *The opto stimulation line is on*. pyRIS on the imaging computer then leaves the laser alone, and
  hides its other opto controls.
- **Line not set:** a placeholder. The module can be looked at but not armed, and no output is touched.

| Where | Good for | Lines |
|---|---|---|
| Imaging computer | pulses at a known place in a frame, such as opto between two frames | a free line of port0, for example `port0/line8` |
| Auxiliary computer | everything else. The start trigger of the recording starts the pulses, which then run on the clock of that board | on the board with the start trigger: `Dev1/port0/line8`, or `Dev1/ao3` for a pulse of 5 V |

On the imaging computer ECT, TMS, DBS and transcranial pulses are possible only on widefield setups whose cameras the board triggers. On the
two-photon setups, and with a camera that runs at its own rate, use the auxiliary computer.

## Giving pulses

1. Press the button of the module. It is lit while the experiment uses it. Press it again to leave it out. If another module is shown, the first
   press only shows this one.
2. Set its times. They count from the start of the recording. The plot shows the pulses of all used modules together.
3. Press *Arm*. On the auxiliary computer *Listen* has to be on, and the start trigger low.
4. Start the recording on the imaging computer.

- **Armed until you change something:** a new setting or line, *Disarm*, or a restart disarms the module. TMS, DBS, transcranial and opto stay armed
  for the next recordings.
- **ECT is armed for one recording.** It gives one shock. Its duration has no preset: enter it.
- **Used but not armed:** the imaging computer refuses to record. The auxiliary computer cannot refuse, so it reports an error.
- **Recording in several files:** the pulses go through. A new file does not start them again.
- **To stop:** on the auxiliary computer *Stop stimulation* sets all lines low, and the recording goes on. On the imaging computer the pulses are
  part of the recording, so *Stop recording* ends both.

Patch clamp is not armed either: *Run protocol* starts it, at once or with the next recording. Beside it is the panel of the
[micromanipulator](ephys.md#micromanipulator).

Opto on the imaging computer is not armed. It follows its own plan: see [Widefield](widefield.md#opto-stimulation) and
[Two-photon](two-photon.md#opto-stimulation).

## Trains and bursts

| Setting | Meaning |
|---|---|
| First pulse after | from the start of the recording |
| Pulse width | how long the line is high |
| Pulses per burst, intra burst frequency | the pulses in one burst; 1 gives single pulses |
| Inter burst frequency | bursts (or single pulses) per second in a train |
| Train on, train off, number of trains | how long a train lasts, the pause after it, and how many there are |

Settings that do not fit each other are refused, not changed. An example is a burst that is longer than the time to the next one.

## What is saved

The pulses that were given are in `<recording>_estim.csv`, beside the recording of the computer that gave them: module, line, begin and end. On
the imaging computer the frame of each channel is there too. The auxiliary recorder also writes the settings into its `.ach` file. These are the
times the board was told to play. To know what reached the animal, record the trigger on an input of the auxiliary recorder.

## Adding a module

A module is a class in `src/pyris/engine/stim/modules.py` with its name, its lines and its settings, and an entry in `settings.py` beside it. The
page, arming and files come with it. A stimulator that needs more than a trigger gets a view of its own, which is given to `StimPage` (`views`). A device that belongs to certain modules, such as
a micromanipulator, gets a panel beside them (`panels`).
