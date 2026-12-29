# Patch clamp

An NI board and any amplifier with analog outputs and an input for an external command. Part of [Ephys](ephys.md); recording, files and start signal are described there.

> **Not tried with a real amplifier yet.** [What to check](../keller-lab-setups/rigs/rig4-ephys/TODO.md)

## Before the first cell

1. In *Settings, Amplifier*, enter which output of the amplifier goes to which input of the board, and mode and gains as they are set at the amplifier. A [MultiClamp 700B](#multiclamp-700b) tells them itself. A sensitivity that is empty is not guessed: a real board is used only once all are entered.
2. Enter the **limit** of the command. More is refused, never cut off.
3. Connect a model cell and press *Seal test*.

## At the cell

The signals run through the window all the time. Nothing is saved until you record.

![A protocol of current steps while the images are recorded](screenshots/ephys_cell.png)

### Seal test

A small pulse again and again. The resistance comes from its end. In voltage clamp, the series resistance comes from the peak at its start.

### Holding

It is given while the program listens, and is 0 when the program starts and after *Stop*. A new value counts at once, also during a seal test. During a protocol it counts as soon as that is over.

### Protocols

Steps, ramps or trains of pulses, one sweep after the other. Set them on the page [Stimulation](stimulation.md), which draws them beforehand. Start them there or on the ephys page, at once or some time after the next start trigger. *Sweeps* lays the answers of the cell over each other. A protocol that starts with a recording also ends with it.

<details>
<summary>How exact is the timing?</summary>

- **Steps of the command** are one sample of the inputs, 50 µs at 20 kHz. Or 10 µs, whatever the recording has: a clock of its own on the same board then gives the command. Choose it in the bar *Timing* of the page *Stimulation*, which first says what it needs.
- A pulse of 10 µs is given as it is set, but the *recorded* command shows it only as well as the inputs are fast. `S1-T350012_patch_estim.csv` has its times, with fractions of a sample.
- **The start** is given by the program. With simulated boards it came 0.4 ms after the start trigger (slowest 0.55 ms), and within 0.15 ms of its time if it begins later. The bar *Timing* shows what your computer reaches. The details of the recording have the sample at which it really began, and a message comes if that was more than 10 ms late.

</details>

## MultiClamp 700B

pyRIS gets the mode, the gains, the signals at both outputs and the sensitivity of the command from its program MultiClamp Commander, and follows every change within about 0.1 s. **pyRIS changes nothing at the amplifier.**

1. Start the Commander on the same computer, by the same Windows user.
2. In the Commander, put membrane potential and membrane current on the two outputs, in either order.
3. In *Settings, Amplifier*, choose *Molecular Devices MultiClamp 700B*, its channel, and the inputs of the board at its primary and secondary output.

| What happens | What pyRIS does |
|---|---|
| You change the mode | A seal test or protocol ends, and the command goes to the holding value of the new mode. A closed loop with a command is switched off, because its amplitude was meant in the other unit |
| I = 0 | No command can be given |
| You change mode or gains during a recording | Vm and Im stay right. The file keeps the scale of its start, and the samples are converted. Those of the 0.1 s before pyRIS knows of the change still have the old scale. `S1-T350012_patch_ephys.json` lists every change |
| The Commander does not answer | The page says so. What runs goes on, but no new seal test or protocol can be started |

## The pipette

A micromanipulator can be moved from pyRIS, with depth, limits and a stop button: see [Micromanipulator](micromanipulator.md).
