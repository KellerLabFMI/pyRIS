// Arduino Uno (ATmega328P) and Mega (ATmega2560). Timer 1 gives the alarm.
#if defined(__AVR_ATmega328P__) || defined(__AVR_ATmega2560__)
#include <Arduino.h>
#include <avr/wdt.h>
#include <util/atomic.h>
#include "core.h"

#if F_CPU != 16000000L
#error "Only boards with 16 MHz"
#endif

#if defined(__AVR_ATmega2560__)
const uint8_t HAL_BOARD = 2;
static bool encoder_pin(uint16_t p) { return p == 2 || p == 3 || (p >= 18 && p <= 21); }
static const uint8_t PINS = 54;
#else
const uint8_t HAL_BOARD = 1;
static bool encoder_pin(uint16_t p) { return p == 2 || p == 3; }
static const uint8_t PINS = 14;
#endif
const uint16_t HAL_SHORTEST_US = 200;
const uint32_t HAL_EDGES = 4000;
const uint16_t HAL_ANALOG_HZ = 100;
const uint8_t HAL_ANALOG_BITS = 10;

static volatile uint32_t alarm_at;

uint8_t hal_pin(uint16_t p) {          // 0 and 1 are the serial port. The LED at 13 blinks while the board starts: no output. The analog inputs stay inputs
  if (p < 2 || p >= PINS) return 0;
  return PIN_IN | (p == 13 ? 0 : PIN_OUT) | (encoder_pin(p) ? PIN_ENCODER : 0);
}
void hal_output(uint8_t p) { digitalWrite(p, LOW); pinMode(p, OUTPUT); }
void hal_release(uint8_t p) { digitalWrite(p, LOW); pinMode(p, INPUT); }
void hal_input(uint8_t p, bool up) { pinMode(p, up ? INPUT_PULLUP : INPUT); }
void hal_write(uint8_t p, bool high) { digitalWrite(p, high); }
bool hal_read(uint8_t p) { return digitalRead(p); }
uint16_t hal_analog(uint8_t k) { return analogRead(A0 + k); }
void hal_encoder(uint8_t a, uint8_t b, bool on) {
  if (on) { attachInterrupt(digitalPinToInterrupt(a), core_encoder, CHANGE); attachInterrupt(digitalPinToInterrupt(b), core_encoder, CHANGE); }
  else { detachInterrupt(digitalPinToInterrupt(a)); detachInterrupt(digitalPinToInterrupt(b)); }
}
uint32_t hal_lock(void) { uint8_t before = SREG; cli(); return before; }
void hal_unlock(uint32_t before) { SREG = before; }

uint32_t hal_us(void) { return micros(); }       // in steps of 4 us
static void aim(void) {                          // with the lock
  int32_t left = (int32_t)(alarm_at - micros());
  if (left > 30000) left = 30000;                // it looks again then
  if (left < 4) left = 4;
  TCCR1B = 0;
  TCNT1 = 0;
  OCR1A = (uint16_t)left * 2 - 1;
  TIFR1 = _BV(OCF1A);
  TIMSK1 = _BV(OCIE1A);
  TCCR1B = _BV(CS11);                            // 2 MHz
}
void hal_alarm(uint32_t at) {
  uint8_t before = SREG;
  cli();
  alarm_at = at;
  aim();
  SREG = before;
}
ISR(TIMER1_COMPA_vect) {
  TCCR1B = 0;
  TIMSK1 = 0;
  if ((int32_t)(alarm_at - micros()) > 3) aim();
  else core_timer();
}
// The main loop stands still: everything low. No reset, because the old boot loader of the Mega does not get out of one by the watchdog
ISR(WDT_vect) { core_all_low(STOOD_STILL); }

bool hal_linked(void) { return true; }           // not known here: opening the port restarts the board, and silence stops it
int hal_get(void) { return Serial.read(); }
uint16_t hal_room(void) { return Serial.availableForWrite(); }
void hal_put(const uint8_t *b, uint8_t n) { Serial.write(b, n); }
void hal_alive(void) { wdt_reset(); }
void hal_reset(void) {}                          // what matters, all outputs low, is done

void hal_begin(void) {
  MCUSR = 0;
  wdt_disable();
  Serial.begin(1000000);
  cli();
  TCCR1A = 0;
  TCCR1B = 0;
  TIMSK1 = 0;
  wdt_reset();
  WDTCSR = _BV(WDCE) | _BV(WDE);
  WDTCSR = _BV(WDIE) | WDTO_500MS;               // an interrupt, not a reset
  sei();
}
#endif
