# Harp Behavior board

pyRIS can use a [Harp Behavior board](https://harp-tech.org/device.behavior) beside the [auxiliary recorder](auxiliary-and-vr.md#auxiliary-recorder): its outputs for water, air puffs and [events of your
own](triggers.md#behaviour-events), and its inputs as traces for [triggers](triggers.md). No setup in this repository has one.

> **Untested.** Nobody has run it on a real board yet, only on an imitated one that speaks the same protocol. Before a mouse is there, measure with an oscilloscope: the length of the pulses, and that all outputs are low
> after a pulse, after *Stop* in the middle of a pulse, and when the program is ended by force or the USB cable is pulled.

## Switch it on

1. `uv sync --extra harp`, with the other extras of the setup.
2. In the window for a new setup choose *Harp Behavior board* for the valves, for the inputs, or for both, and enter its serial port, such as `COM5`. In a rig file: `hardware: {valves: harp-behavior-valves,
   behaviour_board: harp-behavior-inputs}` and `harp: {port: COM5}`.
3. Everything else is in *Settings, Harp board*. Both parts use the same connection.

## Outputs

| Line | Output |
|---|---|
| `Harp/SupplyPort0` to `2` | 12 V at the ports, made for valves |
| `Harp/DOPort0` to `2` | digital output at the ports |
| `Harp/DO0` to `3` | digital outputs |

Enter the line on the *Training* page, like one of an NI board. The board itself times each opening, in whole ms up to 65,535; other times are refused, not rounded. Before each opening the board has to confirm its
length, and that it will close the output by itself. Without that nothing is opened.

## Inputs

| Trace | Value |
|---|---|
| *Port 0* to *2*, *DI3* | 5 while the input is high, else 0. What the beam of a nose port gives when it is broken depends on the port: look at the trace |
| *Analog input 0*, *1* | what the converter of the board gives, in counts. Off until you switch it on |
| *Encoder* | counts at port 2: all together, or since the last value. Off until you switch it on. It counts from -32,768 to 32,767 and begins again |

`<recording>_harp.csv` has each change of an input, and each analog value: time from the start trigger in seconds, `harp_s`, the time by the clock of the board, name and value.

**Two clocks:** `time_s` follows from when a value came through USB, so it can be some ms off. `harp_s` is exact, but by the clock of the board. To bring both together exactly, connect the start trigger of the
recording to an input of the board as well. Then its row in the file is time 0.

If the cable is pulled, an error says so, no trigger comes from the board, and pyRIS connects again once it is back. A recording during which that happened is marked with a problem.

## What pyRIS does not use

The camera triggers, servo motors, PWM and the LED outputs of the board. In pyRIS cameras and lights belong to the board of the setup, which is its only clock.
