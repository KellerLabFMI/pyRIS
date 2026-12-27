"""UCLA Miniscope (V3, V4, V4 with two LEDs, MiniLFOV) on a Miniscope DAQ (USB), as a camera that runs at its own rate. Not yet tried with a real one.

Images: 8 bits per pixel, which the DAQ sends as the brightness of a YUY2 video. They are taken as they are. Windows would turn them into colours and back, which
changes the values, so the raw bytes are asked for (Media Foundation). `cameras.0.read_with: directshow` reads them the way the makers' program does it, with that change.

Only on Windows: Linux keeps what it once read from a USB camera's settings, so that frame numbers and head orientation would stand still.

One thread has the connection for as long as the program runs, also between recordings, because the DAQ passes on commands only while frames come. The light is on only
while images are wanted. The thread only keeps references to frames; nothing waits for it, and it waits for nothing but the DAQ.

If the connection breaks (the cable of a moving animal), it is opened again and everything is set as before. The recording goes on; how many frames are missing in
between is computed from the time.

What the light, the gain, the focus and the frame rate need to be sent is in devices/miniscope-*.yaml, under `scope`."""

from __future__ import annotations

import os
import queue
import sys
import threading
import time
from collections import deque

import numpy as np

from ...engine.camera import Camera
from ...engine.device import Wire
from ...engine.miniscope import protocol

SKIP = 4  # frames after a command until it surely shows in the image: the DAQ passes it on after the next one
WAIT_WORD_S = 0.0002  # between two words of a packet: the DAQ is slow in taking them (at least 0.1 ms)
RATE_WAIT_S = 0.5  # the makers' program gives the link this long after its mode was set
PAUSE_AFTER, PAUSE_S = 4, 0.01  # packets in one go, and the pause then: the connection can break if many come at once (seen by the authors of pomidaq)
STILL = 10  # frames with the same number: then the number cannot be read
SILENT_S = 5.0  # without any orientation of the head until it is told
BROKEN_S = 1.0  # without a frame, on top of three frame periods
RATE_AFTER_S = 5.0  # images of this time are counted to see whether the frame rate is the one that was set
RATE_OFF = 0.05  # told if it is off by more than this part
AGAIN_S = (1.0, 2.0, 5.0)  # waits before the next tries to connect; then always the last one


class _Lost(Exception):
    pass


