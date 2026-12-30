"""Cameras that speak GenICam (Basler, FLIR/Teledyne, Allied Vision and many others), through the maker's own GenTL producer: a file .cti that comes with the maker's
software (Basler pylon, FLIR Spinnaker, Allied Vision Vimba X) and is found through the environment variable GENICAM_GENTL64_PATH, which their installation sets.
Used by the drivers of cameras, and only by them. The packages harvesters and genicam load that file.

Not yet run with a real camera. Points to check are marked CHECK.

A setting of a camera is a "node" with a name. The names follow a common list (SFNC), but older cameras have others: so several names can be given, and the first counts
that this camera has.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

from ..engine import added

PRODUCERS = "GENICAM_GENTL64_PATH"
MAKERS = {"point grey": "spinnaker", "flir": "spinnaker", "teledyne": "spinnaker", "basler": "pylon", "allied": "vimba"}  # word in the maker's name: word in the path of its .cti
LOOK_S = 0.02  # it is asked for an image so often, whatever the producer says about those that wait
COUNTS_TO = 65535  # GigE Vision before 2.0 numbers the images from 1 to this, and then from 1 again


def producers() -> list[Path]:
    """The .cti files on this computer."""
    folders = [Path(p.strip()) for p in os.environ.get(PRODUCERS, "").split(os.pathsep) if p.strip()]
    return list(dict.fromkeys(f for folder in folders for f in ([folder] if folder.suffix.lower() == ".cti" else sorted(folder.glob("*.cti")))))


def _own(vendor: str, producer: Path) -> bool:
    """Is this the producer of the maker of the camera? Those of others may show the camera too."""
    return any(word in vendor.lower() and its in str(producer).lower() for word, its in MAKERS.items())


class GenicamCamera:
    """One camera, open. Its methods raise RuntimeError with words for the user."""

    def __init__(self, name: str, buffers: int = 100):
        """name: its serial number, or the name that was given to it in the maker's software. Empty: the only camera there is."""
        try:
            from harvesters.core import Harvester, ParameterKey, ParameterSet
        except ImportError as error:
            how = added.how("harvesters", "In the folder of pyRIS: uv sync --extra camera-basler or --extra camera-flir (imaging), or --extra behaviour-camera")
            raise RuntimeError(f"The packages for GenICam cameras are not installed ({error}). {how}") from None
        self._harvesters, self._camera, self._running = [], None, False
        files = producers()
        if not files:
            raise RuntimeError("No GenTL producer (.cti) is on this computer. Install the software of the camera's maker: Basler pylon, FLIR Spinnaker or Allied Vision Vimba X. "
                               f"It sets {PRODUCERS}; restart pyRIS afterwards.")
        try:
            found = []  # (is it the maker's own, harvester, index, description)
            for file in files:
                h = Harvester()
                self._harvesters.append(h)
                h.add_file(str(file))
                h.update()
                found += [(_own(str(d.property_dict.get("vendor")), file), h, i, d.property_dict) for i, d in enumerate(h.device_info_list)]
            _, h, i, self.about = self._choose(found, name.strip())
            for other in [o for o in self._harvesters if o is not h]:
                self._harvesters.remove(other)
                other.reset()
            # it never waits inside: the package would hold all threads of this program meanwhile
            config = ParameterSet({ParameterKey.TIMEOUT_PERIOD_ON_UPDATE_EVENT_DATA_CALL: 0, ParameterKey.NUM_BUFFERS_FOR_FETCH_CALL: buffers,
                                   ParameterKey.ENABLE_AUTO_CHUNK_DATA_UPDATE: False})
            try:
                self._camera = h.create(i, config=config)
            except Exception as error:
                raise RuntimeError(f"The camera {self.serial} cannot be opened: {_said(error)}. Only one program at a time can have it.") from None
            self.nodes = self._camera.remote_device.node_map
        except BaseException:
            self.close()
            raise

    @staticmethod
    def _choose(found: list, name: str):
        def serial(about):
            return str(about.get("serial_number") or "").strip()

        there = ", ".join(sorted({f"{f[3].get('model')} ({serial(f[3])})" for f in found}))
        if not found:
            raise RuntimeError("No GenICam camera is found. Look whether the software of its maker shows it.")
        if name:
            chosen = [f for f in found if name in (serial(f[3]), str(f[3].get("user_defined_name") or "").strip())]
            if not chosen:
                raise RuntimeError(f"There is no camera with the serial number or name {name}. Found: {there}.")
        elif len({serial(f[3]) for f in found}) > 1:
            raise RuntimeError(f"There are several cameras. Enter the serial number of the right one: {there}.")
        else:
            chosen = found
        return max(chosen, key=lambda f: f[0])

    @property
    def serial(self) -> str:
        return str(self.about.get("serial_number") or "").strip()

    @property
    def model(self) -> str:
        return " ".join(str(self.about.get(k) or "").strip() for k in ("vendor", "model")).strip()

    # ------------------------------------------------------------------ settings
    def node(self, *names: str):
        """(name, node) of the first of these that the camera has, else ("", None)."""
        for name in names:
            node = getattr(self.nodes, name, None)
            if node is not None:
                return name, node
        return "", None

    def get(self, *names: str):
        """The value, None: the camera has none of these."""
        _, node = self.node(*names)
        if node is None:
            return None
        try:
            return node.value
        except Exception:  # there, but it cannot be read now
            return None

    def set(self, value, *names: str):
        """Returns the value that the camera has now. It is refused if the camera cannot have it."""
        name, node = self.node(*names)
        if node is None:
            raise RuntimeError(f"The camera {self.model} has no setting {' or '.join(names)}.")
        try:
            now = node.value
            if isinstance(now, bool):
                value = value if isinstance(value, bool) else str(value).strip().lower() in ("1", "true", "on", "yes")
            elif isinstance(now, (int, float)):
                value = type(now)(float(value)) if isinstance(now, float) else int(value)
            if now != value:
                node.value = value
            return node.value
        except Exception as error:
            raise RuntimeError(f"The camera does not take {name} = {value}: {_said(error)}{self._range(node)}") from None

    def try_set(self, value, *names: str) -> bool:
        """For what not every camera has or lets change."""
        try:
            return self.set(value, *names) == value
        except RuntimeError:
            return False

    @staticmethod
    def _range(node) -> str:
        try:
            return f". It can be {node.min:g} to {node.max:g}"
        except Exception:
            try:
                return f". It can be {', '.join(node.symbolics)}"
            except Exception:
                return ""

    def range_of(self, *names: str) -> tuple[float, float] | None:
        _, node = self.node(*names)
        try:
            return float(node.min), float(node.max)
        except Exception:
            return None

    def do(self, *names: str) -> bool:
        """A command. False: the camera has none of these."""
        _, node = self.node(*names)
        if node is None:
            return False
        try:
            node.execute()
        except Exception as error:
            raise RuntimeError(f"The camera does not do {names[0]}: {_said(error)}") from None
        return True

    # ------------------------------------------------------------------ PTP
    def follow_network_clock(self) -> None:
        """PTP (IEEE 1588): the clock of the camera follows the one of the network, or leads it if there is no better one."""
        if self.node("PtpEnable", "GevIEEE1588")[1] is not None:
            self.set(True, "PtpEnable", "GevIEEE1588")
        elif self.node("PtpMode")[1] is not None:  # Allied Vision
            self.set("Auto", "PtpMode")
        else:
            raise RuntimeError(f"The camera {self.model} cannot follow the clock of the network (PTP). Only some with a network plug (GigE) can.")

    def network_clock(self) -> dict:
        """{"state": as the camera calls it, "together": is its clock the one of the network now, "offset_ns": from the leading one, None: not told}"""
        self.do("PtpDataSetLatch", "GevIEEE1588DataSetLatch")  # else old values are read
        state = str(self.get("PtpStatus", "GevIEEE1588Status") or "unknown")
        servo = self.get("PtpServoStatus")
        offset = self.get("PtpOffsetFromMaster", "GevIEEE1588OffsetFromMaster")
        return {"state": state, "together": state == "Master" or state == "Slave" and servo in (None, "Locked"), "offset_ns": None if offset is None else int(offset)}

    # ------------------------------------------------------------------ images
    def start(self) -> None:
        self._last = self._count = None
        try:
            for stream in self._camera.data_streams:  # CHECK: the oldest image first, none is thrown away for a newer one
                if (mode := getattr(stream.node_map, "StreamBufferHandlingMode", None)) is not None:
                    try:
                        mode.value = "OldestFirst"
                    except Exception:
                        pass
        except Exception:  # a producer without settings for this
            pass
        self._running = True
        try:
            self._camera.start()
        except Exception as error:
            raise RuntimeError(f"The camera does not start: {_said(error)}") from None

    def fetch(self, timeout_s: float):
        """(image as the camera gave it, one row after the other, uint8 or uint16; its number from 0; time.perf_counter(); the camera's time stamp in ns, None: it has none), or None if none came.
        An image that arrived damaged is left out: then a number is missing."""
        end = time.perf_counter() + timeout_s
        looked = 0.0
        while True:
            buffer = None
            if self._waits() or time.perf_counter() - looked > LOOK_S:
                try:
                    buffer = self._camera.try_fetch(timeout=1e-9)
                except Exception as error:
                    raise RuntimeError(f"the camera gives no images any more: {_said(error)}") from None
                looked = time.perf_counter()
            now = time.perf_counter()
            if buffer is not None:
                break
            if now >= end:
                return None
            time.sleep(0.0005)
        try:
            part = buffer.payload.components[0]
            image = part.data.reshape(part.height, -1)[:, :part.width].copy()  # some cameras fill up each row
            return image, self._number(int(buffer.module.frame_id)), now, _stamp(buffer.module)
        finally:
            buffer.queue()

    def _waits(self) -> bool:
        """Has the producer an image? Without one, try_fetch keeps a core busy until the clock of Windows goes on, up to 16 ms (Python before 3.13)."""
        try:
            return any(stream.num_awaiting_delivery for stream in self._camera.data_streams)
        except Exception:  # a producer that does not tell
            return True

    def _number(self, given: int) -> int:
        """The images count from 0. The cameras count from 0 (USB3 Vision) or from 1 (GigE Vision). CHECK with each maker"""
        if self._last is None:
            self._count = given - (0 if given == 0 or str(self.about.get("tl_type")) == "U3V" else 1)
        else:
            step = given - self._last
            if step <= 0 and self._last <= COUNTS_TO:
                step += COUNTS_TO
            self._count += max(step, 1)
        self._last = given
        return self._count

    def stop(self) -> None:
        if self._running:
            self._running = False
            self._camera.stop()

    def close(self) -> None:
        try:
            if self._camera is not None:
                try:
                    self.stop()
                finally:
                    camera, self._camera = self._camera, None
                    camera.destroy()
        finally:
            while self._harvesters:
                self._harvesters.pop().reset()


def _stamp(buffer) -> int | None:
    try:
        return int(buffer.timestamp_ns)
    except Exception:
        try:
            return int(buffer.timestamp) * 1_000_000_000 // int(buffer.timestamp_frequency)
        except Exception:
            return None


def _said(error: Exception) -> str:
    """Without the place in the library where it was thrown."""
    return str(error).split(" : ")[0].strip().rstrip(".") or type(error).__name__
