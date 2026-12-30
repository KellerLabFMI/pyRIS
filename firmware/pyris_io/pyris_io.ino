// Firmware of pyRIS for Arduino Uno and Mega, Teensy 4.0 and 4.1, Raspberry Pi Pico and Pico 2, ESP32 and ESP32-S3.
// How to load it, and which pins: docs/microcontrollers.md. Nothing has to be changed here: pyRIS tells the pins.
#include <Arduino.h>
#include "core.h"

void hal_begin(void);

void setup() {
  hal_begin();
  core_setup();
}
void loop() { core_loop(); }
