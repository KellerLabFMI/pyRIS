"""What other programs have found in a recording, to be shown with it: cells of Suite2p, CaImAn and Inscopix, sorted units of Kilosort and Phy, ROIs in an NWB file. Read only, no Qt.

    found = find(folders, own_files, images, sources)     # those that belong to the recording: [Item]
    result = open_result(path, images, sources)           # the same for one that the user has chosen; ValueError if it is of another recording
    result.sources                                        # traces of the cells, or spikes of the units, as those of ephys/trace.py
    result.regions()                                      # outlines of the cells: [playback.Region]

  Suite2p         suite2p/plane0/   stat.npy, F.npy, Fneu.npy, spks.npy, iscell.npy, ops.npy
  CaImAn          *.hdf5            estimates/A, C, F_dff, S; dims
  Inscopix        .isxd             cells with their traces, or the events of cells: formats/inscopix.py
  Kilosort, Phy   a folder          params.py, spike_times.npy, spike_clusters.npy (or spike_templates.npy), cluster_*.tsv, templates.npy, channel_map.npy

They are no recordings of their own: the traces have a value for each image, and the spikes a sample of the raw data. So a result belongs to a recording if the
size and the number of its images are the same, or if it names its raw data.

The files can be from anywhere. stat.npy and ops.npy are pickles, which could run a program when they are read: only numbers, text and lists are taken from them.
params.py is Python: it is read as text, never run.
"""

from __future__ import annotations

import ast
import csv
import os
import pickle
import re
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath

import numpy as np

from . import foreign
from .formats.pieces import Piece, Pieces, counts_of
from .playback import Region
from .stim.rows import Row

FOLDERS = re.compile(r"suite2p|plane\d|caiman|cnmf|kilosort|(^|[_-])ks\d*([_-]|$)|phy|sort|spyking|analys|result", re.I)  # in which results are looked for by themselves
DEEP, MOST_FOLDERS = 5, 300
PICKLED = 1 << 30  # bytes: larger ones are not read
MOST_CELLS = 20_000
ENERGY = 0.9  # of a cell of CaImAn inside its outline, as CaImAn draws them
NEUROPIL = 0.7  # share that Suite2p takes off, if its settings do not say another
GROUPS = ("good", "mua", "unsorted")  # the order of the units. "noise" is left out
BY_IMAGES = "One value for each image"


@dataclass
class Images:
    """Of the recording, as far as a result has to fit to them."""

    n: int
    height: int
    width: int
    fps: float
    layer: int = 0
    layers: int = 1
    path: Path | None = None


@dataclass
class Result:
    path: Path
    program: str
    sources: list = field(default_factory=list)
    cells: object = None  # () -> [(name, lines, pixels)]
    layer: int = 0
    _regions: list | None = None

    def regions(self) -> list[Region]:
        """Takes some ms for each cell the first time."""
        if self._regions is None:
            self._regions = [r for name, y, x in (self.cells() if self.cells else ()) if (r := outlined(name, y, x, self.layer))]
        return self._regions


def outlined(name: str, y, x, layer: int = 0) -> Region | None:
    """Of the largest piece of these pixels."""
    from scipy import ndimage

    from .twophoton.cells import outline
    y, x = np.asarray(y, np.int64), np.asarray(x, np.int64)
    if not len(y) or len(y) != len(x):
        return None
    top, left = int(y.min()), int(x.min())
    if (int(y.max()) - top + 1) * (int(x.max()) - left + 1) > 1 << 26:
        return None
    cell = np.zeros((int(y.max()) - top + 1, int(x.max()) - left + 1), bool)
    cell[y - top, x - left] = True
    pieces, n = ndimage.label(cell)
    if n > 1:
        cell = pieces == 1 + np.argmax(np.bincount(pieces.ravel())[1:])
    corners = outline(cell)
    return Region.polygon(name, [(a + left, b + top) for a, b in corners], layer) if len(corners) >= 3 else None


# ---------------------------------------------------------------------- pickles of numpy
def _array(kind, shape, code):
    if tuple(shape) != (0,):
        raise pickle.UnpicklingError("an unusual array")
    return np.ndarray((0,), np.dtype(code) if not isinstance(code, bytes) else np.dtype(code.decode("ascii")))


