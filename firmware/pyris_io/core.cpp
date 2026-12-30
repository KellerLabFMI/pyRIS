#include "core.h"
#include <string.h>

// ------------------------------------------------------------------ registers
enum { U8 = 1, U16 = 2, U32 = 4, S32 = 0x84, STAMPED = 0x10 };
enum { READ = 1, WRITE = 2, EVENT = 3, ERROR_ = 8 };
enum {
  R_WHO_AM_I = 0, R_FIRMWARE_H = 6, R_FIRMWARE_L = 7, R_SECOND = 8, R_MICRO = 9, R_OPERATION = 10, R_RESET = 11, R_NAME = 12, R_SERIAL = 13, R_CLOCK = 14,
  R_OFFSET = 15, R_UID = 16, R_TAG = 17, R_HEARTBEAT = 18, R_VERSION = 19,
  R_INTERFACE = 32,   // U16 r: PYRIS_INTERFACE
  R_ABILITIES = 33,   // U32 x 10 r: board, outputs, cameras, inputs, analog inputs, their bits, their highest rate, shortest us, longest us, changes per second
  R_SILENCE = 34,     // U16: without a message for so many ms everything stops
  R_STATE = 35,       // U8 r, event: why everything was stopped, 0: it was not
  R_RELEASE = 36,     // U8 w: everything low and forgotten; also the way out after a stop
  R_LINE = 40,        // U32 x 4 w: output, pin, longest us, pause us
  R_PATTERN = 41,     // U32 x 3 w: output, period us, high us; 0, 0: high all the time
  R_LENGTH = 42,      // U32 x 2 w: output, us
  R_SET = 43,         // U8 w: these outputs start now, each for its length
  R_CLEAR = 44,       // U8 w: these are low at once
  R_HIGH = 45,        // U8 r, event: outputs that are given now
  R_CAMERA = 50,      // U32 x 4 w: camera, pin, period us, high us
  R_RUN = 51,         // U8: cameras that run
  R_FRAME = 52,       // U32 x 2 event: camera, triggers so far
  R_INPUT = 60,       // U16 x 4 w: input, pin, 1: with the resistor of the chip to its supply, ms without a second change
  R_INPUTS = 61,      // U8 r, event
  R_ANALOG = 62,      // U16 x 2 w: inputs (bits), times per second
  R_ANALOGS = 63,     // U16 x 4 r, event
  R_ENCODER = 64,     // U16 x 3 w: pin A, pin B, times per second; 0: off
  R_COUNT = 65,       // S32 r, event
  R_LOST = 70,        // U16 r: events that found no room
};

#define LONGEST_US 600000000UL  // ten minutes: far from where the 32-bit time goes round
#define LATE_US 20000UL
#define HARP_HIGH 1
#define HARP_LOW 13

static const char NAME[] = "pyRIS-IO";

struct Line {
  uint8_t pin;
  bool there, given, high;
  uint32_t longest, pause, length;
  uint32_t period, width;        // 0: no pattern
  uint32_t next, until, begun;   // next change, end, begin of this period
  uint32_t ended;
  bool rests;                    // the pause after the last one is not over yet
  uint32_t count;
  bool closing;                  // of a camera: the pulse that runs is its last one
};
struct Input {
  uint8_t pin;
  bool there, waits;
  uint8_t quiet_ms;
  uint32_t changed;
};
struct Note { uint32_t at; uint32_t value; uint8_t what; uint8_t k; };

#if defined(__AVR__)              // power of 2
#define NOTES 16
#else
#define NOTES 128
#endif

static Line lines[ALL_LINES];
static Input inputs[INPUTS];
static uint8_t input_state;
static volatile uint8_t why;
static uint16_t silence_ms = 3000;
static uint32_t heard;
static bool active, heartbeat, muted, begun;
static uint8_t operation;

static Note notes[NOTES];        // written with the lock, read by the loop
static volatile uint8_t notes_in, notes_out;
static volatile uint16_t lost;

static uint8_t analog_mask;
static uint32_t analog_every, analog_next, encoder_every, encoder_next, second_next;
static uint8_t encoder_a, encoder_b;
static bool encoder_on;
static volatile int32_t encoder_count;
static volatile uint8_t encoder_was;

// ------------------------------------------------------------------ time
static uint32_t clock_last, clock_high;
static uint32_t second_offset;

