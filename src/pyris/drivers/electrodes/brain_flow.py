"""Amplifiers for the EEG of people that BrainFlow talks to (brainflow.org, MIT licence): OpenBCI Cyton, Daisy, Ganglion and Galea, g.tec Unicorn, ANT Neuro eego, Muse, Neurosity
Crown, BrainBit, Mentalab Explore, FreeEEG32, PiEEG and more. Which one it is, is entered by its name in BrainFlow.

EEG1 and so on are the electrodes of the amplifier, in uV. AUX1 and so on are the other values that BrainFlow gives for it, in its order: acceleration, turning, analog inputs, pulse, and
what it calls "other". A Cyton sends its analog inputs in place of the acceleration after the command /2.

Most of these amplifiers come over Bluetooth or a radio dongle, where samples can get lost. The Cyton numbers its samples from 0 to 255: what is missing is seen and filled. Of the
others it is not known how they count, so a loss is seen only when so many are missing that the rate is wrong.

A sample has no time of its own: it counts as taken when the quickest ones arrive. The way through the air is then the same for all, some 10 ms with a dongle. For the time between
a stimulus and the signal, record the stimulus itself (sound line, light sensor) at an input of the amplifier.

Not yet run with a real amplifier. CHECK there:
  - a signal of known size at one electrode: size, sign, order of the channels
  - tap on the board and press the same sound into an analog input: the delay to a marker, and whether it stays the same
  - go away with the board until samples get lost: they are told and filled, the times stay right
  - half an hour: the length of the file agrees with a clock
"""

from __future__ import annotations

import time

import numpy as np

from ...engine import added
from ...engine.device import Need, Wire
from .. import as_chosen
from ..scalp import EXTRA, NO_DATA_S, ScalpAmplifier, ten_twenty

COUNTS = {"CYTON_BOARD": 1, "CYTON_DAISY_BOARD": 2}  # its numbers go from one sample to the next by this
TURN = 256  # and begin at 0 again
OTHERS = {"accel_channels": ("acceleration", "g"), "gyro_channels": ("turning", "deg/s"), "magnetometer_channels": ("magnetic field", ""), "analog_channels": ("analog", ""),
          "eog_channels": ("EOG", "uV"), "emg_channels": ("EMG", "uV"), "ecg_channels": ("ECG", "uV"), "ppg_channels": ("pulse", ""), "eda_channels": ("skin", ""),
          "temperature_channels": ("temperature", ""), "resistance_channels": ("resistance", ""), "battery_channel": ("battery", "%"), "other_channels": ("other", "")}
MEMORY_S = 60
WAIT_S = 0.002
AT_A_PORT = ("CYTON_BOARD", "CYTON_DAISY_BOARD", "FREEEEG32_BOARD", "FREEEEG128_BOARD", "GANGLION_BOARD", "NEUROPAWN_KNIGHT_BOARD", "NEUROPAWN_KNIGHT_BOARD_IMU")
NO_AMPLIFIER = ("SYNTHETIC_BOARD", "PLAYBACK_FILE_BOARD", "STREAMING_BOARD")


def _board(cfg: dict) -> str:
    return str(as_chosen(cfg)["brainflow"]["board"]).strip()


def others_of(about: dict) -> list[tuple[int, str, str]]:
    """(row, name, unit) of everything but electrodes, each row once. about: as BrainFlow describes the board."""
    seen, out = set(about.get("eeg_channels", ())), []
    for key, (name, unit) in OTHERS.items():
        rows = about.get(key, ())
        rows = [rows] if isinstance(rows, int) else list(rows)
        for k, row in enumerate(rows, 1):
            if row not in seen:
                seen.add(row)
                out.append((row, f"{name} {k}" if len(rows) > 1 else name, unit))
    return out