def _encode(text, code="latin1"):
    if code != "latin1" or not isinstance(text, str):
        raise pickle.UnpicklingError("an unusual text")
    return text.encode("latin1")


def _scalar(kind, value=b""):
    if kind.hasobject:
        raise pickle.UnpicklingError("an unusual number")
    return np.frombuffer(value, kind)[0]


def _path(*parts) -> str:
    return "/".join(map(str, parts))


_ALLOWED = {("numpy", "ndarray"): np.ndarray, ("numpy", "dtype"): np.dtype, ("_codecs", "encode"): _encode,
            **{(f"numpy.{core}.multiarray", name): f for core in ("core", "_core") for name, f in (("_reconstruct", _array), ("scalar", _scalar))},
            **{(f"pathlib{sub}", name): _path for sub in ("", "._local") for name in ("PosixPath", "WindowsPath", "Path", "PurePosixPath", "PureWindowsPath")}}


class _Numbers(pickle.Unpickler):
    """Only what numpy makes of numbers, text, lists and dictionaries. Everything else in a pickle is refused."""

    def find_class(self, module, name):
        try:
            return _ALLOWED[module, name]
        except KeyError:
            raise pickle.UnpicklingError(f"it wants to use {module}.{name}, which is no number and no text") from None

    def persistent_load(self, pid):
        raise pickle.UnpicklingError("it refers to something outside")


def load(path):
    """What is in a .npy file, also a list or a dictionary. ValueError if it could be anything else than data."""
    path = Path(path)
    with open(path, "rb") as f:
        try:
            version = np.lib.format.read_magic(f)
            shape, _, dtype = (np.lib.format.read_array_header_1_0 if version == (1, 0) else np.lib.format.read_array_header_2_0)(f)
            if not dtype.hasobject:
                return np.load(path, mmap_mode="r", allow_pickle=False)
            if path.stat().st_size > PICKLED:
                raise ValueError("it is too large")
            out = _Numbers(f, encoding="latin1").load()
            return out.item() if shape == () else out
        except (pickle.UnpicklingError, EOFError, AttributeError, TypeError, IndexError, KeyError, MemoryError, OverflowError) as error:
            raise ValueError(f"{path.name} cannot be read: {foreign.words(error)}") from None


# ---------------------------------------------------------------------- traces of cells
def _traces(path, kind: str, values, names: list[str], images: Images, unit: str = "", first: bool = False) -> Pieces:
    """values: (first, behind the last image) -> [images x cells]"""
    out = Pieces(path, kind, [(n, unit) for n in names], 1.0, images.fps, [Piece(images.n, 0.0, values)], np.float32, words=BY_IMAGES)
    if not first:
        out.at_first = []
    return out


def _fits(images: Images | None, size: tuple, n: int, what: str) -> None:
    if images is None:
        raise ValueError(f"{what} has cells, and the recording no images")
    if not images.fps > 0:
        raise ValueError("the recording does not say its frame rate")
    if tuple(size) != (images.height, images.width):
        raise ValueError(f"{what} is of images with {size[1]} x {size[0]} pixels, the recording has {images.width} x {images.height}")
    if abs(n - images.n) > (1 if images.layers > 1 else 0):  # the last volume may not be complete
        raise ValueError(f"{what} is of {n:,} images, the recording has {images.n:,}")


