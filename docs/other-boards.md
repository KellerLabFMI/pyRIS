# LabJack, Measurement Computing and Bpod

Boards that are not from NI, beside or in place of the NI board of the [auxiliary recorder](auxiliary-and-vr.md#auxiliary-recorder). None of them can be the clock of an imaging setup; that needs an NI board. For Arduino, Teensy, Pico and ESP32
see [Microcontrollers](microcontrollers.md), and for the Harp Behavior board [Harp](harp.md). No setup in this repository has one of them.

> **Untested.** They were tried with imitated boards only. Before a mouse is there, measure each output with an oscilloscope: the length of a pulse, and that it is low after a pulse, after *Stop* in the middle of one, when
> the program is ended by force, and when the cable is pulled.

| Board | Water, air puffs, events | Analog inputs | Install | Also needed on the PC |
|---|---|---|---|---|
| LabJack T4, T7, T8 | `LabJack/DIO2`, up to 400 s | 4, 14 or 8 | `uv sync --extra analog-in-labjack` | the maker's LJM library |
| Measurement Computing USB-1808X | `MCC/TMR0`, `MCC/TMR1`, up to 20 s | 8 at the same moment | `uv sync --extra analog-in-mcc` | InstaCal with the Universal Library (Windows) or libuldaq (Linux) |
| Bpod State Machine r0.7 to 2+ | `Bpod/Valve1`, `BNC1`, `Wire1`, `PWM1`, and so on, up to an hour | not used | `uv sync` | firmware 22 or 23 |

Choose the board in the window for a new setup, or in *Settings* under *Training* (valves) and *Board* (inputs). In a rig file: `hardware: {valves: labjack-valves, analog_in: labjack-inputs}`; the others are `mcc-valves`, `mcc-inputs` and
`bpod-valves`. Its serial number or port is then in *Settings, Other boards*. Enter the line on the *Training* page.

In all of them the board itself ends each opening, so a program that stands still leaves no valve open. No output can drive a valve: it needs a valve driver, except for the valve ports of a Bpod.

## LabJack

- Only some lines can time a pulse: `DIO6` and `7` of a T4, `DIO0` and `2` to `5` of a T7, `DIO2` to `8`, `11` and `12` of a T8. pyRIS refuses the others.
- The lines share one clock, so one opening comes after the other.
- Put a resistor to ground at the input of the valve driver: while the board starts, its lines are inputs.
- A T8 takes *Differential* for its inputs, a T4 *Against ground*.
- If samples are lost, the recorder stops with an error. A file never has a gap that nobody knows of.

## Measurement Computing

- Written for the USB-1808X, and the USB-1808 with 50,000 instead of 200,000 samples a second. Another board with timers or analog inputs may work; what it cannot do, its library refuses.
- Its digital lines are set by software only. Nothing would close a valve there if the program stood still, so pyRIS refuses them.
- If you use inputs that are far apart, those in between are read as well. Choose neighbours for high rates.

## Bpod

- Close the Bpod software first: only one program can use the port. pyRIS does not run Bpod protocols; it uses the Bpod as a board whose outputs are timed in steps of 0.1 ms. Other lengths are refused.
- One opening at a time, one after the other.
- `PWM1` to `8` are the lights of the ports, with full brightness.
- Its inputs are not read. Take them to the board of the recorder.
