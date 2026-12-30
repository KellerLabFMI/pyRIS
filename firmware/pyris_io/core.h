// The board side of pyRIS for microcontrollers: what is the same on every chip.
//
// It speaks the 8-bit Harp protocol (harp-tech.org) and gives pulses that are timed here, never by the computer. Registers: see core.cpp and docs/microcontrollers.md.
//
// Safety, in this order:
//   - An output goes high only for a length that was sent before, and never for longer than the limit that belongs to it.
//   - The timer interrupt ends each pulse. The main loop looks as well: an output that is still high after its end is set low and everything stops.
//   - Without a message from pyRIS for the agreed time, or when the port is closed, all outputs go low and stay low until they are set up again.
//   - After power on, a reset or a fault no output is set up: the pins are inputs. A resistor to ground at each output keeps the valve closed then.

#pragma once
#include <stdint.h>
#include <stddef.h>

#define PYRIS_INTERFACE 1   // of the registers from 32 on. pyRIS refuses another one
#define FIRMWARE_HIGH 0
#define FIRMWARE_LOW 1

#define LINES 8             // outputs for pulses
#define CAMERAS 2           // outputs that repeat until they are stopped
#define ALL_LINES (LINES + CAMERAS)
#define INPUTS 8
#define ANALOGS 4

// ---- what each chip provides (hal_*.h)
#define PIN_OUT 1           // may be an output
#define PIN_IN 2            // may be an input
#define PIN_ENCODER 4       // sees each change by an interrupt

extern const uint8_t HAL_BOARD;            // 0 test, 1 Uno, 2 Mega, 3 Teensy 4, 4 RP2040, 5 RP2350, 6 ESP32, 7 ESP32-S3
extern const uint16_t HAL_SHORTEST_US;     // shortest pulse, and shortest pause within a pattern
extern const uint32_t HAL_EDGES;           // changes of all patterns together, per second
extern const uint16_t HAL_ANALOG_HZ;       // highest rate of the analog inputs
extern const uint8_t HAL_ANALOG_BITS;

uint8_t hal_pin(uint16_t pin);             // PIN_OUT | PIN_IN | PIN_ENCODER
void hal_output(uint8_t pin);              // low, then an output
void hal_release(uint8_t pin);             // an input without a resistor
void hal_input(uint8_t pin, bool pullup);
void hal_write(uint8_t pin, bool high);
bool hal_read(uint8_t pin);
uint16_t hal_analog(uint8_t k);
void hal_encoder(uint8_t a, uint8_t b, bool on);  // calls core_encoder at each change of a or b
uint32_t hal_us(void);                     // goes round after 2^32 us
void hal_alarm(uint32_t at);               // calls core_timer at this time or a little earlier; at once if it is over
bool hal_linked(void);                     // false: the computer has closed the port. True where the chip cannot know
int hal_get(void);                         // next byte or -1
uint16_t hal_room(void);                   // bytes that can be sent without waiting
void hal_put(const uint8_t *bytes, uint8_t n);
void hal_alive(void);                      // for the watchdog of the chip
void hal_reset(void);

#ifndef HAL_LOCK                           // no interrupt between the two
#define HAL_LOCK() uint32_t hal_locked = hal_lock()
#define HAL_UNLOCK() hal_unlock(hal_locked)
uint32_t hal_lock(void);
void hal_unlock(uint32_t before);
#endif

// ---- what the chip calls
enum { OK_ = 0, SILENT = 1, CLOSED = 2, LATE = 3, STOOD_STILL = 4 };  // why all outputs were set low

void core_setup(void);
void core_loop(void);
void core_timer(void);
void core_encoder(void);
void core_all_low(uint8_t why);