def _suite2p(path: Path, images: Images | None) -> Result:
    folder = path if path.is_dir() else path.parent
    if not (folder / "stat.npy").exists():  # suite2p itself, or the folder around it
        planes = {int(m[1]): p for top in (folder, folder / "suite2p") if top.is_dir() for p in top.iterdir() if (m := re.fullmatch(r"plane(\d+)", p.name)) and (p / "stat.npy").exists()}
        if not planes:
            raise ValueError(f"{folder.name} has no plane of Suite2p")
        k = images.layer if images else 0
        if k not in planes:
            raise ValueError(f"Suite2p has no plane {k}")
        folder = planes[k]
    ops, stat, f = load(folder / "ops.npy"), load(folder / "stat.npy"), load(folder / "F.npy")
    if not isinstance(ops, dict) or f.ndim != 2 or len(stat) != len(f) or len(f) > MOST_CELLS:
        raise ValueError(f"the files of Suite2p in {folder.name} contradict each other")
    _fits(images, (int(ops["Ly"]), int(ops["Lx"])), f.shape[1], "Suite2p")
    m = re.fullmatch(r"plane(\d+)", folder.name)
    if m and images.layers > 1 and int(m[1]) != images.layer:
        raise ValueError(f"it is plane {m[1]} of Suite2p, not the layer that is shown")
    chosen = np.arange(len(f))
    if (folder / "iscell.npy").exists() and len(which := load(folder / "iscell.npy")) == len(f):
        chosen = np.flatnonzero(np.asarray(which).reshape(len(f), -1)[:, 0] > 0)
    if not len(chosen):
        raise ValueError("Suite2p has found no cells")
    images = Images(min(images.n, f.shape[1]), *(getattr(images, k) for k in ("height", "width", "fps", "layer", "layers")))
    names = [f"cell {k}" for k in chosen]
    share = ops.get("neucoeff", NEUROPIL)
    share = float(share) if np.isscalar(share) and 0 <= float(share) <= 2 else NEUROPIL
    out = Result(folder, "Suite2p", layer=images.layer)
    out.sources.append(_traces(folder / "F.npy", "Suite2p, brightness", lambda a, b: f[:, a:b][chosen].T, names, images, first=True))
    if (folder / "Fneu.npy").exists() and (around := load(folder / "Fneu.npy")).shape == f.shape:
        out.sources.append(_traces(folder / "Fneu.npy", f"Suite2p, without {share:g} of the neuropil", lambda a, b: (f[:, a:b] - share * around[:, a:b])[chosen].T, names, images))
    if (folder / "spks.npy").exists() and (spikes := load(folder / "spks.npy")).shape == f.shape:
        out.sources.append(_traces(folder / "spks.npy", "Suite2p, estimated spikes", lambda a, b: spikes[:, a:b][chosen].T, names, images))

    def cells():
        for name, k in zip(names, chosen):
            y, x = np.asarray(stat[k]["ypix"]), np.asarray(stat[k]["xpix"])
            there = (y >= 0) & (y < images.height) & (x >= 0) & (x < images.width)
            yield name, y[there], x[there]
    out.cells = cells
    return out


def is_caiman(path) -> bool:
    try:
        with foreign.open_h5(path) as f:
            return "estimates/A" in f and "estimates/C" in f
    except (OSError, ValueError):
        return False


def _caiman(path: Path, images: Images | None) -> Result:
    f = foreign.open_h5(path)
    try:
        e, a = f["estimates"], f["estimates/A"]
        dims = f["estimates/dims"] if "estimates/dims" in f and f["estimates/dims"].shape else f["dims"]
        dims, c = tuple(int(d) for d in dims[()]), e["C"]
        if len(dims) != 2:
            raise ValueError("CaImAn has found cells in volumes, which cannot be shown on images")
        _fits(images, dims, c.shape[1], "CaImAn")
        count = c.shape[0]
        start, rows, weight = a["indptr"][()], a["indices"], a["data"]
        if len(start) != count + 1 or count > MOST_CELLS or start[0] != 0 or (np.diff(start) < 0).any() or start[-1] > min(len(rows), len(weight)):
            raise ValueError("the cells of CaImAn contradict each other")
        chosen = np.arange(count)
        if "idx_components" in e and e["idx_components"].dtype.kind in "iu" and e["idx_components"].ndim == 1:  # those that were accepted
            chosen = np.unique(e["idx_components"][()])
            chosen = chosen[(chosen >= 0) & (chosen < count)]
        if not len(chosen):
            raise ValueError("CaImAn has found no cells")
    except KeyError as error:
        f.close()
        raise ValueError(f"{path.name} is no result of CaImAn: {error}") from None
    except (ValueError, OSError):
        f.close()
        raise
    images = Images(min(images.n, c.shape[1]), *(getattr(images, k) for k in ("height", "width", "fps", "layer", "layers")))
    names, out = [f"cell {k}" for k in chosen], Result(path, "CaImAn", layer=images.layer)
    for name, words in (("F_dff", "ΔF/F"), ("C", "without noise"), ("S", "estimated spikes")):
        if name in e and e[name].shape == c.shape:
            out.sources.append(_traces(path, f"CaImAn, {words}", lambda a, b, data=e[name]: data[:, a:b][chosen].T, names, images, first=not out.sources))

    def cells():
        for name, k in zip(names, chosen):
            of, w = rows[start[k]:start[k + 1]], weight[start[k]:start[k + 1]]
            order = np.argsort(-w)
            energy = np.cumsum(w[order] ** 2)
            kept = of[order][:int(np.searchsorted(energy, ENERGY * energy[-1])) + 1] if len(w) and energy[-1] > 0 else of[:0]
            kept = kept[(kept >= 0) & (kept < dims[0] * dims[1])]
            yield name, kept % dims[0], kept // dims[0]  # it counts line by line within each column
    out.cells = cells
    return out


