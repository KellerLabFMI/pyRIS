// Teensy 4.0 and 4.1
#if defined(__IMXRT1062__)
#include <Arduino.h>
#include "core.h"

const uint8_t HAL_BOARD = 3;
const uint16_t HAL_SHORTEST_US = 10;
const uint32_t HAL_EDGES = 100000;
const uint16_t HAL_ANALOG_HZ = 1000;
const uint8_t HAL_ANALOG_BITS = 12;

static IntervalTimer timer;

uint8_t hal_pin(uint16_t p) {   // 13 has the LED; 14 to 17 are the analog inputs
  if (p >= 14 && p <= 17) return 0;
#if defined(ARDUINO_TEENSY41)
  if (p > 41) return 0;
#else
  if (p > 23) return 0;
#endif
  return PIN_IN | PIN_ENCODER | (p == 13 ? 0 : PIN_OUT);
}
void hal_output(uint8_t p) { digitalWrite(p, LOW); pinMode(p, OUTPUT); digitalWrite(p, LOW); }
void hal_release(uint8_t p) { digitalWrite(p, LOW); pinMode(p, INPUT); }
void hal_input(uint8_t p, bool up) { pinMode(p, up ? INPUT_PULLUP : INPUT); }
void hal_write(uint8_t p, bool high) { digitalWrite(p, high); }
bool hal_read(uint8_t p) { return digitalRead(p); }
uint16_t hal_analog(uint8_t k) { return analogRead(A0 + k); }
void hal_encoder(uint8_t a, uint8_t b, bool on) {
  if (on) { attachInterrupt(a, core_encoder, CHANGE); attachInterrupt(b, core_encoder, CHANGE); }
  else { detachInterrupt(a); detachInterrupt(b); }
}
uint32_t hal_lock(void) { uint32_t before; __asm__ volatile("mrs %0, primask" : "=r"(before)); __disable_irq(); return before; }
void hal_unlock(uint32_t before) { if (!before) __enable_irq(); }
uint32_t hal_us(void) { return micros(); }

static void rings(void) { timer.end(); core_timer(); }
void hal_alarm(uint32_t at) {
  int32_t left = (int32_t)(at - micros());
  if (left < 1) left = 1;
  if (left > 1000000) left = 1000000;            // it looks again then
  timer.end();
  timer.begin(rings, (uint32_t)left);
}

bool hal_linked(void) { return usb_configuration && Serial.dtr(); }
int hal_get(void) { return Serial.read(); }
uint16_t hal_room(void) { return Serial.availableForWrite(); }
void hal_put(const uint8_t *b, uint8_t n) { Serial.write(b, n); Serial.send_now(); }
void hal_alive(void) { WDOG1_WSR = 0x5555; WDOG1_WSR = 0xAAAA; }
void hal_reset(void) { SCB_AIRCR = 0x05FA0004; for (;;) {} }

void hal_begin(void) {
  analogReadResolution(12);
  Serial.begin(1000000);
  CCM_CCGR3 |= CCM_CCGR3_WDOG1(3);
  WDOG1_WMCR = 0;                                // no power down by it
  WDOG1_WCR = WDOG_WCR_SRS | WDOG_WCR_WT(1);     // a reset after 1 s in which the loop stood still
  WDOG1_WCR |= WDOG_WCR_WDE;
}
#endif
