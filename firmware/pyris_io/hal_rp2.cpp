// Raspberry Pi Pico (RP2040) and Pico 2 (RP2350), with the Arduino core of Earle Philhower
#if defined(ARDUINO_ARCH_RP2040)
#include <Arduino.h>
#include <hardware/timer.h>
#include <hardware/sync.h>
#include <hardware/watchdog.h>
#include "core.h"

#if defined(PICO_RP2350)
const uint8_t HAL_BOARD = 5;
#else
const uint8_t HAL_BOARD = 4;
#endif
const uint16_t HAL_SHORTEST_US = 10;
const uint32_t HAL_EDGES = 50000;
const uint16_t HAL_ANALOG_HZ = 1000;
const uint8_t HAL_ANALOG_BITS = 12;

static int number;

uint8_t hal_pin(uint16_t p) { return p <= 22 ? PIN_OUT | PIN_IN | PIN_ENCODER : 0; }  // GP0 to GP22; 26 to 28 are the analog inputs
void hal_output(uint8_t p) { gpio_init(p); gpio_put(p, false); gpio_set_dir(p, GPIO_OUT); }
void hal_release(uint8_t p) { gpio_put(p, false); pinMode(p, INPUT); }
void hal_input(uint8_t p, bool up) { pinMode(p, up ? INPUT_PULLUP : INPUT); }
void hal_write(uint8_t p, bool high) { gpio_put(p, high); }
bool hal_read(uint8_t p) { return gpio_get(p); }
uint16_t hal_analog(uint8_t k) { return k < 3 ? analogRead(A0 + k) : 0; }
void hal_encoder(uint8_t a, uint8_t b, bool on) {
  if (on) { attachInterrupt(a, core_encoder, CHANGE); attachInterrupt(b, core_encoder, CHANGE); }
  else { detachInterrupt(a); detachInterrupt(b); }
}
uint32_t hal_lock(void) { return save_and_disable_interrupts(); }
void hal_unlock(uint32_t before) { restore_interrupts(before); }
uint32_t hal_us(void) { return time_us_32(); }

static void rings(uint) { core_timer(); }
void hal_alarm(uint32_t at) {
  int32_t left = (int32_t)(at - time_us_32());
  while (hardware_alarm_set_target(number, make_timeout_time_us(left > 2 ? left : 2))) left = 2;  // true: missed
}

bool hal_linked(void) { return Serial.dtr(); }
int hal_get(void) { return Serial.available() ? Serial.read() : -1; }
uint16_t hal_room(void) { return Serial.availableForWrite(); }
void hal_put(const uint8_t *b, uint8_t n) { Serial.write(b, n); Serial.flush(); }
void hal_alive(void) { watchdog_update(); }
void hal_reset(void) { watchdog_reboot(0, 0, 0); for (;;) {} }

void hal_begin(void) {
  analogReadResolution(12);
  Serial.ignoreFlowControl(false);
  Serial.begin(1000000);
  number = hardware_alarm_claim_unused(true);
  hardware_alarm_set_callback(number, rings);
  watchdog_enable(1000, true);                   // a reset after 1 s in which the loop stood still
}
#endif