def _around(images: Images | None, d) -> float:
    """When a result of Inscopix began, s from the first image. ValueError if it is of another recording: all files of a session have the same clock."""
    from .formats import inscopix
    if images is None:
        raise ValueError("it has cells, and the recording no images")
    if images.path is None or Path(images.path).suffix.lower() != ".isxd":
        raise ValueError("its cells can only be shown with the images in an .isxd: nothing says where they are in others")
    movie = inscopix.details(images.path)
    first, step = d.start - movie.start, max(movie.period, d.period if "timingInfo" in d.about else 0.0)
    if first < -step or d.end > movie.end + step:
        raise ValueError("it is of another time than these images")
    return first


def _inscopix(path: Path, images: Images | None) -> Result:
    from .formats import inscopix
    d, out = inscopix.details(path), Result(path, "Inscopix")
    first = _around(images, d)
    if d.kind == inscopix.EVENTS:
        rows = [Row(f"events of {name}", at + first, at + first) for name, at, _ in inscopix.values_of(path, d) if len(at)]
        if not rows:
            raise ValueError("it has no events")
        out.sources.append(counts_of(path, rows, "The events that Inscopix found in the cells", "Inscopix, events per second", (first, first + d.end - d.start)))
        out.sources[0].at_first = []
        return out
    if d.kind != inscopix.CELLS:
        raise ValueError("it holds no cells")
    names, state, (h, w), n = [str(c) for c in d.about["CellNames"]], d.about.get("CellStatuses") or [], d.shape, d.times
    one = 4 * (h * w + n)
    if not names or len(names) > MOST_CELLS or min(h, w, n) < 1 or d.size != one * len(names):
        raise ValueError("it has no cells" if not names else "its cells are written in a way that pyRIS does not know")
    chosen = [k for k in range(len(names)) if k >= len(state) or state[k] != 2]  # 0 accepted, 1 undecided, 2 rejected
    if not chosen:
        raise ValueError("all of its cells were rejected")
    movie = inscopix.details(images.path)
    where = []  # line, and pixel, of the cells below each one of the images: they can be cut to another size, and smaller
    for axis, count, of in (("y", images.height, h), ("x", images.width, w)):
        (begin, size), (cells_begin, cells_size) = movie.edges(axis), d.edges(axis)
        at = np.floor(((np.arange(count) + 0.5) * size + begin - cells_begin) / cells_size).astype(np.int64)
        if not ((at >= 0) & (at < of)).any():
            raise ValueError("its cells are outside of these images")
        where.append(np.where((at >= 0) & (at < of), at, -1))
    values = np.memmap(path, "<f4", "r", shape=(len(names), h * w + n))
    out.sources.append(Pieces(path, "Inscopix, cells", [(names[k], "") for k in chosen], 1.0, 1 / d.period, [Piece(n, first, lambda a, b: values[chosen, h * w + a:h * w + b].T)], np.float32,
                              words="By the clock of the microscope"))

    def cells():
        for k in chosen:
            light = np.nan_to_num(np.maximum(values[k, :h * w], 0))
            order = np.argsort(-light)
            energy = np.cumsum(light[order].astype(float) ** 2)
            if not energy[-1] > 0:
                continue
            cell = np.zeros((h + 1, w + 1), bool)  # the last line and pixel are outside
            cell[np.unravel_index(order[:int(np.searchsorted(energy, ENERGY * energy[-1])) + 1], (h, w))] = True
            yield names[k], *np.nonzero(cell[np.ix_(where[0], where[1])])
    out.cells = cells
    return out