static uint64_t now64(uint32_t now) {   // called more often than the 32 bits go round
  if (now < clock_last && clock_last - now > 0x80000000UL) clock_high++;
  clock_last = now;
  return ((uint64_t)clock_high << 32) | now;
}
static bool over(uint32_t now, uint32_t at) { return (int32_t)(now - at) >= 0; }

// ------------------------------------------------------------------ outputs. All of this with the lock
static uint8_t given_mask(void) {
  uint8_t m = 0;
  for (uint8_t k = 0; k < LINES; k++) if (lines[k].given) m |= 1 << k;
  return m;
}
static void note(uint8_t what, uint8_t k, uint32_t value, uint32_t at) {
  uint8_t in = notes_in, after = (in + 1) & (NOTES - 1);
  if (after == notes_out) { if (lost < 0xFFFF) lost = lost + 1; return; }
  notes[in].at = at; notes[in].value = value; notes[in].what = what; notes[in].k = k;
  notes_in = after;
}
static void end(Line &l, uint32_t now) {
  if (!l.there) return;
  hal_write(l.pin, false);
  l.high = l.closing = false;
  if (l.given) { l.given = false; l.ended = now; l.rests = true; }
}
static void rise(uint8_t k, Line &l, uint32_t at) {
  hal_write(l.pin, true);
  l.high = true;
  l.begun = at;
  l.count++;
  if (k >= LINES) note(R_FRAME, k - LINES, l.count, at);
}
// Everything that is due, and the next alarm
static void service(void) {
  uint32_t now = hal_us(), soonest = now + LONGEST_US;
  bool any = false, changed = false;
  for (uint8_t k = 0; k < ALL_LINES; k++) {
    Line &l = lines[k];
    if (!l.given) continue;
    bool ends = k < LINES;
    if (ends && over(now, l.until)) { end(l, now); changed = true; continue; }
    if (l.period && over(now, l.next)) {
      if (l.high) {
        if (l.closing) { end(l, now); continue; }
        hal_write(l.pin, false);
        l.high = false;
        l.next = l.begun + l.period;
      } else {
        uint32_t at = l.next;
        if (over(now, at + l.period)) at = now;  // it was held up for more than a period: no burst to catch up
        rise(k, l, at);
        l.next = at + l.width;
        if (over(now, l.next)) l.next = now + l.width;  // never shorter than asked for
      }
    }
    uint32_t next = l.period ? l.next : l.until;
    if (ends && (int32_t)(l.until - next) < 0) next = l.until;
    if ((int32_t)(next - soonest) < 0) soonest = next;
    any = true;
  }
  if (changed) note(R_HIGH, 0, given_mask(), now);
  if (any) hal_alarm(soonest);
}
static void start(uint8_t k, uint32_t now) {
  Line &l = lines[k];
  l.given = true;
  l.rests = false;
  l.until = now + l.length;
  rise(k, l, now);
  l.next = now + l.width;
}
void core_timer(void) {
  HAL_LOCK();
  service();
  HAL_UNLOCK();
}
static void low(uint16_t mask) {
  uint32_t now = hal_us();
  uint8_t before = given_mask();
  for (uint8_t k = 0; k < ALL_LINES; k++) if (mask >> k & 1) end(lines[k], now);
  if (given_mask() != before) note(R_HIGH, 0, given_mask(), now);
}
void core_all_low(uint8_t reason) {
  HAL_LOCK();
  low(0xFFFF);
  if (!why) { why = reason; note(R_STATE, 0, reason, hal_us()); }
  HAL_UNLOCK();
}
static void release_all(void) {
  if (encoder_on) hal_encoder(encoder_a, encoder_b, false);
  encoder_on = false;
  analog_mask = 0;
  HAL_LOCK();
  low(0xFFFF);
  for (uint8_t k = 0; k < ALL_LINES; k++) {
    if (lines[k].there) hal_release(lines[k].pin);
    memset(&lines[k], 0, sizeof(Line));
  }
  for (uint8_t k = 0; k < INPUTS; k++) {
    if (inputs[k].there) hal_release(inputs[k].pin);
    inputs[k].there = false;
  }
  input_state = 0;
  encoder_count = 0;
  lost = 0;
  why = OK_;
  HAL_UNLOCK();
}

