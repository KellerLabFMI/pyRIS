# Arduino, Teensy, Raspberry Pi Pico and ESP32

pyRIS can use a microcontroller beside the [auxiliary recorder](auxiliary-and-vr.md#auxiliary-recorder): its outputs for water, air puffs, lights, tones and [events of your own](triggers.md#behaviour-events), its
inputs and an encoder as traces for [triggers](triggers.md), and triggers for two cameras. It needs the firmware of pyRIS, in [`firmware/pyris_io`](../firmware/pyris_io). No setup in this repository has one.

> **Untested.** The firmware has been compiled for all boards below. It ran on a computer together with pyRIS, and for the Arduino Uno in a simulator of its chip, but not on a real board. Before a mouse is there, measure with
> an oscilloscope: the length of the pulses, and that all outputs are low after a pulse, after *Stop* in the middle of a pulse, when the program is ended by force, when the USB cable is pulled, and while the board starts.

## Which board

| Board | Shortest pulse | Steps | Level | Outputs, digital inputs, encoder | Analog inputs |
|---|---|---|---|---|---|
| Teensy 4.0, 4.1 | 10 µs | 1 µs | 3.3 V | 2 to 12 and 18 on, up to 23 (4.0) or 41 (4.1); 13 only as an input | 4: pins 14 to 17 |
| Raspberry Pi Pico, Pico 2 | 10 µs | 1 µs | 3.3 V | GP0 to GP22 | 3: GP26 to 28 |
| ESP32 | 20 µs | 1 µs | 3.3 V | 4, 13, 16 to 19, 21 to 23, 25 to 27, 32, 33 | 4: 36, 39, 34, 35 |
| ESP32-S3 | 20 µs | 1 µs | 3.3 V | 8 to 17, 21, 38 | 4: 4 to 7 |
| Arduino Uno | 200 µs | 4 µs | 5 V | 2 to 12; 13 only as an input; encoder at 2 and 3 | 4: A0 to A3 |
| Arduino Mega | 200 µs | 4 µs | 5 V | 2 to 53; 13 only as an input; encoder at 2, 3, 18 to 21 | 4: A0 to A3 |

For a new setup take a Teensy or a Pico. All of them can have 8 outputs, 8 digital inputs, an encoder and 2 camera triggers at a time. Analog inputs give up to 1000 values a second, those of an Arduino 100.

- **Not the clock of a setup.** The frames, LEDs and lasers of an imaging setup stay at its board. pyRIS does not offer a microcontroller for them.
- **USB only.** Wi-Fi and Bluetooth of an ESP32 or Pico W stay off, because they would hold up the pulses.
- **A Raspberry Pi with Linux** (3, 4, 5, Zero) is a computer, not a microcontroller: Linux can hold up a pulse at its pins, so pyRIS does not use them.

## Load the firmware

1. Install the [Arduino IDE](https://www.arduino.cc/en/software). In its *Boards Manager* add the board: *Arduino AVR Boards* for Uno and Mega, *esp32* by Espressif (3.0 or later), *Raspberry Pi Pico/RP2040/RP2350* by Earle Philhower, or
   *Teensy*. The last two need the address that their makers give under *Additional boards manager URLs*.
2. Open `firmware/pyris_io/pyris_io.ino`, choose board and port, and press *Upload*. For an ESP32-S3 set *USB CDC On Boot* to *Enabled* before, and use its port called *USB*. Nothing has to be changed in the code.
3. After an update of pyRIS that needs another firmware, pyRIS says so and opens nothing until it is loaded.

## Wiring

- **A pin cannot drive a valve.** Put a transistor (a logic-level MOSFET with a diode across the valve) or a valve driver in between, with a supply of its own and a common ground.
- **4.7 kΩ from each output pin to ground.** Until pyRIS has set the board up, its pins are open, and the resistor holds the valve closed. A larger one is not enough for a Pico 2:
  the first versions of its chip leak at an open pin, and the maker asks for 8.2 kΩ or less (erratum RP2350-E9).
- **At most 3.3 V at an input,** except at an Arduino Uno or Mega (5 V). For a 5 V signal use a divider, such as 10 kΩ and 20 kΩ.

## Switch it on

1. `uv sync --extra behaviour-board-harp`, with the other extras of the setup: the board speaks the protocol of the [Harp](harp.md) devices.
2. In the window for a new setup choose *Microcontroller* for the valves, for the inputs, or for both, and enter its serial port, such as `COM5`. In a rig file: `hardware: {valves: microcontroller-valves,
   behaviour_board: microcontroller-inputs}` and `microcontroller: {port: COM5}`.
3. Everything else is in *Settings, Microcontroller*. New settings hold after a restart.

## Outputs

Enter a line such as `MCU/pin5` on the *Training* page, for water, an air puff, the cue or an event of your own. The board itself times each opening.

An output can go on and off while it is given, for a tone, a dimmed light or a train of pulses. Enter pin, rate and time under *Outputs that go on and off while they are given*: `5: 1000 Hz 50 %; 6: 20 Hz 5 ms`.

What keeps a valve from staying open:

- The board holds the longest opening that you allow for each line (up to 600 s) and refuses a longer one. *Pause after each opening* is kept by the board as well.
- Before each opening the board has to say back its length. Without that nothing is opened.
- If the board hears nothing from pyRIS for 3 s (*Without a word from pyRIS*, 0.5 to 60 s), it sets all outputs low by itself. It does the same when an output was not low in time. pyRIS then says so, and opens nothing until you start again.
- If its program stands still, a watchdog in the chip sets all outputs low (Arduino) or restarts it. After a restart no pin is an output until pyRIS sets it up again.
- One pin has one use. pyRIS refuses a second one.

## Inputs

| Trace | Value |
|---|---|
| the names that you enter: `Lick = 7; Beam = 8 pullup` | 5 while the pin is high, else 0. `pullup`: with the resistor of the chip to its supply, for a switch or an open collector to ground |
| *Analog 0* to *3* | what the converter gives, in counts: 0 to 1023 on an Arduino, else 0 to 4095 |
| *Encoder* | all counts together, four for each period of its signals |
| *Camera 0*, *1* | how many triggers the board has given to this camera |

`<recording>_inputs.csv` has each change of an input and each value: time from the start trigger in seconds, `board_s`, the time by the clock of the board, name and value.

**Two clocks:** `time_s` follows from when a value came through USB, so it can be some ms off. `board_s` is exact, but by the clock of the board. To bring both together exactly, connect the start trigger of the recording to an
input of the board as well.

**Camera triggers** come at an even rate, in each recording or all the time. In a recording they begin some ms after the start trigger: take the time of a frame from the file. The cameras for imaging stay at the board of the setup.

If the board had no room for a change of an input, or the cable is pulled, an error says so. pyRIS connects again once the board is back.
