# Harp Behavior board

pyRIS can use a [Harp Behavior board](https://harp-tech.org/device.behavior) beside the [auxiliary recorder](auxiliary-and-vr.md#auxiliary-recorder): its outputs for water, air puffs, lights,
tones, servo motors and [events of your own](triggers.md#behaviour-events), its inputs as traces for [triggers](triggers.md), and its triggers for cameras. No setup in this repository has one.

> **Untested.** Nobody has run it on a real board yet, only on an imitated one that speaks the same protocol. Before a mouse is there, measure with an oscilloscope: the length of the pulses, and that all outputs are low
> after a pulse, after *Stop* in the middle of a pulse, and when the program is ended by force or the USB cable is pulled. Measure the
> current of an LED output and the pulses for a servo motor before the LED or the motor is connected.

## Switch it on

1. `uv sync --extra behaviour-board-harp`, with the other extras of the setup.
2. In the window for a new setup choose *Harp Behavior board* for the valves, for the inputs, or for both, and enter its serial port, such as `COM5`. In a rig file: `hardware: {valves: harp-behavior-valves,
   behaviour_board: harp-behavior-inputs}` and `harp: {port: COM5}`.
3. Everything else is in *Settings, Harp board* (port, inputs, cameras) and *Settings, Harp outputs* (lights, tones, motors). Both parts use the same connection. New settings hold after a restart.

## Outputs

| Line | Output | Settings |
|---|---|---|
| `Harp/SupplyPort0` to `2` | 12 V at the ports, made for valves | |
| `Harp/DOPort0` to `2` | digital output at the ports | |
| `Harp/DO0` to `3` | digital outputs, 5 V | |
| `Harp/PWM0` to `3` | a tone or a dimmed light: quick pulses at `DO0` to `3` | frequency 1 to 10,000 Hz, high for 1 to 99 % of the time |
| `Harp/LED0`, `1` | LED at `L0`, `L1`, with a constant current | current 2 to 100 mA, and the highest one allowed |
| `Harp/RGB0`, `1` | colour LED at the RGB connector | red, green and blue, 0 to 255 |
| `Harp/Servo2`, `3` | servo motor at `DO2`, `DO3` | pulse at rest and when given, shortest and longest pulse allowed, period |

Enter the line on the *Training* page, like one of an NI board, for water, an air puff, the cue or an event of your own. The board itself times each opening, light and tone, in whole ms up to 65,535; other times
are refused, not rounded. Before each one the board has to confirm its length, and that it will end it by itself. Without that nothing is given.

- **Limits:** values beyond those of the maker, or beyond the ones that you allow, are refused. Enter the highest current of the LED and the range of the motor from their data sheets first.
- **Servo motors** go to *when given*, stay there for the length of the event, and go back to *at rest*. *Stop* sends them back at once. The board cannot time the way back, so pyRIS sends it, some ms late at times. **If
  the program is ended by force, the motor stays where it is** until pyRIS connects to the board again. When you arm it, it moves to *at rest* from wherever it is: keep fingers and mice away.
- **One output, one use:** `DO0` is also `PWM0` and the triggers of camera 0, `DO2` is also `PWM2` and `Servo2`. pyRIS refuses a second use.

## Camera triggers

In *Settings, Harp board*: triggers for camera 0 at `DO0` and camera 1 at `DO1`, 2 to 600 Hz, in each recording or all the time. The board keeps their rate and tells the time of each one: the trace *Camera 0* counts them, and
`<recording>_harp.csv` has a row for each. In a recording they begin some ms after the start trigger. Take the time of a frame from the file, not from its number and the rate.

This is for a camera that no other part of pyRIS triggers. The cameras for imaging stay at the board of the setup.

## Copies of signals

The board can repeat the beam or the valve of each port at `DIO0` to `2` or `DO0` to `3`, without the computer in between. So an exact copy of each poke or drop can go to the board of the auxiliary recorder.
It can also tell the time of its clock at port 2, as serial pulses once a second (1000 baud), for devices that are not from Harp.

When pyRIS connects and when it closes, it switches the triggers, tones, motors and copies of the board off. If the program is ended by force, triggers, motors and copies go on until it connects again.

## Inputs

| Trace | Value |
|---|---|
| *Port 0* to *2*, *DI3* | 5 while the input is high, else 0. What the beam of a nose port gives when it is broken depends on the port: look at the trace |
| *Analog input 0*, *1* | what the converter of the board gives, in counts. Off until you switch it on |
| *DIO0* to *2* | 5 while the line of the port is high, else 0. Off until you switch it on |
| *Camera 0*, *1* | how many triggers the board has given to this camera |
| *Encoder* | counts at port 2: all together, or since the last value. Off until you switch it on. It counts from -32,768 to 32,767 and begins again |

`<recording>_harp.csv` has each change of an input, and each analog value: time from the start trigger in seconds, `harp_s`, the time by the clock of the board, name and value.

**Two clocks:** `time_s` follows from when a value came through USB, so it can be some ms off. `harp_s` is exact, but by the clock of the board. To bring both together exactly, connect the start trigger of the
recording to an input of the board as well. Then its row in the file is time 0.

If the cable is pulled, an error says so, no trigger comes from the board, and pyRIS connects again once it is back. A recording during which that happened is marked with a problem.

*Pause after a change of an input* (1 ms, as the board has it from the start) leaves out the flicker of a beam. A second change that comes sooner is seen late or not at all; 0 switches the pause off.

## What pyRIS does not use

The lines `DIO0` to `2` as outputs of the computer: the firmware of the board does not have that yet, only the copies above.