// ------------------------------------------------------------------ set up
static bool taken(uint16_t pin, int8_t line, int8_t input) {
  for (uint8_t k = 0; k < ALL_LINES; k++) if (k != line && lines[k].there && lines[k].pin == pin) return true;
  for (uint8_t k = 0; k < INPUTS; k++) if (k != input && inputs[k].there && inputs[k].pin == pin) return true;
  return encoder_on && (encoder_a == pin || encoder_b == pin);
}
static bool pattern_fits(uint8_t k, uint32_t period, uint32_t width) {
  if (width < HAL_SHORTEST_US || period > LONGEST_US || width >= period || period - width < HAL_SHORTEST_US) return false;
  uint32_t edges = 2000000UL / period;
  for (uint8_t j = 0; j < ALL_LINES; j++) if (j != k && lines[j].there && lines[j].period) edges += 2000000UL / lines[j].period;
  return edges <= HAL_EDGES;
}
static bool set_line(uint8_t k, uint32_t pin, uint32_t longest, uint32_t pause) {
  if (why || pin > 255 || !(hal_pin(pin) & PIN_OUT) || taken(pin, k, -1) || lines[k].given) return false;
  if (longest < HAL_SHORTEST_US || longest > LONGEST_US || pause > LONGEST_US) return false;
  Line &l = lines[k];
  HAL_LOCK();
  if (l.there && l.pin != pin) hal_release(l.pin);
  memset(&l, 0, sizeof(Line));
  l.pin = pin; l.longest = longest; l.pause = pause; l.there = true;
  hal_output(l.pin);
  HAL_UNLOCK();
  return true;
}
static bool set_outputs(uint8_t mask) {   // all of them or none
  if (why) return false;
  bool can = true;
  HAL_LOCK();
  uint32_t now = hal_us();
  for (uint8_t k = 0; k < LINES; k++) {
    Line &l = lines[k];
    if (mask >> k & 1) can = can && l.there && !l.given && l.length && !(l.rests && !over(now, l.ended + l.pause));
  }
  if (can && mask) {
    for (uint8_t k = 0; k < LINES; k++) if (mask >> k & 1) start(k, now);
    note(R_HIGH, 0, given_mask(), now);
    service();
  }
  HAL_UNLOCK();
  return can;
}
static bool run_cameras(uint8_t mask) {
  if (mask >> CAMERAS || (why && mask)) return false;
  for (uint8_t k = 0; k < CAMERAS; k++) if ((mask >> k & 1) && !lines[LINES + k].there) return false;
  HAL_LOCK();
  uint32_t now = hal_us();
  for (uint8_t k = 0; k < CAMERAS; k++) {
    Line &l = lines[LINES + k];
    if (!(mask >> k & 1)) {
      if (l.given && l.high) l.closing = true;  // this trigger is counted already, and a camera may not see a shorter one
      else end(l, now);
      continue;
    }
    if (l.closing) end(l, now);
    if (!l.given) { l.count = 0; start(LINES + k, now); }
  }
  service();
  HAL_UNLOCK();
  return true;
}
static uint8_t running(void) {
  uint8_t m = 0;
  for (uint8_t k = 0; k < CAMERAS; k++) if (lines[LINES + k].given && !lines[LINES + k].closing) m |= 1 << k;
  return m;
}

void core_encoder(void) {
  static const int8_t STEP[16] = {0, -1, 1, 0, 1, 0, 0, -1, -1, 0, 0, 1, 0, 1, -1, 0};  // a change of both at once counts nothing
  HAL_LOCK();
  uint8_t now = hal_read(encoder_a) << 1 | hal_read(encoder_b);
  encoder_count = encoder_count + STEP[encoder_was << 2 | now];
  encoder_was = now;
  HAL_UNLOCK();
}
static int32_t counted(void) {
  HAL_LOCK();
  int32_t n = encoder_count;
  HAL_UNLOCK();
  return n;
}

// ------------------------------------------------------------------ messages
static void send(uint8_t type, uint8_t address, uint8_t kind, const void *payload, uint8_t n, uint32_t at) {
  uint8_t f[12 + 40];
  uint64_t us = now64(hal_us());
  us -= (uint32_t)((uint32_t)us - at);
  uint32_t s = (uint32_t)(us / 1000000UL) + second_offset;
  uint16_t part = (uint16_t)((uint32_t)(us % 1000000UL) / 32);
  f[0] = type; f[1] = n + 10; f[2] = address; f[3] = 255; f[4] = kind | STAMPED;
  memcpy(f + 5, &s, 4);
  memcpy(f + 9, &part, 2);
  if (n) memcpy(f + 11, payload, n);
  uint8_t sum = 0;
  for (uint16_t i = 0; i < n + 11; i++) sum += f[i];
  f[n + 11] = sum;
  hal_put(f, n + 12);
}

