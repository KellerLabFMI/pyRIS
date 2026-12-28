// The firmware on a computer, for tests/test_microcontroller.py: pins, clock and serial port are variables that the test sets and reads.
#include "../../firmware/pyris_io/core.h"
#include <string.h>

#if defined(_WIN32)
#define API extern "C" __declspec(dllexport)
#else
#define API extern "C"
#endif

const uint8_t HAL_BOARD = 0;
const uint16_t HAL_SHORTEST_US = 10;
const uint32_t HAL_EDGES = 100000;
const uint16_t HAL_ANALOG_HZ = 1000;
const uint8_t HAL_ANALOG_BITS = 12;

static const int PINS = 32;
static uint32_t now_us, alarm_at;
static bool alarm_on, timer_dead, linked = true, encoder_on;
static bool high[PINS], outside[PINS];
static uint8_t mode[PINS];                       // 0: input without a resistor, 1: output, 2: input, 3: input with a resistor
static uint8_t in[4096], out[65536];
static int in_from, in_to, out_n, room = 512, resets, encoder_a, encoder_b;
struct Edge { uint32_t at; int32_t pin; int32_t high; };
static Edge edges[65536];
static int edges_n;

uint8_t hal_pin(uint16_t p) { return p < 2 || p >= PINS ? 0 : PIN_IN | PIN_ENCODER | (p == 13 ? 0 : PIN_OUT); }
void hal_write(uint8_t p, bool h) {
  if (high[p] != h && edges_n < 65536) edges[edges_n++] = {now_us, p, h};
  high[p] = h;
}
void hal_output(uint8_t p) { hal_write(p, false); mode[p] = 1; }
void hal_release(uint8_t p) { hal_write(p, false); mode[p] = 0; }
void hal_input(uint8_t p, bool up) { mode[p] = up ? 3 : 2; }
bool hal_read(uint8_t p) { return outside[p]; }
uint16_t hal_analog(uint8_t k) { return 1000 * (k + 1); }
void hal_encoder(uint8_t a, uint8_t b, bool on) { encoder_a = a; encoder_b = b; encoder_on = on; }
uint32_t hal_lock(void) { return 0; }
void hal_unlock(uint32_t) {}
uint32_t hal_us(void) { return now_us; }
void hal_alarm(uint32_t at) { alarm_at = at; alarm_on = true; }
bool hal_linked(void) { return linked; }
int hal_get(void) { return in_from < in_to ? in[in_from++] : -1; }
uint16_t hal_room(void) { return room; }
void hal_put(const uint8_t *b, uint8_t n) { if (out_n + n <= (int)sizeof out) { memcpy(out + out_n, b, n); out_n += n; } }
void hal_alive(void) {}
void hal_reset(void) { resets++; }

API void host_begin(uint32_t at) { now_us = at; core_setup(); }
API void host_run(uint32_t us, uint32_t step) {  // the time goes on, one round of the loop at each step
  for (uint32_t t = 0; t < us; t += step) {
    uint32_t end = now_us + step;
    while (alarm_on && !timer_dead && (int32_t)(end - alarm_at) >= 0) {
      alarm_on = false;
      if ((int32_t)(alarm_at - now_us) > 0) now_us = alarm_at;
      core_timer();
    }
    now_us = end;
    core_loop();
  }
}
API int host_feed(const uint8_t *b, int n) {
  if (in_from == in_to) in_from = in_to = 0;
  if (in_to + n > (int)sizeof in) return 0;
  memcpy(in + in_to, b, n);
  in_to += n;
  return 1;
}
API int host_take(uint8_t *b, int most) { int n = out_n < most ? out_n : most; memcpy(b, out, n); memmove(out, out + n, out_n - n); out_n -= n; return n; }
API int host_high(int p) { return high[p]; }
API int host_mode(int p) { return mode[p]; }
API void host_outside(int p, int h) { outside[p] = h; if (encoder_on && (p == encoder_a || p == encoder_b)) core_encoder(); }
API void host_linked(int l) { linked = l; }
API void host_timer_dead(int d) { timer_dead = d; }
API void host_room(int r) { room = r; }
API int host_resets(void) { return resets; }
API int host_edges(Edge *e, int most) { int n = edges_n < most ? edges_n : most; memcpy(e, edges, n * sizeof(Edge)); edges_n = 0; return n; }