# ---------------------------------------------------------------------- sorted units
def read_params(path) -> dict:
    """The settings in params.py of Phy: name = value in each line. It is not run."""
    path, out = Path(path), {}
    if path.stat().st_size > 1 << 20:
        raise ValueError("params.py is too long")
    text = path.read_text(encoding="utf-8", errors="replace")
    try:
        lines = ast.parse(text).body
    except (SyntaxError, ValueError, RecursionError, MemoryError) as error:
        raise ValueError(f"params.py cannot be read: {error}") from None
    for line in lines:
        if isinstance(line, ast.Assign) and len(line.targets) == 1 and isinstance(line.targets[0], ast.Name):
            value = line.value
            if isinstance(value, ast.Call) and len(value.args) == 1:  # Path("...")
                value = value.args[0]
            try:
                out[line.targets[0].id] = ast.literal_eval(value)
            except (ValueError, TypeError, SyntaxError, RecursionError, MemoryError):
                continue
    return out


def _raw_files(params: dict) -> list[str]:
    of = params.get("dat_path") or []
    return [str(p) for p in (of if isinstance(of, (list, tuple)) else [of]) if p]


def _tail(path, n: int) -> tuple:
    return tuple(p.lower() for p in PureWindowsPath(str(path)).parts[-n:])


def _is_same(named: str, path) -> bool:
    """The raw data that a result names. All those of Open Ephys are called continuous.dat: of these the folders must be the same, too."""
    own, n = Path(path), 1
    if own.name == "continuous.dat":
        n = min(4, len(PureWindowsPath(named).parts))  # recording1/continuous/<device>/continuous.dat
        if n < 2:
            return False
    return _tail(named, n) == _tail(own, n)


def _groups(folder: Path) -> dict[int, str]:
    """What the user or the program has called each unit. Phy keeps the user's word in cluster_group.tsv."""
    out: dict = {}
    for name in ("cluster_KSLabel.tsv", "cluster_group.tsv", "cluster_groups.csv"):
        if not (folder / name).exists():
            continue
        with open(folder / name, encoding="utf-8", errors="replace", newline="") as f:
            for row in list(csv.reader(f, delimiter="\t"))[1:]:
                if len(row) >= 2 and row[0].strip().isdecimal():
                    out[int(row[0])] = row[1].strip().lower()
    return out


def _electrodes(folder: Path, units, clusters, templates_of) -> dict[int, int]:
    """{unit: column of the raw data where its spikes are largest}"""
    try:
        templates, where = load(folder / "templates.npy"), np.asarray(load(folder / "channel_map.npy")).ravel()
        if templates.ndim != 3 or templates.shape[2] != len(where):
            return {}
        if (folder / "whitening_mat_inv.npy").exists() and (back := load(folder / "whitening_mat_inv.npy")).shape == (len(where),) * 2:
            back = np.asarray(back, float)
        else:
            back = np.eye(len(where))
        out = {}
        for u in units:
            most = np.bincount(np.asarray(templates_of[clusters == u][:5000], np.int64)).argmax()
            shape = np.asarray(templates[most], float) @ back
            out[u] = int(where[np.ptp(shape, axis=0).argmax()])
        return out
    except (OSError, ValueError, IndexError):
        return {}


def _of_samples(params: dict, own, sources) -> tuple[object, int]:
    """(the source with the raw data, how many samples were sorted before it)"""
    rate, count, named = float(params.get("sample_rate") or 0), int(params.get("n_channels_dat") or 0), _raw_files(params)
    if not 0 < rate < 1e9:
        raise ValueError("params.py does not say the sampling rate")
    fitting = [s for s in sources if abs(s.rate - rate) <= 0.01 * rate and s.signals()]
    for k, name in enumerate(named):
        source = next((s for s in fitting if _is_same(name, s.path) or Path(s.path).suffix.lower() == ".bin" and s.count == count and any(_is_same(name, f) for f in own)), None)
        if source is None:
            continue
        before = 0
        for other in named[:k]:
            try:
                beside = source.path.with_name(PureWindowsPath(other).name)
                before += beside.stat().st_size // (np.dtype(params.get("dtype", "int16")).itemsize * max(1, count))
            except (OSError, TypeError):
                raise ValueError(f"it was sorted together with {PureWindowsPath(other).name}, which is not there: nobody can tell where this recording begins") from None
        return source, before
    best = max(fitting, key=lambda s: len(s.signals()) and sum(map(len, s.signals().values())), default=None)
    if best is None:
        raise ValueError(f"it is of signals with {rate:g} samples per second, which the recording does not have")
    return best, 0