// Kind and number of values of a register, for a check of each message. 0: there is none
static uint8_t shape(uint8_t a, uint8_t *n) {
  *n = 1;
  switch (a) {
    case R_WHO_AM_I: case R_MICRO: case R_SERIAL: case R_HEARTBEAT: case R_INTERFACE: case R_SILENCE: case R_LOST: return U16;
    case 1: case 2: case 3: case 4: case 5: case R_FIRMWARE_H: case R_FIRMWARE_L: case R_OPERATION: case R_RESET: case R_CLOCK: case R_OFFSET: case R_STATE: case R_RELEASE:
    case R_SET: case R_CLEAR: case R_HIGH: case R_RUN: case R_INPUTS: return U8;
    case R_SECOND: return U32;
    case R_NAME: *n = 25; return U8;
    case R_UID: *n = 16; return U8;
    case R_TAG: *n = 8; return U8;
    case R_VERSION: *n = 32; return U8;
    case R_ABILITIES: *n = 10; return U32;
    case R_LINE: case R_CAMERA: *n = 4; return U32;
    case R_PATTERN: *n = 3; return U32;
    case R_LENGTH: case R_FRAME: *n = 2; return U32;
    case R_INPUT: case R_ANALOGS: *n = 4; return U16;
    case R_ANALOG: *n = 2; return U16;
    case R_ENCODER: *n = 3; return U16;
    case R_COUNT: return S32;
  }
  return 0;
}

static void read_analogs(uint16_t *v) { for (uint8_t k = 0; k < ANALOGS; k++) v[k] = analog_mask >> k & 1 ? hal_analog(k) : 0; }

static void value_of(uint8_t a, uint8_t *p) {   // p is zero before, 40 bytes
  uint16_t w = 0;
  uint32_t d = 0;
  switch (a) {
    case 4: p[0] = HARP_HIGH; return;
    case 5: p[0] = HARP_LOW; return;
    case R_FIRMWARE_H: p[0] = FIRMWARE_HIGH; return;
    case R_FIRMWARE_L: p[0] = FIRMWARE_LOW; return;
    case R_SECOND: d = (uint32_t)(now64(hal_us()) / 1000000UL) + second_offset; memcpy(p, &d, 4); return;
    case R_MICRO: w = (uint16_t)((uint32_t)(now64(hal_us()) % 1000000UL) / 32); memcpy(p, &w, 2); return;
    case R_OPERATION: p[0] = operation; return;
    case R_NAME: memcpy(p, NAME, sizeof NAME); return;
    case R_VERSION: p[0] = HARP_HIGH; p[1] = HARP_LOW; p[3] = FIRMWARE_HIGH; p[4] = FIRMWARE_LOW; return;
    case R_INTERFACE: w = PYRIS_INTERFACE; memcpy(p, &w, 2); return;
    case R_ABILITIES: {
      uint32_t v[10] = {HAL_BOARD, LINES, CAMERAS, INPUTS, ANALOGS, HAL_ANALOG_BITS, HAL_ANALOG_HZ, HAL_SHORTEST_US, LONGEST_US, HAL_EDGES};
      memcpy(p, v, sizeof v);
      return;
    }
    case R_SILENCE: memcpy(p, &silence_ms, 2); return;
    case R_STATE: p[0] = why; return;
    case R_HIGH: { HAL_LOCK(); p[0] = given_mask(); HAL_UNLOCK(); return; }
    case R_RUN: p[0] = running(); return;
    case R_INPUTS: p[0] = input_state; return;
    case R_ANALOGS: read_analogs((uint16_t *)p); return;
    case R_COUNT: { int32_t n = counted(); memcpy(p, &n, 4); return; }
    case R_LOST: { HAL_LOCK(); w = lost; HAL_UNLOCK(); memcpy(p, &w, 2); return; }
  }
}