class MiniscopeCamera(Camera):
    driver, title = "miniscope", "Miniscope on a Miniscope DAQ (USB)"
    wiring = (Wire("cameras.*.usb_path", "Which one, if several Miniscope DAQs are connected (part of its path in the Device Manager)", "text", needed=False),)
    note = ("The Miniscope DAQ must have its present firmware (the makers' program says which one it has). Close that program: only one can use the DAQ.")
    name = "Miniscope"

    def __init__(self, cfg: dict, index: int, trigger_queue=None, static_state=None):
        super().__init__(cfg, index)
        self.scope = dict(self.cam_cfg.get("scope") or {})
        self.settings = {"led_percent": 0.0, "gain": next(iter(self.scope.get("gains") or {"": 0})), "focus": 0.0}
        if self.scope.get("led2"):
            self.settings["led2_percent"] = 0.0
        self.fps = min(map(float, self.scope.get("rates") or (20,)), key=lambda r: abs(r - 20))  # until configure()
        self.values = None
        self.frames: queue.Queue = queue.Queue(maxsize=int(cfg["sensor"]["fifo_frames"]))
        self._news: deque = deque(maxlen=50)
        self._commands: deque = deque()  # packets, or ("record", on)
        self._changed = threading.Lock()  # of what is asked for: settings, delivering, commands
        self._sent = threading.Event()  # nothing waits to be sent
        self._ready, self._over = threading.Event(), threading.Event()
        self._problem = ""
        self._delivers = False
        self._skip = 0
        self._still = 0  # frames in a row with the same number
        self._last_number = None
        self._numbers: deque = deque(maxlen=9)  # of the DAQ, of frames that are not delivered
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------ what the camera process calls
    def open(self) -> dict:
        if not self.scope:
            raise RuntimeError("no commands are defined for it: choose one of the miniscopes in devices/ (hardware.camera)")
        self._thread = threading.Thread(target=self._run, name="miniscope", daemon=True)
        self._thread.start()
        self._ready.wait(40)
        if self._problem or not self._ready.is_set():
            self._over.set()
            raise RuntimeError(self._problem or "the DAQ does not answer")
        return {"model": self.name, "sensor": (self.sensor_width, self.sensor_height), "line_time_s": 0, "serial": 0}

    def adjust(self, settings: dict) -> None:
        """led_percent, led2_percent, gain, focus: at once, also while frames come."""
        new = {**self.settings, **{k: v for k, v in settings.items() if k in self.settings}}
        packets = {"led_percent": self._light, "led2_percent": self._light2, "gain": self._gain, "focus": self._focus}
        out = [(k, packets[k](new[k])) for k in new if new[k] != self.settings[k]]  # raises before anything is changed
        with self._changed:
            self.settings = new
            for k, sent in out:
                if k not in ("led_percent", "led2_percent") or self._delivers:
                    self._send(sent)

    def configure(self, roi, binning, exposure_s, mode, fps=20.0) -> None:
        if mode != "internal":
            raise RuntimeError("the miniscope starts its frames itself: board.frames_started_by has to be camera")
        if [int(v) for v in roi] != [0, 0, self.sensor_width, self.sensor_height] or int(binning) != 1:
            raise RuntimeError("the miniscope gives only whole images, without binning")
        packet = self._rate(fps)
        self.roi, self.binning, self.exposure_s, self.mode = [int(v) for v in roi], 1, float(exposure_s), mode
        with self._changed:
            self.fps = float(fps)
            self._send(packet)
        self.period_s = 1 / self.fps

    def start(self) -> None:
        while not self.frames.empty():
            self.frames.get_nowait()
        with self._changed:
            self._send(self._lights())
            self._numbers.clear()
            self._count, self._last_at, self._t0, self._rate_seen = 0, None, None, False
            self._sound_at, self._silent = None, False  # when the last orientation came that can be right; whether it was told that none comes
            self._delivers, self._skip = True, SKIP

    def read(self, timeout_s=0.5):
        try:
            frame, counter, self.values = self.frames.get(timeout=timeout_s)
        except queue.Empty:
            if self._over.is_set():
                raise RuntimeError(self._problem or "the connection to the miniscope has ended") from None
            return None
        self.frame_time_s = self.values["time_s"]
        return frame.astype(np.uint16), counter

    def stop(self) -> None:
        with self._changed:
            if not self._delivers:
                return
            self._delivers = False
            self._dark()
        if not self._sent.wait(1.0 + 3 / self.fps):
            self._news.append("The light of the miniscope could not be switched off: the connection is broken. Unplug it.")

    def close(self) -> None:
        self.stop()
        self._over.set()
        if self._thread is not None:
            self._thread.join(12)  # a DAQ that sends nothing is given up after 10 s by Windows

    def backlog(self) -> int:
        return self.frames.qsize()

    def news(self) -> list[str]:
        out = []
        while self._news:
            out.append(self._news.popleft())
        return out

    # ------------------------------------------------------------------ packets
    def _light(self, percent) -> list:
        n = protocol.scaled(percent, (0, 100), self.scope["led_off_full"])
        return [protocol.fill(p, n) for p in self.scope["led"]]

    def _light2(self, percent) -> list:
        n = protocol.scaled(percent, (0, 100), self.scope["led_off_full"])
        return [protocol.fill(p, n) for p in self.scope["led2"]]

    def _lights(self, on: bool = True) -> list:
        """All LEDs as they are set, or dark."""
        s = self.settings
        return self._light(s["led_percent"] if on else 0) + (self._light2(s["led2_percent"] if on else 0) if "led2_percent" in s else [])

    def _gain(self, word) -> list:
        if word not in self.scope["gains"]:
            raise ValueError(f"The gain is one of {', '.join(map(str, self.scope['gains']))}, not {word}.")
        return [protocol.fill(p, self.scope["gains"][word]) for p in self.scope["gain"]]

    def _focus(self, value) -> list:
        if not self.scope.get("focus"):  # the lens is moved by hand
            return []
        most = float(self.scope["focus_most"])
        return [protocol.fill(p, protocol.scaled(value, (-most, most), (0, round(2 * most)))) for p in self.scope["focus"]]

    def _rate(self, fps) -> list:
        """The rates are those of the makers' settings; what is between them is not offered."""
        rate = next((r for r in self.scope["rates"] if abs(float(r) - fps) < 0.01 * float(r)), None)
        if rate is None:
            raise ValueError(f"The miniscope runs at {', '.join(f'{float(r):g}' for r in self.scope['rates'])} frames per second, not at {fps:g}.")
        return [protocol.fill(p, self.scope["rates"][rate]) for p in self.scope["rate"]]

    def _send(self, packets: list) -> None:
        """With the lock."""
        self._commands.extend(packets)
        self._sent.clear()

    def _dark(self) -> None:
        self._send(self._lights(on=False))
        self._commands.append(("record", False))

    # ------------------------------------------------------------------ the thread that has the connection
    def _run(self) -> None:
        cap, tries = None, 0
        try:
            while not self._over.is_set():
                try:
                    cap = self._connect()
                    if tries:
                        self._news.append("The miniscope is connected again; everything is set as before.")
                    tries = 0
                    self._ready.set()
                    self._stream(cap)
                except Exception as lost:  # once it has worked, everything is tried again
                    self._release(cap)
                    cap = None
                    if not self._ready.is_set():
                        self._problem = str(lost) if isinstance(lost, (_Lost, RuntimeError)) else f"{type(lost).__name__}: {lost}"
                        self._ready.set()
                        self._over.set()
                        return
                    if not tries:
                        self._news.append(f"The miniscope sends nothing any more: {lost}. Trying to connect again; look at its cable.")
                    self._over.wait(AGAIN_S[min(tries, len(AGAIN_S) - 1)])
                    tries += 1
            if cap is not None:
                with self._changed:
                    self._dark()
                if self._grab(cap):  # the DAQ sends its packets after a frame
                    self._empty(cap)
                    self._grab(cap)
        except Exception as error:
            self._problem = f"{type(error).__name__}: {error}"
            self._over.set()
            self._ready.set()
        finally:
            self._release(cap)

    @staticmethod
    def _release(cap) -> None:
        if cap is not None:
            cap.release()

    def _find(self) -> int:
        """Number of the DAQ among the cameras of this computer."""
        from cv2_enumerate_cameras import enumerate_cameras
        import cv2
        wanted, api = str(self.cam_cfg.get("usb_path") or "").lower(), self._api(cv2)
        found = [c for c in enumerate_cameras(api) if (c.vid, c.pid) == (protocol.VENDOR, protocol.PRODUCT)]
        if wanted:
            found = [c for c in found if wanted in str(c.path).lower()]
        if not found:
            if any((c.vid, c.pid) == (protocol.VENDOR, protocol.PRODUCT_USB2) for c in enumerate_cameras(api)):
                raise _Lost("the Miniscope DAQ is connected through USB 2: use a USB 3 port, and a cable for USB 3")
            raise _Lost("no Miniscope DAQ is found on USB" + (f" at {wanted}" if wanted else ""))
        if len(found) > 1:
            raise _Lost(f"{len(found)} Miniscope DAQs are connected: enter which one is meant (cameras.{self.index}.usb_path)")
        # the number that OpenCV wants is counted within one way of reading
        return found[0].index % 100

    def _api(self, cv2) -> int:
        if sys.platform != "win32":
            return cv2.CAP_V4L2
        with_ = self.cam_cfg.get("read_with", "media foundation")
        if with_ not in ("media foundation", "directshow"):
            raise RuntimeError(f"cameras.{self.index}.read_with is media foundation or directshow, not {with_}")
        return cv2.CAP_MSMF if with_ == "media foundation" else cv2.CAP_DSHOW

    def _capture(self):
        os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")  # before OpenCV is loaded: else it opens a camera only after many seconds
        try:
            import cv2
        except ImportError:
            raise RuntimeError("the package for it is missing: uv sync --extra miniscope") from None
        self._props = {name: getattr(cv2, f"CAP_PROP_{name.upper()}") for name in {*protocol.WORDS, *protocol.QUATERNION}}
        options = [cv2.CAP_PROP_FRAME_WIDTH, self.sensor_width, cv2.CAP_PROP_FRAME_HEIGHT, self.sensor_height]
        api = self._api(cv2)
        if api != cv2.CAP_DSHOW:
            options += [cv2.CAP_PROP_CONVERT_RGB, 0]
        cap = cv2.VideoCapture(self._find(), api, options)
        if not cap.isOpened():
            raise _Lost("the Miniscope DAQ does not open; is another program using it?")
        return cap

    def _connect(self):
        """Open it and set everything. The frames that come meanwhile are thrown away."""
        cap = self._capture()
        try:
            self._grab(cap)  # begins the stream; without the miniscope's link there may be no frame yet
            for _ in range(2):  # pomidaq sends it twice, because the first may come before the chip at the other end is awake
                for packet in protocol.link(float(self.scope["pixel_clock_mhz"])):
                    self._write(cap, packet)
                there = self._grab(cap)
            if not there:
                raise _Lost("the Miniscope DAQ is there, but no image comes; is the miniscope at its cable?")
            self._wait(cap, RATE_WAIT_S)
            for k, packet in enumerate(self.scope["init"], 1):
                self._write(cap, packet)
                if not k % PAUSE_AFTER:
                    time.sleep(PAUSE_S)
            self._wait(cap, 0)
            with self._changed:
                self._commands.clear()
                s, on = self.settings, self._delivers
                self._send([*self._rate(self.fps), *self._gain(s["gain"]), *self._focus(s["focus"]), *self._lights(on)])
                self._commands.append(("record", False))  # on again with the first image that is wanted
                self._skip = SKIP
                self._numbers.clear()  # those of the DAQ may have begun anew
            self._empty(cap)
            self._wait(cap, 0)
            if self._image(cap) is None:
                raise _Lost("an image could not be read")
            # its size and form are looked at before a recording depends on them
        except BaseException:
            cap.release()
            raise
        return cap

    def _wait(self, cap, seconds: float) -> None:
        """At least one frame, because only then the DAQ sends what it has got."""
        end = time.perf_counter() + seconds
        while True:
            if not self._grab(cap):
                raise _Lost("no image comes any more")
            if time.perf_counter() >= end:
                return

    def _grab(self, cap) -> bool:
        return bool(cap.grab())

    def _write(self, cap, packet) -> None:
        for name, word in zip(protocol.WORDS, protocol.words(packet)):
            if not cap.set(self._props[name], word):
                raise _Lost("the DAQ refused a command (is its firmware the makers' one?)")
            time.sleep(WAIT_WORD_S)

    def _empty(self, cap) -> None:
        while True:
            with self._changed:
                if not self._commands:
                    self._sent.set()
                    return
                what = self._commands.popleft()
            if what[0] == "record":
                self._sync(cap, what[1])
            else:
                self._write(cap, what)

    def _sync(self, cap, on: bool) -> None:
        """The Sync Output of the DAQ: while it is on, its level changes at the end of every frame."""
        if not cap.set(self._props[protocol.RECORDING], int(on)) and on:
            raise _Lost("a command was refused")
        time.sleep(WAIT_WORD_S)

    def _image(self, cap) -> np.ndarray | None:
        """None: this one cannot be read. Windows does that now and then."""
        ok, raw = cap.retrieve()
        w, h = self.sensor_width, self.sensor_height
        if not ok or raw is None:
            return None
        if raw.dtype != np.uint8:
            raise RuntimeError(f"the images have another form than expected ({raw.dtype})")
        if raw.ndim == 3 and raw.shape == (h, w, 3):  # grey, given in three equal colours
            return raw[:, :, 1].copy()
        if raw.size != 2 * w * h:
            raise RuntimeError(f"the images have another size than {w} x {h}: {raw.shape}. Is this another model?")
        return raw.reshape(-1)[::2].reshape(h, w).copy()  # every second byte is the brightness

    def _stream(self, cap) -> None:
        loss, last = None, time.perf_counter()
        while not self._over.is_set():
            if not self._grab(cap):
                if time.perf_counter() - last > BROKEN_S + 3 / self.fps:
                    raise _Lost("no image comes")
                time.sleep(0.02)
                continue
            at = time.perf_counter()
            number = int(cap.get(self._props[protocol.FRAME_NUMBER])) & 0xFFFF
            self._look_at_number(number)
            with self._changed:
                wanted, light = self._delivers and self._skip <= 0, dict(self.settings)
                first = self._delivers and self._skip == 1  # the next one
                if self._delivers and self._skip > 0:
                    self._skip -= 1
            if first:  # at once after this frame has ended: the first change of the Sync Output is then that of the first image that counts
                self._sync(cap, True)
            if wanted:
                if loss is None:
                    loss = protocol.LossCounter(self._numbers)
                frame = self._image(cap)
                if frame is not None:  # else it counts as lost, by the number of the next one
                    last = at
                    self._deliver(cap, frame, at, number, loss, light)
                elif at - last > BROKEN_S + 3 / self.fps:
                    raise _Lost("no image can be read")
            else:
                last = at
                self._numbers.append(number)
                loss = None
            if self._commands:
                self._empty(cap)

    def _look_at_number(self, number: int) -> None:
        self._still = self._still + 1 if number == self._last_number else 0
        self._last_number = number
        if self._still == STILL:
            self._news.append("The frame number of the DAQ stands still: images that get lost are not noticed, and the head orientation may be an old one. "
                              + ("Is the firmware of the DAQ the makers' one?" if sys.platform == "win32" else "pyRIS can read them only on Windows."))

    def _deliver(self, cap, frame, at: float, number: int, loss, light: dict) -> None:
        values = {"daq_frame": number, "trigger": int(cap.get(self._props[protocol.TRIGGER]) != 0)}
        if self.scope.get("head_orientation"):
            q, sound = protocol.quaternion([cap.get(self._props[name]) for name in protocol.QUATERNION])
            sound = sound and self._still < STILL
            if sound or self._sound_at is None:
                self._sound_at = at
                self._silent = self._silent and not sound
            elif not self._silent and at - self._sound_at > SILENT_S:
                self._silent = True
                self._news.append("No orientation of the head comes from the miniscope: a commutator does not turn with it. Look at its cable, and whether this model has the sensor.")
            values.update(zip(("qw", "qx", "qy", "qz"), q), sound=int(sound))
        missing = loss.add(number)
        if self._t0 is None:
            self._t0 = at
        elif not loss.known:  # the first one after a new connection
            missing = max(0, round((at - self._last_at) * self.fps) - 1)
        loss.known, self._last_at = True, at
        self._count += 1 + missing
        if not self._rate_seen and at - self._t0 >= RATE_AFTER_S:
            self._rate_seen, rate = True, (self._count - 1) / (at - self._t0)
            if abs(rate / self.fps - 1) > RATE_OFF:
                self._news.append(f"The miniscope gives {rate:.1f} images per second, not the {self.fps:g} that are set: a recording gets the number of images that was "
                                  "planned and takes longer or shorter. The time of every image is in _miniscope.csv.")
        values.update(time_s=at - self._t0, clock_s=at, **light)
        try:
            self.frames.put_nowait((frame, self._count, values))
        except queue.Full:  # the next one has a higher number, so that it counts as lost
            pass