def is_sorted(folder) -> bool:
    folder = Path(folder)
    return (folder / "spike_times.npy").exists() and (folder / "params.py").exists() and any((folder / f"spike_{n}.npy").exists() for n in ("clusters", "templates"))


def _sorted(path: Path, own, sources) -> Result:
    folder = path if path.is_dir() else path.parent
    if not is_sorted(folder):
        raise ValueError(f"{folder.name} has no spikes of Kilosort or Phy: spike_times.npy, spike_clusters.npy and params.py")
    source, before = _of_samples(read_params(folder / "params.py"), own, sources)
    at = np.asarray(load(folder / "spike_times.npy")).ravel()
    has = {n: np.asarray(load(folder / f"spike_{n}.npy")).ravel() for n in ("clusters", "templates") if (folder / f"spike_{n}.npy").exists()}
    clusters = has.get("clusters", has.get("templates"))
    if len(clusters) != len(at) or at.dtype.kind not in "iuf" or clusters.dtype.kind not in "iu":
        raise ValueError("the files of the spikes contradict each other")
    at = at.astype(float) - before
    here = (at >= 0) & (at < source.samples)
    if not here.any():
        raise ValueError("none of its spikes is within the recording")
    clusters, times = clusters[here].astype(np.int64), np.asarray(source.time(at[here]), float)
    groups, units = _groups(folder), np.unique(clusters)
    units = [int(u) for u in units if groups.get(int(u)) != "noise"]
    units.sort(key=lambda u: (GROUPS.index(g) if (g := groups.get(u, "")) in GROUPS else len(GROUPS), u))
    if not units or len(units) > MOST_CELLS:
        raise ValueError("it has no units")
    electrodes = _electrodes(folder, units, clusters, has["templates"][here]) if "templates" in has and len(has["templates"]) == len(here) else {}
    order = np.lexsort((times, clusters))
    clusters, times = clusters[order], times[order]
    rows = []
    for u in units:
        a, b = np.searchsorted(clusters, u, "left"), np.searchsorted(clusters, u, "right")
        k = electrodes.get(u)
        name = " ".join(filter(None, (f"unit {u}", groups.get(u))))
        rows.append(Row(name + (f", {source.channels[k][0]}" if k is not None and 0 <= k < source.count else ""), times[a:b], times[a:b]))
    program = "Phy" if (folder / ".phy").exists() or (folder / "phy.log").exists() else "Kilosort"
    counts = counts_of(folder / "spike_times.npy", rows, f"The spikes that {program} found in {source.label or source.kind}", f"{program}, spikes per second", source.span)
    counts.at_first = []
    return Result(folder, program, [counts])


# ---------------------------------------------------------------------- which belong to a recording
def is_result(path) -> bool:
    """A file or a folder that open_result() can try."""
    path = Path(path)
    if path.suffix.lower() in (".hdf5", ".h5"):
        return is_caiman(path)
    if path.suffix.lower() == ".isxd":
        return _of_inscopix(path)
    folder = path if path.is_dir() else path.parent
    return path.is_dir() and (is_sorted(path) or (path / "stat.npy").exists() or any(path.glob("plane*/stat.npy")) or any(path.glob("suite2p/plane*/stat.npy"))) or \
        path.name in ("stat.npy", "ops.npy", "F.npy", "iscell.npy", "spks.npy", "Fneu.npy") and (folder / "stat.npy").exists() or \
        path.name in ("params.py", "spike_times.npy", "spike_clusters.npy", "spike_templates.npy", "cluster_group.tsv") and is_sorted(folder)