static bool write_to(uint8_t a, const uint8_t *p) {   // false: refused, nothing was changed
  uint32_t d[4];
  uint16_t w[4];
  memcpy(d, p, sizeof d);
  memcpy(w, p, sizeof w);
  switch (a) {
    case R_SECOND: second_offset = d[0] - (uint32_t)(now64(hal_us()) / 1000000UL); return true;
    case R_OPERATION:
      operation = p[0] & 0x77;   // the dump of all registers is not there
      active = (p[0] & 3) == 1; heartbeat = p[0] & 4; second_next = hal_us(); muted = p[0] & 16;
      return true;
    case R_RESET: if (p[0] & 1) { core_all_low(CLOSED); hal_reset(); } return true;
    case R_NAME: case R_SERIAL: case R_CLOCK: case R_TAG: case R_OFFSET: case R_MICRO: return true;  // not kept: the answer says what is there
    case R_SILENCE: if (w[0] < 200 || w[0] > 60000) return false; silence_ms = w[0]; return true;
    case R_RELEASE: release_all(); return true;
    case R_LINE: return d[0] < LINES && set_line(d[0], d[1], d[2], d[3]);
    case R_PATTERN: {
      if (d[0] >= LINES || !lines[d[0]].there || lines[d[0]].given) return false;
      if ((d[1] || d[2]) && !pattern_fits(d[0], d[1], d[2])) return false;
      lines[d[0]].period = d[1]; lines[d[0]].width = d[2];
      return true;
    }
    case R_LENGTH: {
      if (d[0] >= LINES) return false;
      Line &l = lines[d[0]];
      if (!l.there || l.given || d[1] < HAL_SHORTEST_US || d[1] > l.longest) return false;
      l.length = d[1];
      return true;
    }
    case R_SET: return set_outputs(p[0]);
    case R_CLEAR: { HAL_LOCK(); low(p[0]); HAL_UNLOCK(); return true; }
    case R_CAMERA: {
      if (d[0] >= CAMERAS) return false;
      uint8_t k = LINES + d[0];
      if (lines[k].given || !pattern_fits(k, d[2], d[3]) || !set_line(k, d[1], LONGEST_US, 0)) return false;
      lines[k].period = d[2]; lines[k].width = d[3];
      return true;
    }
    case R_RUN: return run_cameras(p[0]);
    case R_INPUT: {
      if (w[0] >= INPUTS || !(hal_pin(w[1]) & PIN_IN) || taken(w[1], -1, w[0]) || w[2] > 1 || w[3] > 255) return false;
      Input &i = inputs[w[0]];
      if (i.there) hal_release(i.pin);
      i.pin = w[1]; i.quiet_ms = w[3]; i.waits = false;
      hal_input(i.pin, w[2]);
      i.there = true;
      if (hal_read(i.pin)) input_state |= 1 << w[0]; else input_state &= ~(1 << w[0]);
      return true;
    }
    case R_ANALOG:
      if (w[0] >> ANALOGS || (w[0] && (!w[1] || w[1] > HAL_ANALOG_HZ))) return false;
      analog_mask = w[0];
      if (w[0]) { analog_every = 1000000UL / w[1]; analog_next = hal_us(); }
      return true;
    case R_ENCODER: {
      if (encoder_on) { hal_encoder(encoder_a, encoder_b, false); encoder_on = false; }
      if (!w[2]) return true;
      if (w[2] > 1000 || w[0] == w[1] || !(hal_pin(w[0]) & PIN_ENCODER) || !(hal_pin(w[1]) & PIN_ENCODER) || taken(w[0], -1, -1) || taken(w[1], -1, -1)) return false;
      encoder_a = w[0]; encoder_b = w[1];
      hal_input(encoder_a, true); hal_input(encoder_b, true);
      encoder_was = hal_read(encoder_a) << 1 | hal_read(encoder_b);
      encoder_count = 0;
      encoder_every = 1000000UL / w[2]; encoder_next = hal_us();
      encoder_on = true;
      hal_encoder(encoder_a, encoder_b, true);
      return true;
    }
  }
  return false;
}

static bool says_what_was_written(uint8_t a) { return a >= 32 && a != R_RUN && a != R_SILENCE; }

static void answer(const uint8_t *f) {
  uint8_t type = f[0], a = f[2], n, p[40];
  uint8_t kind = shape(a, &n), bytes = n * (kind & 15);
  bool good = kind && (type == READ || type == WRITE);
  memset(p, 0, sizeof p);
  if (good && type == WRITE) {
    good = (f[4] & ~STAMPED) == kind;
    uint8_t before = 3 + (f[4] & STAMPED ? 6 : 0);
    good = good && f[1] == before + bytes + 1;
    if (good) {
      memcpy(p, f + 2 + before, bytes);
      good = write_to(a, p);
      if (good && !says_what_was_written(a)) { memset(p, 0, sizeof p); value_of(a, p); }
    }
  } else if (good) value_of(a, p);
  if (!muted || !good) send(good ? type : (uint8_t)(type | ERROR_), a, kind ? kind : (uint8_t)U8, p, kind ? bytes : 0, hal_us());
}

