// ESP32 (its serial converter) and ESP32-S3 (its own USB), through USB only. Wi-Fi and Bluetooth stay off: they would hold up the pulses.
#if defined(ARDUINO_ARCH_ESP32)
#include <Arduino.h>
#include <esp_task_wdt.h>
#include "core.h"

const uint16_t HAL_SHORTEST_US = 20;
const uint32_t HAL_EDGES = 20000;
const uint16_t HAL_ANALOG_HZ = 1000;
const uint8_t HAL_ANALOG_BITS = 12;

// Left out: pins that the chip reads or drives while it starts, those of its flash memory, and its serial port or USB
#if CONFIG_IDF_TARGET_ESP32
const uint8_t HAL_BOARD = 6;
static const uint8_t OUT_PINS[] = {4, 13, 16, 17, 18, 19, 21, 22, 23, 25, 26, 27, 32, 33};
static const uint8_t ANALOG_PINS[ANALOGS] = {36, 39, 34, 35};
#elif CONFIG_IDF_TARGET_ESP32S3
const uint8_t HAL_BOARD = 7;
static const uint8_t OUT_PINS[] = {8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 21, 38};   // 18 is high for 60 us when the power comes on
static const uint8_t ANALOG_PINS[ANALOGS] = {4, 5, 6, 7};
#else
#error "Only the ESP32 and the ESP32-S3"
#endif

static hw_timer_t *timer;
static portMUX_TYPE mux = portMUX_INITIALIZER_UNLOCKED;

uint8_t hal_pin(uint16_t p) {
  for (uint8_t o : OUT_PINS) if (o == p) return PIN_OUT | PIN_IN | PIN_ENCODER;
  return 0;
}
void hal_output(uint8_t p) { digitalWrite(p, LOW); pinMode(p, OUTPUT); digitalWrite(p, LOW); }
void hal_release(uint8_t p) { digitalWrite(p, LOW); pinMode(p, INPUT); }
void hal_input(uint8_t p, bool up) { pinMode(p, up ? INPUT_PULLUP : INPUT); }
void hal_write(uint8_t p, bool high) { digitalWrite(p, high); }
bool hal_read(uint8_t p) { return digitalRead(p); }
uint16_t hal_analog(uint8_t k) { return analogRead(ANALOG_PINS[k]); }
void hal_encoder(uint8_t a, uint8_t b, bool on) {
  if (on) { attachInterrupt(a, core_encoder, CHANGE); attachInterrupt(b, core_encoder, CHANGE); }
  else { detachInterrupt(a); detachInterrupt(b); }
}
uint32_t hal_lock(void) { portENTER_CRITICAL_SAFE(&mux); return 0; }   // the timer can ring on the other core
void hal_unlock(uint32_t) { portEXIT_CRITICAL_SAFE(&mux); }
uint32_t hal_us(void) { return (uint32_t)timerRead(timer); }

static void ARDUINO_ISR_ATTR rings(void) { core_timer(); }
void hal_alarm(uint32_t at) {
  uint64_t now = timerRead(timer);
  int32_t left = (int32_t)(at - (uint32_t)now);
  timerAlarm(timer, now + (left > 3 ? left : 3), false, 0);
}

#if ARDUINO_USB_CDC_ON_BOOT
bool hal_linked(void) { return (bool)Serial; }
#else
bool hal_linked(void) { return true; }           // not known here: silence stops it
#endif
int hal_get(void) { return Serial.read(); }
uint16_t hal_room(void) { return Serial.availableForWrite(); }
void hal_put(const uint8_t *b, uint8_t n) { Serial.write(b, n); }
void hal_alive(void) { esp_task_wdt_reset(); }
void hal_reset(void) { ESP.restart(); }

void hal_begin(void) {
  timer = timerBegin(1000000);
  timerAttachInterrupt(timer, rings);
#if !ARDUINO_USB_CDC_ON_BOOT
  Serial.setTxBufferSize(1024);
#endif
  Serial.begin(1000000);
  analogReadResolution(12);
  esp_task_wdt_config_t w = {.timeout_ms = 1000, .idle_core_mask = 0, .trigger_panic = true};  // a reset after 1 s in which the loop stood still
  if (esp_task_wdt_reconfigure(&w) != ESP_OK) esp_task_wdt_init(&w);
  esp_task_wdt_add(NULL);
}
#endif
