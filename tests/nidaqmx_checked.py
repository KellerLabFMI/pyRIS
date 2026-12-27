"""A stand-in for the tasks of nidaqmx that takes only what the installed package has: every method, its arguments and every property are looked up in the
classes of National Instruments (their type hints say what a property gives). So a misspelt name or a wrong argument fails here and not on the setup.
What a board answers is given by the test. What the hardware makes of it can only be seen on a board.
"""

import inspect

import numpy as np
from nidaqmx import stream_readers, stream_writers, system, task

REAL_DEVICE, REAL_READER = system.Device, stream_readers.AnalogMultiChannelReader


class Checked:
    """An object of the class `real`. `path`: its name in the log of the task."""

    def __init__(self, real, board, path):
        self.__dict__.update(_real=real, _task=board, _path=path, _parts={})

    def _name(self, name):
        return f"{self._path}.{name}".strip(".")

    def __getattr__(self, name):
        there = inspect.getattr_static(self._real, name)  # AttributeError: nidaqmx has no such name
        key = self._name(name)
        if isinstance(there, property):
            if key in self._task.answers:
                answer = self._task.answers[key]
                return answer(self._task) if callable(answer) else answer
            if key in self._task.set:
                return self._task.set[key]
            gives = there.fget.__annotations__.get("return")
            gives = getattr(inspect.getmodule(there.fget), gives, None) if isinstance(gives, str) else gives
            if inspect.isclass(gives) and gives.__module__.startswith("nidaqmx") and "constants" not in gives.__module__:
                return self._parts.setdefault(name, Checked(gives, self._task, key))
            raise AssertionError(f"the test gives no answer for {key}")
        signature = inspect.signature(there)

        def call(*args, **kwargs):
            bound = signature.bind(self, *args, **kwargs)  # TypeError: other arguments than those of nidaqmx
            given = {k: v for k, v in list(bound.arguments.items())[1:]}
            self._task.calls.append((key, given))
            answer = self._task.answers.get(key)
            if callable(answer):
                return answer(self._task, **given)
            if name.startswith("add_"):
                self._task.channels.append(next(iter(given.values())))
                return Checked(CHANNELS[name[4:6]], self._task, f"channel{len(self._task.channels) - 1}")
            return answer
        return call

    def __setattr__(self, name, value):
        there = inspect.getattr_static(self._real, name)
        assert isinstance(there, property) and there.fset, f"nidaqmx cannot set {self._name(name)}"
        self._task.set[self._name(name)] = value


CHANNELS = {kind: getattr(__import__(f"nidaqmx.task.channels._{kind}_channel", fromlist=["x"]), f"{kind.upper()}Channel") for kind in ("ai", "ao", "ci", "co", "di", "do")}


class Task(Checked):
    """made: all tasks in their order; happened: what was started, stopped and closed, in this order."""
    made, happened, board = [], [], {}

    def __init__(self, new_task_name="", **kwargs):
        inspect.signature(task.Task.__init__).bind(self, new_task_name, **kwargs)
        self.__dict__.update(name=new_task_name, calls=[], answers=dict(self.board), set={}, channels=[], written=[], closed=False)
        super().__init__(task.Task, self, "")
        Task.made.append(self)

    def _did(self, what):
        assert not self.closed or what == "close", f"{what} of a task that is closed"
        Task.happened.append((what, self.name or self.channels[0]))
        self.closed = self.closed or what == "close"

    def __setattr__(self, name, value):
        if name in self.__dict__:
            self.__dict__[name] = value
        else:
            super().__setattr__(name, value)

    def start(self):
        self._did("start")

    def stop(self):
        self._did("stop")

    def close(self):
        self._did("close")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def write(self, *args, **kwargs):
        inspect.signature(task.Task.write).bind(self, *args, **kwargs)
        assert not self.closed
        data = args[0]
        rows = len(data) if np.ndim(data) == 2 or np.ndim(data) == 1 and "timing.cfg_samp_clk_timing" not in dict(self.calls) else 1
        assert rows == len(self.channels), "one row for each channel"
        self.written.append(np.array(data))


def _writer(name):
    real = getattr(stream_writers, name)

    class Writer:
        def __init__(self, stream, *args, **kwargs):
            inspect.signature(real.__init__).bind(self, stream, *args, **kwargs)
            self.task = stream._task

        def write_many_sample_port_uint32(self, data, *args, **kwargs):
            inspect.signature(real.write_many_sample_port_uint32).bind(self, data, *args, **kwargs)
            assert data.ndim == 1 and data.dtype == np.uint32 and data.flags.c_contiguous
            self.task.written.append(data.copy())

        def write_many_sample(self, data, *args, **kwargs):
            inspect.signature(real.write_many_sample).bind(self, data, *args, **kwargs)
            assert data.shape[0] == len(self.task.channels) and data.dtype == np.float64 and data.flags.c_contiguous
            self.task.written.append(data.copy())
    return Writer


class Reader:
    """`read`, an answer of the test: from (task, number of samples) to what the board has measured, a row for each channel."""

    def __init__(self, stream):
        self.task = stream._task

    def read_many_sample(self, data, *args, **kwargs):
        given = inspect.signature(REAL_READER.read_many_sample).bind(self, data, *args, **kwargs).arguments
        n = given["number_of_samples_per_channel"]
        assert data.shape == (len(self.task.channels), n) and data.dtype == np.float64
        data[:] = self.task.answers["read"](self.task, n)
        return n


class Device:
    """`about`: what a board says of itself, only what nidaqmx can be asked."""
    about = {}

    def __init__(self, name):
        self.name = name

    def __getattr__(self, name):
        assert isinstance(inspect.getattr_static(REAL_DEVICE, name), property), name
        return self.about[name]


def install(monkeypatch, about=None, **answers):
    """In place of the tasks of nidaqmx. about: see Device; answers: see Checked, dots written as __."""
    import nidaqmx
    monkeypatch.setattr(Task, "made", [])
    monkeypatch.setattr(Task, "happened", [])
    monkeypatch.setattr(Task, "board", {k.replace("__", "."): v for k, v in answers.items()})
    monkeypatch.setattr(Device, "about", {"product_type": "PCIe-6363", "do_max_rate": 1e7, **(about or {})})
    monkeypatch.setattr(nidaqmx, "Task", Task)
    monkeypatch.setattr(system, "Device", Device)
    for name in ("AnalogMultiChannelWriter", "DigitalSingleChannelWriter"):
        monkeypatch.setattr(stream_writers, name, _writer(name))
    monkeypatch.setattr(stream_readers, "AnalogMultiChannelReader", Reader)
    return Task