def _of_inscopix(path) -> bool:
    from .formats import inscopix
    return inscopix.kind(path) in (inscopix.CELLS, inscopix.EVENTS)


def words_of(path) -> str:
    path = Path(path)
    if path.suffix.lower() == ".isxd":
        return "Inscopix"
    return "CaImAn" if path.suffix.lower() in (".hdf5", ".h5") else "Kilosort, Phy" if is_sorted(path if path.is_dir() else path.parent) else "Suite2p"


def open_result(path, images: Images | None, sources, own=()) -> Result:
    """own: files of the recording. OSError or ValueError if it cannot be read, or is of another recording."""
    path = Path(path)
    try:
        if path.suffix.lower() in (".hdf5", ".h5"):
            return _caiman(path, images)
        if path.suffix.lower() == ".isxd":
            return _inscopix(path, images)
        return _sorted(path, own, sources) if is_sorted(path if path.is_dir() else path.parent) else _suite2p(path, images)
    except (KeyError, TypeError, IndexError, OverflowError, AttributeError, ZeroDivisionError) as error:  # something in the files is not what it should be
        raise ValueError(f"{path.name} is damaged, or of another version: {type(error).__name__} {foreign.words(error)}") from error


def _places(folders, base: str) -> list[Path]:
    """The folders of the recording, and those below them that are called as programs of analysis call theirs, or as the recording."""
    out, stem = [], base.split(".")[0].lower()
    level = [Path(f) for f in dict.fromkeys(folders)]
    for deep in range(DEEP):
        out += level
        below = []
        for folder in level:
            try:
                with os.scandir(folder) as entries:
                    below += [Path(e.path) for e in entries if (FOLDERS.search(e.name) or len(stem) > 3 and e.name.lower().startswith(stem)) and not e.name.startswith(".") and e.is_dir(follow_symlinks=False)]
            except OSError:
                continue
        level = sorted(below)
        if len(out) + len(level) > MOST_FOLDERS:
            break
    return out


def find(folders, base: str, images: Images | None, sources, own=()) -> list[Path]:
    """The results that lie beside a recording and belong to it. own: its files."""
    out = []
    for folder in _places(folders, base):
        try:
            if is_sorted(folder):
                if any(s.signals() for s in sources) and _names(folder, own, sources):
                    out.append(folder)
            elif images and (folder / "stat.npy").exists() and re.fullmatch(r"plane\d+", folder.name):
                if images.layers < 2 or folder.name == f"plane{images.layer}":
                    if _names_images(folder, base) is not False:
                        _suite2p(folder, images)
                        out.append(folder)
            elif images:
                out += [p for p in sorted(folder.glob("*.hdf5"))[:50] if is_caiman(p) and _opens(p, images)]
                if images.path and Path(images.path).suffix.lower() == ".isxd":
                    out += [p for p in sorted(folder.glob("*.isxd"))[:500] if _of_inscopix(p) and _opens(p, images)]
        except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError):
            continue  # of another recording, or none at all
    return out


def _opens(path, images) -> bool:
    try:
        open_result(path, images, ())
    except (OSError, ValueError):
        return False
    return True


def _names(folder: Path, own, sources) -> bool:
    """The sorted raw data are those of the recording. If they were prepared before and have another name: the units lie in the folder of the recording, and in that is only this one."""
    named = _raw_files(read_params(folder / "params.py"))
    files = [*own, *(s.path for s in sources)]
    if any(_is_same(n, f) for n in named for f in files):
        return True
    about = next((Path(f) for f in own if Path(f).name == "structure.oebin"), None)
    return about is not None and folder.is_relative_to(about.parent)


def _names_images(folder: Path, base: str) -> bool | None:
    """Suite2p says which files it has read. None: it does not, or by names that say nothing here. False: they are those of another recording beside this one."""
    ops = load(folder / "ops.npy")
    names = [PureWindowsPath(str(p)).name for p in ops.get("filelist", ())][:10_000] if isinstance(ops, dict) else []
    if not names:
        return None
    if any(n == base or n.startswith(base.split(".")[0]) for n in names):
        return True
    top = next((p for p in folder.parents if p.name.lower() != "suite2p"), folder)
    return False if any((top / n).exists() for n in names[:20]) else None