static uint8_t frame[2 + 10 + 32 + 1];
static uint8_t have;
static uint32_t byte_at;

static void drop_one(void) { have--; memmove(frame, frame + 1, have); }

// One message at most, so that the other work of the loop never waits for long
static void listen(void) {
  uint32_t now = hal_us();
  if (have && (int32_t)(now - byte_at) > 50000L) have = 0;  // the rest never came
  for (;;) {
    while (have) {   // what cannot be the begin of a message
      uint8_t t = frame[0];
      if ((t != READ && t != WRITE) || (have > 1 && (frame[1] < 4 || frame[1] > sizeof frame - 2))) drop_one();
      else break;
    }
    if (have > 1 && have >= frame[1] + 2) {
      uint8_t n = frame[1] + 2, sum = 0;
      for (uint8_t i = 0; i + 1 < n; i++) sum += frame[i];
      if (sum != frame[n - 1]) { drop_one(); continue; }
      heard = hal_us();
      begun = true;
      answer(frame);
      have -= n;
      memmove(frame, frame + n, have);
      return;
    }
    int c = hal_get();
    if (c < 0) return;
    byte_at = now;
    frame[have++] = c;
  }
}

static void tell(void) {   // one event at most
  if (notes_out == notes_in) return;
  Note n = notes[notes_out];
  notes_out = (notes_out + 1) & (NOTES - 1);
  if (!active) return;
  if (n.what == R_FRAME) { uint32_t v[2] = {n.k, n.value}; send(EVENT, R_FRAME, U32, v, 8, n.at); }
  else { uint8_t v = n.value; send(EVENT, n.what, U8, &v, 1, n.at); }
}

static void look_at_inputs(void) {   // looked at, not by interrupts: an input that is not connected cannot hold up the outputs
  uint32_t now = hal_us();
  uint8_t state = input_state;
  for (uint8_t k = 0; k < INPUTS; k++) {
    Input &i = inputs[k];
    if (!i.there) continue;
    if (i.waits) { if ((int32_t)(now - i.changed) < (int32_t)(i.quiet_ms * 1000UL)) continue; i.waits = false; }
    bool high = hal_read(i.pin);
    if (high != (state >> k & 1)) { state ^= 1 << k; i.changed = now; i.waits = i.quiet_ms > 0; }
  }
  if (state != input_state) {
    input_state = state;
    HAL_LOCK();
    note(R_INPUTS, 0, state, now);
    HAL_UNLOCK();
  }
}

static bool due(uint32_t *next, uint32_t every) {
  uint32_t now = hal_us();
  if (!over(now, *next)) return false;
  *next += every;
  if (over(now, *next)) *next = now + every;
  return true;
}
static void tell_values(void) {   // the newest ones; without room they are left out, the next ones follow
  if (!active) return;
  if (analog_mask && due(&analog_next, analog_every)) {
    uint16_t v[ANALOGS];
    uint32_t at = hal_us();
    read_analogs(v);
    if (hal_room() >= 12 + sizeof v) send(EVENT, R_ANALOGS, U16, v, sizeof v, at);
  }
  if (encoder_on && due(&encoder_next, encoder_every)) {
    int32_t n = counted();
    if (hal_room() >= 16) send(EVENT, R_COUNT, S32, &n, 4, hal_us());
  }
  if (heartbeat && due(&second_next, 1000000UL) && hal_room() >= 14) { uint16_t v = 0; send(EVENT, R_HEARTBEAT, U16, &v, 2, hal_us()); }
}

static void look_after_outputs(void) {
  bool late = false;
  HAL_LOCK();
  uint32_t now = hal_us();
  for (uint8_t k = 0; k < LINES; k++) {
    Line &l = lines[k];
    if (l.given && over(now, l.until + LATE_US)) late = true;
    if (l.rests && over(now, l.ended + l.pause)) l.rests = false;  // before the time goes round
  }
  HAL_UNLOCK();
  if (late) core_all_low(LATE);
  if (!begun) return;
  if (!hal_linked()) { core_all_low(CLOSED); begun = active = false; operation = 0; }
  else if ((int32_t)(hal_us() - heard) > (int32_t)(silence_ms * 1000UL)) { core_all_low(SILENT); begun = false; }
}

void core_setup(void) {
  heard = hal_us();
}
void core_loop(void) {
  look_after_outputs();
  look_at_inputs();
  if (hal_room() >= 52) listen();
  if (hal_room() >= 20) tell();
  tell_values();
  hal_alive();
}