class BrainFlow(ScalpAmplifier):
    driver, title = "brain_flow", "Amplifier through BrainFlow"
    note = ("Close the maker's program first. Enter the port or the address of the amplifier in Settings. pyRIS records only, through any amplifier for people.")
    wiring = (Wire("brainflow.serial_port", "COM port of its dongle or cable", "com", needed=lambda cfg: _board(cfg) in AT_A_PORT, applies=lambda cfg: _board(cfg) in AT_A_PORT or not _board(cfg)),)
    needs = (Need("The name of the amplifier in BrainFlow, on the page Settings, BrainFlow.", lambda cfg, beside: bool(_board(cfg))),)
    channels = ten_twenty("Fp1", "Fp2", "C3", "C4", "P3", "P4", "O1", "O2")

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self.wish = cfg["brainflow"]
        self._board = None
        self._runs = False

    def _library(self):
        try:
            from brainflow import board_shim
        except ImportError as error:
            raise RuntimeError(f"The package brainflow is missing: {added.how('brainflow', EXTRA)} ({error})") from None
        return board_shim

    def open(self) -> str:
        flow, name = self._library(), str(self.wish["board"]).strip()
        if name not in flow.BoardIds.__members__ or name == "NO_BOARD":
            raise RuntimeError(f"BrainFlow does not know the amplifier {name}." if name else "It is not entered in Settings which amplifier it is.")
        number = flow.BoardIds[name].value
        self._rows_of(flow.BoardShim.get_board_descr(number))
        p = flow.BrainFlowInputParams()
        for key in ("serial_port", "mac_address", "ip_address", "serial_number", "other_info"):
            setattr(p, key, str(self.wish[key]).strip())
        p.ip_port, p.timeout = int(self.wish["ip_port"]), int(self.wish["timeout_s"])
        flow.BoardShim.disable_board_logger()
        board = flow.BoardShim(number, p)
        try:
            board.prepare_session()
            self._board = board
            for command in str(self.wish["commands"]).split():
                board.config_board(command)
            self.listen_to_markers()
        except flow.BrainFlowError as error:
            self.close()
            raise RuntimeError(f"The amplifier does not answer. Is it on, is the port or the address right, and is its own program closed? ({error})") from None
        except BaseException:
            self.close()
            raise
        self._step = COUNTS.get(name)
        self.label = f"{name.removesuffix('_BOARD').replace('_', ' ').capitalize()}, {self.rate:g} Hz" + (" (no amplifier, made by BrainFlow)" if name in NO_AMPLIFIER else "")
        if self._step is None:
            self._words.append("single lost samples cannot be seen with this amplifier")
        return self.label

    def _rows_of(self, about: dict) -> None:
        self.rate = float(self.wish["rate_hz"] or about["sampling_rate"])
        names = [n for n in str(about.get("eeg_names", "")).split(",") if n]
        scalp, others = list(about.get("eeg_channels", ())), others_of(about)
        self._eeg = names if len(names) == len(scalp) else [""] * len(scalp)
        self._aux = [(name, unit) for _, name, unit in others]
        self._all, self._count_row = [*scalp, *(row for row, _, _ in others)], about.get("package_num_channel")
        if not scalp:
            raise RuntimeError("This amplifier has no EEG electrodes.")

    # ------------------------------------------------------------------ samples
    def start(self) -> None:
        self._take = np.array([self._all[k] for k in self._columns()], int)
        self._board.start_stream(round(MEMORY_S * self.rate))
        self._runs = True
        self._number = self._at_s = None
        self.begin(first=0)

    def read(self) -> np.ndarray:
        want, until = self.due(self.now() - self._taken), time.monotonic() + NO_DATA_S
        while (there := self._board.get_board_data_count()) < want:
            if time.monotonic() > until:
                raise RuntimeError("No samples come from the amplifier any more. Is it on, near enough, and its battery charged?")
            time.sleep(WAIT_S)
        if there >= round(MEMORY_S * self.rate) - 1:
            raise RuntimeError(f"pyRIS was more than {MEMORY_S} s late: samples were lost.")
        self.look_at_rate()
        data = self._board.get_board_data(there)
        return self.in_order(self._numbers(data), data[self._take].T.astype(np.float32))

    def _numbers(self, data: np.ndarray) -> np.ndarray:
        """Of the samples, from 0. Those of the amplifier begin anew every second: a longer gap is measured with the clock."""
        n = data.shape[1]
        if self._step is None:
            return self._next + np.arange(n)
        count, now = np.rint(data[self._count_row]).astype(np.int64), time.perf_counter()
        turn = TURN // self._step
        if self._number is None:
            self._number, self._at_s = int(count[0]) - self._step, now
        steps = np.diff(count, prepend=self._number) // self._step % turn
        steps[steps == 0] = turn
        quiet = (now - self._at_s) * self.rate - n  # so many samples too few have come since the last time
        if quiet > turn:
            steps[0] += turn * round((quiet - steps[0]) / turn)
        self._number, self._at_s = int(count[-1]), now
        return self._next - 1 + np.cumsum(steps)

    def stop(self) -> None:
        self.ended()
        if self._board is not None and self._runs:
            self._runs = False
            self._board.stop_stream()

    def close(self) -> None:
        try:
            super().close()
        finally:
            board, self._board = self._board, None
            if board is not None:
                board.release_session()
