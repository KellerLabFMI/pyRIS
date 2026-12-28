# Harp Behavior board

A [Harp Behavior board](https://harp-tech.org/device.behavior) beside the [auxiliary recorder](auxiliary-recorder.md): valves, lights, tones, servo motors, inputs from nose ports, and triggers for cameras.

> **Untested on a real board.** Before a mouse is there, measure with an oscilloscope: the length of the pulses, and that all outputs are low after a pulse, after *Stop* in the middle of one, when the program is ended by force, and when the USB cable is pulled. Measure the current of an LED output and the pulses for a servo motor *before* the LED or the motor is connected.

## Switch it on

1. `uv sync --extra behaviour-board-harp`, with the other extras of the setup.
2. When you [make the setup](new-setup.md), choose *Harp Behavior board* for the timed outputs (valves), for the inputs, or for both, and enter its serial port, such as `COM5`.
3. Everything else is in *Settings, Harp board* (port, inputs, cameras) and *Settings, Harp outputs* (lights, tones, motors). New settings hold after a restart.

<details>
<summary>In a rig file written by hand</summary>

`hardware: {valves: harp-behavior-outputs, behaviour_board: harp-behavior-inputs}` and `harp: {port: COM5}`

</details>

## Outputs

Enter the line on the [*Training*](training.md) page, for water, an air puff, the cue or an [event of your own](triggers.md#behaviour-events).

| Line | Output | Settings |
|---|---|---|
| `Harp/SupplyPort0` to `2` | 12 V at the ports, made for valves | |
| `Harp/DOPort0` to `2` | digital output at the ports | |
| `Harp/DO0` to `3` | digital outputs, 5 V | |
| `Harp/PWM0` to `3` | a tone or a dimmed light: quick pulses at `DO0` to `3` | frequency 1 to 10,000 Hz, high for 1 to 99 % of the time |
| `Harp/LED0`, `1` | LED at `L0`, `L1`, with a constant current | current 2 to 100 mA, and the highest one allowed |
| `Harp/RGB0`, `1` | colour LED at the RGB connector | red, green and blue, 0 to 255 |
| `Harp/Servo2`, `3` | servo motor at `DO2`, `DO3` | pulse at rest and when given, shortest and longest pulse allowed, period |

- **The board times each opening itself,** in whole ms up to 65,535. Before each one it has to confirm the length, and that it will end it by itself. Without that nothing is given.
- **Limits:** first enter the highest current of the LED and the range of the motor from their data sheets. More is refused.
- **One output, one use:** `DO0` is also `PWM0` and the triggers of camera 0, `DO2` is also `PWM2` and `Servo2`. pyRIS refuses a second use.

> **Servo motors: keep fingers and mice away when you arm.** The motor moves to *at rest* from wherever it is. *Stop* sends it back at once. But **if the program is ended by force, the motor stays where it is** until pyRIS connects to the board again.

## Inputs

| Trace | Value |
|---|---|
| *Port 0* to *2*, *DI3* | 5 while the input is high, else 0. What a broken beam gives depends on the port: look at the trace |
| *DIO0* to *2* | the same for the line of the port. Off until you switch it on |
| *Analog input 0*, *1* | what the converter gives, in counts. Off until you switch it on |
| *Camera 0*, *1* | how many triggers the board has given to this camera |
| *Encoder* | counts at port 2: all together, or since the last value. It counts from -32,768 to 32,767 and begins again. Off until you switch it on |

They can be [triggers](triggers.md), and `<recording>_harp.csv` has each change.

**Two clocks.** `time_s` follows from when a value came through USB, so it can be some ms off. `harp_s` is exact, but by the clock of the board. To bring both together, connect the start signal of the recording to an input of the board as well. Its row in the file is then time 0.

*Pause after a change of an input* (1 ms) leaves out the flicker of a beam. A second change that comes sooner is seen late or not at all; 0 switches the pause off.

## Camera triggers

In *Settings, Harp board*: camera 0 at `DO0` and camera 1 at `DO1`, 2 to 600 Hz, in each recording or all the time. In a recording they begin some ms after the start signal. **Take the time of a frame from `_harp.csv`,** not from its number and the rate.

This is for a camera that no other part of pyRIS triggers. The cameras for imaging stay at the board of the setup.

## Copies of signals

The board can repeat the beam or the valve of each port at `DIO0` to `2` or `DO0` to `3`, without the computer in between. Connect it to the auxiliary recorder for an exact copy of each poke or drop. It can also tell the time of its clock at port 2, as serial pulses once a second (1000 baud).

## If something fails

- **The cable is pulled:** an error says so, no trigger comes from the board, and pyRIS connects again once it is back. The recording is marked with a problem.
- **The program is ended by force:** triggers, motors and copies go on until pyRIS connects again. When it connects and when it closes, it switches them off.
- `DIO0` to `2` cannot be outputs of the computer: the firmware of the board does not have that yet.
