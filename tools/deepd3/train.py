"""Trains a DeepD3 network further with the images of simulate.py, so that it learns how the microscope of the lab shows spines.

    python train.py DeepD3_32F.h5 simulated_folder out.onnx [--depths 3] [--minutes 120] [--also other_folder ...] [--try other_folder]
                    [--judged folder answers.json] [--only-judged]

out.onnx is ready for the 3D view of pyRIS (Playback, z series). Beside it: out.pt with the weights, to go on from (in place of the .h5), and
out.json with the numbers.

--depths 3: the network gets each depth together with the one above and the one below. The first layers are widened so that it answers at first
exactly as before, from the middle depth alone. The last tenth of the scenes is not trained with: the program says how many of their spines are
found before and after, at the same share of wrong marks.

--also: more folders of simulate.py, or of implant.py, whose images are real but for the spines. Each has the same share of every batch.
--try: a folder of implant.py with recordings that are not trained with. The program says how many of the added spines are found before and after, at as
many marks in the same images without them as the first network sets from 0.6 on.

--judged folder answers.json: a quarter of the examples are places in real recordings of which a person has said if they show a spine (candidates.py). At
these places the network learns the answer; elsewhere in the same images it has to stay as it was, because nobody has said what is there. Best with a
trained .pt, --minutes 15 and --rate 1e-4. --leave-out name: recordings that are kept for the test, besides those that candidates.py was told.
--judged can be given again, for the places that again.py --judged writes: spines that are there on other days, too. All folders have the same share.
--only-judged: nothing but these places. So also the public network can learn from real images what it does not see in them yet, and stays as it is
elsewhere, for example: python train.py DeepD3_32F.h5 simulated_folder out.onnx --depths 1 --only-judged --judged ... --minutes 15 --rate 1e-4

Needs: torch, numpy, scipy, h5py, onnx, onnxruntime (and onnxscript with newer versions of torch), no TensorFlow. For an older graphics card
(GTX 10..) a version of torch for CUDA 11.8: uv pip install torch==2.5.1 --index-url https://download.pytorch.org/whl/cu118

The network is that of DeepD3 (github.com/ankilab/DeepD3, deepd3/model/builder.py), Fernholz et al., PLoS Comput. Biol. 2024.
"""

import argparse
import copy
import json
import time
from pathlib import Path

import h5py
import numpy as np
import torch
from scipy import ndimage
from torch import nn
from torch.nn import functional as F

PX, SIDE, BATCH = 0.135, 128, 32
LEVELS = 4


class Layer(nn.Module):
    """Convolution, normalization, something added, activation."""

    def __init__(self, before: int, after: int):
        super().__init__()
        self.conv = nn.Conv2d(before, after, 3, padding=1, bias=False)
        self.norm = nn.BatchNorm2d(after, eps=1e-3, momentum=0.01)

    def forward(self, x, add=0):
        return F.silu(self.norm(self.conv(x)) + add)


class Network(nn.Module):
    """[n, depths, y, x], -1 to 1, to the probabilities (dendrites, spines) [n, 2, y, x] of the middle depth. The names are those of DeepD3."""

    def __init__(self, filters: int, depths: int):
        super().__init__()
        self.filters, self.depths = filters, depths
        parts, before = {}, depths
        for i in range(LEVELS):
            n = filters * 2 ** i
            parts[f"enc_layer{i}_identity"] = nn.Conv2d(before, n, 1, bias=False)
            parts[f"enc_layer{i}_conv1"], parts[f"enc_layer{i}_conv2"] = Layer(before, n), Layer(n, n)
            before = n
        parts["latent_conv"] = Layer(before, 2 * before)
        for what in ("dendrites", "spines"):
            below = 2 * before
            for i in range(LEVELS, 0, -1):
                n = filters * 2 ** (i - 1)
                parts[f"{what}_dec_layer{i}_conv1"], parts[f"{what}_dec_layer{i}_conv2"] = Layer(below + n, n), Layer(n, n)
                below = n
            parts[what] = nn.Conv2d(below, 1, 1)
        self.parts = nn.ModuleDict(parts)

    def forward(self, x):
        p, beside, out = self.parts, [], []
        for i in range(LEVELS):
            x = p[f"enc_layer{i}_conv2"](p[f"enc_layer{i}_conv1"](x), p[f"enc_layer{i}_identity"](x))
            beside.append(x)
            x = F.max_pool2d(x, 2)
        x = p["latent_conv"](x)
        for what in ("dendrites", "spines"):
            y = x
            for i in range(LEVELS, 0, -1):
                y = torch.cat([F.interpolate(y, scale_factor=2.0, mode="nearest"), beside[i - 1]], 1)
                y = p[f"{what}_dec_layer{i}_conv2"](p[f"{what}_dec_layer{i}_conv1"](y))
            out.append(p[what](y))
        return torch.sigmoid(torch.cat(out, 1))


def of_keras(path: Path, depths: int) -> Network:
    """A network that was trained in DeepD3 (.h5). Of several depths it uses only the middle one until it has learned more."""
    found = {}
    with h5py.File(path, "r") as f:
        f.get("model_weights", f).visititems(lambda name, x: found.update({tuple(name.split("/")[-2:]): x[()]}) if isinstance(x, h5py.Dataset) else None)

    def take(layer, kind):
        if (layer, f"{kind}:0") not in found:
            raise SystemExit(f"{path.name} is not a network of DeepD3 as it is made now: no {layer} {kind}. It has: {', '.join(sorted({a for a, _ in found}))}")
        return torch.from_numpy(found[layer, f"{kind}:0"].astype(np.float32))
    net = Network(take("enc_layer0_conv1", "kernel").shape[3], depths)

    def put(conv, layer):
        kernel = take(layer, "kernel").permute(3, 2, 0, 1)
        if conv.weight.shape[1] != kernel.shape[1]:  # it sees the image: the depths beside have no weight yet
            wide = torch.zeros_like(conv.weight)
            wide[:, depths // 2] = kernel[:, 0]
            kernel = wide
        conv.weight.data.copy_(kernel)
    for name, part in net.parts.items():
        if isinstance(part, Layer):
            put(part.conv, name)
            for mine, kind in ((part.norm.weight, "gamma"), (part.norm.bias, "beta"), (part.norm.running_mean, "moving_mean"), (part.norm.running_var, "moving_variance")):
                mine.data.copy_(take(name + "_BN", kind))
        else:
            put(part, name)
            if part.bias is not None:
                part.bias.data.copy_(take(name, "bias"))
    return net


class ForPyris(nn.Module):
    """With images [n, y, x, depths], and each answer [n, y, x, 1], as in the files that export_model.py makes."""

    def __init__(self, net):
        super().__init__()
        self.net = net

    def forward(self, image):
        both = self.net(image.permute(0, 3, 1, 2))
        return both[:, 0:1].permute(0, 2, 3, 1), both[:, 1:2].permute(0, 2, 3, 1)


def write_onnx(net: Network, path: Path, about: dict) -> float:
    """Gives how far its probabilities are from those of torch."""
    import onnx
    import onnxruntime
    net = net.cpu().eval()
    x = torch.rand(2, SIDE, SIDE, net.depths) * 2 - 1
    any_size = {0: "n", 1: "y", 2: "x"}
    torch.onnx.export(ForPyris(net).eval(), (x,), str(path), input_names=["image"], output_names=["dendrites", "spines"], opset_version=18,
                      dynamic_axes={k: any_size for k in ("image", "dendrites", "spines")}, dynamo=False)
    made = onnx.load(str(path))
    onnx.helper.set_model_props(made, {k: str(v) for k, v in about.items()})
    onnx.save(made, str(path))
    session, worst = onnxruntime.InferenceSession(str(path), providers=["CPUExecutionProvider"]), 0.0
    for shape in ((2, SIDE, SIDE), (1, 2 * SIDE, SIDE + 32)):
        x = torch.rand(*shape, net.depths) * 2 - 1
        with torch.no_grad():
            want = ForPyris(net)(x)
        worst = max(worst, *(float(np.abs(a - b.numpy()).max()) for a, b in zip(session.run(["dendrites", "spines"], {"image": x.numpy()}), want)))
    return worst


def examples(images, scene, depth, depths):
    """[example, depths, y, x], 0 to 1. Beyond the first and the last depth: that depth again, as pyRIS does it."""
    n = images.shape[1]
    return np.stack([images[scene, np.clip(depth + d, 0, n - 1)] for d in range(-(depths // 2), depths // 2 + 1)], 1).astype(np.float32)


def loss(marks, got):
    """marks: 0 no, 1 yes, 2 nobody can tell, which counts neither way."""
    known, want, got = marks != 2, (marks == 1).float(), got.clamp(1e-5, 1 - 1e-5)
    entropy = -((4 * want * got.log() + (1 - want) * (1 - got).log()) * known).mean((0, 2, 3))
    got = got * known
    dice = 1 - (2 * (want * got).sum((0, 2, 3)) + 1) / ((want + got).sum((0, 2, 3)) + 1)
    return (entropy + dice).sum()


def tops(p, dz):
    """The marks in a volume [depth, y, x] of probabilities: how high, and where in µm (z, y, x)."""
    q = ndimage.gaussian_filter(p, (0, 1, 1))
    at = np.argwhere((q == ndimage.maximum_filter(q, (3, 5, 5))) & (q > 0.03))
    return q[tuple(at.T)], (at + 0.5) * [dz, PX, PX]


def inside(c, deep, dz):
    """Not at the edge of the field."""
    return (c[:, 0] > 0.75 * dz) & (c[:, 0] < deep - 0.75 * dz) & (c[:, 1:3] > 0.8).all(1) & (c[:, 1:3] < SIDE * PX - 0.8).all(1)


def away(true, c, dz):
    """µm sideways from a mark to each spine, and far more if they are more than one depth apart."""
    return np.hypot(true[:, 1] - c[1], true[:, 2] - c[2]) + 1e3 * (np.abs(true[:, 0] - c[0]) > dz + 0.01)


def seen(spines):
    """1: can be seen, 0.5: nobody can tell, 0: cannot be seen. In older files all count."""
    return spines[:, 9] if spines.shape[1] > 9 else np.ones(len(spines))


def found(p, spines, dz, share=0.7):
    """p [scene, depth, y, x]: probability of spines. The share of the true spines that is found if 0.7 of the marks are right, and the limit for it.
    A mark is right within 0.5 µm sideways and one depth. Spines at the edge of the field, and those of which nobody can tell, count neither way."""
    marks, hit = [], []
    deep = p.shape[1] * dz
    for k, one in enumerate(p):
        true = spines[(spines[:, 8] == k) & (seen(spines) > 0)]
        v, c = tops(one, dz)
        ok, got = inside(true, deep, dz) & (seen(true) == 1), np.zeros(len(true))
        for j in np.argsort(-v):
            far = away(true, c[j], dz)
            near = np.flatnonzero(far < 0.5)
            free = near[got[near] == 0]
            if len(free):
                i = free[far[free].argmin()]
                got[i] = v[j]
                if ok[i]:
                    marks.append((v[j], 1))
            elif not len(near) and inside(c[j][None], deep, dz)[0]:
                marks.append((v[j], 0))
        hit.append(got[ok])
    hit, marks = np.concatenate(hit), np.array(sorted(marks, reverse=True)).reshape(-1, 2)
    right = np.cumsum(marks[:, 1]) / np.arange(1, len(marks) + 1)
    good = np.flatnonzero(right >= share)
    limit = float(marks[good[-1], 0]) if len(good) else 1.1
    return {"found": round(float((hit >= limit).mean()), 3), "limit": round(limit, 3), "mean precision": round(float((right * marks[:, 1]).sum() / len(hit)), 3),
            "spines": len(hit)}


def added(p, plain, spines, dz):
    """p, plain [scene, depth, y, x]: probability of spines in images with added spines and in the same without them. Gives how high the mark at each added
    spine is in both (0: none), and how high all marks in the images without them are."""
    deep, there, before, others = p.shape[1] * dz, [], [], []
    for k in range(len(p)):
        true = spines[(spines[:, 8] == k) & (seen(spines) == 1)]
        true = true[inside(true, deep, dz)]
        (v, c), (u, d) = tops(p[k], dz), tops(plain[k], dz)
        others.append(u[inside(d, deep, dz)])
        for one in true:
            there.append(max(v[away(c, one, dz) < 0.5], default=0.0))
            before.append(max(u[away(d, one, dz) < 0.5], default=0.0))
    return np.array(there), np.array(before), np.concatenate(others)


class Judged:
    """Places in real recordings, and what a person or other days have said about them. sets: [(folder, answers)]."""

    def __init__(self, sets, leave_out=()):
        self.places, self.images, yes, self.of = [], {}, [], []
        for number, (folder, answers) in enumerate(sets):
            said = {k: v["answer"] if isinstance(v, dict) else v for k, v in json.loads(answers.read_text(encoding="utf-8")).items()}
            here = [p for p in json.loads((folder / "candidates.json").read_text(encoding="utf-8"))["places"]
                    if said.get(p["id"]) in ("yes", "no") and not p["test"] and not any(name in p["recording"] for name in leave_out)]
            some = [said[p["id"]] == "yes" for p in here]
            if not 5 <= sum(some) <= len(some) - 5:
                raise SystemExit(f"{folder}: at least 5 spines and 5 places without one have to be judged")
            self.images |= {(number, name): np.load(folder / f"{name}.npy", mmap_mode="r") for name in {p["recording"] for p in here}}
            self.places += here
            yes += some
            self.of += [number] * len(here)
        self.yes, self.of = np.array(yes, bool), np.array(self.of)

    def some(self, rng, n, depths):
        """Images [n, depths, y, x] from 0 to 1, how far each pixel is from the place [n, y, x], and if it is a spine [n]: as many that are as others."""
        x, far = np.empty((n, depths, SIDE, SIDE), np.float32), np.empty((n, SIDE, SIDE), np.float32)
        sets = self.of.max() + 1
        which = [rng.choice(np.flatnonzero((self.yes == bool(k % 2)) & (self.of == k // 2 % sets))) for k in range(n)]
        for k, i in enumerate(which):
            a, (z, *at) = self.images[self.of[i], self.places[i]["recording"]], self.places[i]["voxel"]
            corner = np.clip(np.round(np.array(at) - rng.uniform(20, SIDE - 20, 2)).astype(int), 0, np.array(a.shape[1:]) - SIDE)
            tile = a[:, corner[0]:corner[0] + SIDE, corner[1]:corner[1] + SIDE].astype(np.float32)
            tile = tile[np.clip(int(round(z)) + np.arange(depths) - depths // 2, 0, len(a) - 1)] - tile.min(), max(float(np.ptp(tile)), 1e-6)
            x[k] = tile[0] / tile[1]  # darkest and brightest of all depths, as pyRIS does it
            far[k] = np.hypot(*(np.arange(SIDE)[s] - v for s, v in zip(((slice(None), None), (None, slice(None))), np.array(at) - corner)))
        return x, far, self.yes[which]


def judged_loss(got, before, far, yes):
    """got, before: [n, (dendrite, spine), y, x] now and at the start. A spine has to be marked within 0.35 µm; where there is none, nothing there may be."""
    got, here = got.clamp(1e-5, 1 - 1e-5), far <= 0.35 / PX
    spine = -(got[:, 1] * here).amax((1, 2)).clamp(min=1e-5).log()
    none = -((1 - got[:, 1]).log() * here).sum((1, 2)) / here.sum((1, 2))
    stay = -(before * got.log() + (1 - before) * (1 - got).log())
    return torch.where(yes, spine, none).mean() + (stay * (far > 0.9 / PX)[:, None]).mean((0, 2, 3)).sum()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("network", type=Path, help=".h5 of DeepD3, or .pt of this program")
    p.add_argument("simulated", type=Path)
    p.add_argument("out", type=Path, help="name.onnx")
    p.add_argument("--also", type=Path, nargs="*", default=[], help="more folders of the same kind, or of implant.py")
    p.add_argument("--try", type=Path, dest="tried", help="folder of implant.py with recordings that are kept for the test")
    p.add_argument("--depths", type=int, default=3, choices=(1, 3, 5))
    p.add_argument("--minutes", type=float, default=120)
    p.add_argument("--z", type=float, default=2.0, help="µm from one depth to the next in the simulated images")
    p.add_argument("--rate", type=float, default=5e-4)
    p.add_argument("--judged", type=Path, nargs=2, action="append", metavar=("folder", "answers"), help="of candidates.py, or of again.py --judged")
    p.add_argument("--only-judged", action="store_true", help="learn at the judged places alone")
    p.add_argument("--leave-out", nargs="*", default=[], help="parts of names of recordings")
    p.add_argument("--seed", type=int, default=0)
    a = p.parse_args()
    if a.out.suffix != ".onnx" or a.out.exists():
        p.error(f"{a.out} has to be a new file that ends in .onnx")
    if a.only_judged and not a.judged:
        p.error("--only-judged needs --judged")
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print("calculated on:", torch.cuda.get_device_name() if device.type == "cuda" else "the processor, this will take long", flush=True)
    torch.manual_seed(a.seed)
    folders = [a.simulated, *a.also]
    images, masks = ([np.load(f / f"{n}.npy", mmap_mode="r") for f in folders] for n in ("images", "masks"))
    spines = np.load(a.simulated / "spines.npy")
    cut = int(0.9 * len(images[0]))
    if a.network.suffix == ".pt":
        kept = torch.load(a.network, map_location="cpu", weights_only=True)
        net = Network(kept["filters"], kept["depths"])
        net.load_state_dict(kept["weights"])
        a.depths = net.depths
    else:
        net = of_keras(a.network, a.depths)
    net.to(device)
    adam = torch.optim.Adam(net.parameters(), lr=a.rate)
    judged = Judged(a.judged, a.leave_out) if a.judged else None
    simulated, more = (0, BATCH) if a.only_judged else (BATCH, BATCH // 3)
    if judged:
        first = copy.deepcopy(net).eval()
        print(f"{judged.yes.sum()} judged spines and {(~judged.yes).sum()} places without one, of {len(judged.images)} recordings", flush=True)

    @torch.no_grad()
    def answers(some, scenes):
        """Spines in scenes: [(as they are, mean of what it says to them and to their mirror images), scene, depth, y, x]. The mean is less a matter of luck."""
        net.eval()
        n, out = some.shape[1], []
        for s in scenes:
            x = torch.from_numpy(examples(some, np.repeat(s, n), np.arange(n), a.depths) * 2 - 1).to(device)
            all_four = [net(x.flip(axes) if axes else x)[:, 1].flip([v - 1 for v in axes]).cpu().numpy() for axes in ([], [2], [3], [2, 3])]
            out.append((all_four[0], np.mean(all_four, 0)))
        return np.stack(out, 1)
    kept_marks = {}

    def test():
        part = np.arange(cut, min(len(images[0]), cut + 200))
        mine = spines[np.isin(spines[:, 8], part)].copy()
        mine[:, 8] -= cut
        plain, mean = answers(images[0], part)
        out = {**found(plain, mine, a.z), "with mirror images": found(mean, mine, a.z)}
        if a.tried:
            with_them, without = (np.load(a.tried / f"{n}.npy", mmap_mode="r") for n in ("images", "plain"))
            scenes, there = np.arange(min(400, len(with_them))), np.load(a.tried / "spines.npy")
            for how, p, q in zip(("in real images", "in real images, with mirror images"), answers(with_them, scenes), answers(without, scenes)):
                high, before, others = added(p, q, there, a.z)
                kept_marks.setdefault(how, max(1, int((others >= 0.6).sum())))  # of the first network
                limit = float(np.sort(others)[::-1][min(kept_marks[how], len(others)) - 1]) if len(others) else 0.03
                out[how] = {"added spines found": round(float((high >= limit).mean()), 3), "marks there without them": round(float((before >= limit).mean()), 3),
                            "limit": round(limit, 3), "spines": len(high), "marks per scene": round(float((others >= limit).sum() / len(scenes)), 2)}
        return out
    says = {"before": test()}
    print("before:", json.dumps(says["before"]), flush=True)
    rng, start, k, values = np.random.default_rng(a.seed), time.time(), 0, []
    told = start
    net.train()
    if judged:  # few examples, and two kinds of images in a batch: the usual brightness of the layers stays as it was learned
        for part in net.modules():
            if isinstance(part, nn.BatchNorm2d):
                part.eval()
    while (done := (time.time() - start) / 60 / a.minutes) < 1:
        for g in adam.param_groups:
            g["lr"] = a.rate * min(1, (k + 1) / 200) * (0.5 + 0.5 * np.cos(np.pi * done)) + 1e-6
        x, y = [], []
        for f, many in enumerate(np.bincount((np.arange(simulated) + k) % len(folders), minlength=len(folders))):  # each folder has its share of the batch
            s, d = np.sort(rng.integers(0, cut if f == 0 else len(images[f]), many)), rng.integers(0, images[f].shape[1], many)
            x.append(examples(images[f], s, d, a.depths)), y.append(masks[f][s, d].astype(np.float32))
        x, y = np.concatenate(x), np.concatenate(y)
        x = np.minimum(x * np.exp(rng.uniform(np.log(0.1), np.log(1.5), (simulated, 1, 1, 1))), 1).astype(np.float32)  # a dim one beside a bright one, and too bright
        x, y = torch.from_numpy(x).to(device) * 2 - 1, torch.from_numpy(y).to(device)
        if judged:
            real, far, yes = (torch.from_numpy(v).to(device) for v in judged.some(rng, more, a.depths))
            x = torch.cat([x, real * 2 - 1])
        for axis in (2, 3):
            if rng.random() < 0.5:
                x, y = x.flip(axis), y.flip(axis)
                far = far.flip(axis - 1) if judged else None
        if rng.random() < 0.5:
            x = x.flip(1)  # from below
        adam.zero_grad(set_to_none=True)
        got = net(x)
        value = loss(y, got[:simulated]) if simulated else 0
        if judged:
            with torch.no_grad():
                before = first(x[simulated:])
            value = value + judged_loss(got[simulated:], before, far, yes)
        value.backward()
        adam.step()
        values.append(value.detach())
        k += 1
        if time.time() - told > 60:
            told = time.time()
            print(f"{(told - start) / 60:.0f} min, {k} steps, loss {float(torch.stack(values[-200:]).mean()):.3f}", flush=True)
    says["after"] = test()
    print("after:", json.dumps(says["after"]), flush=True)
    about = {"made_by": "pyRIS tools/deepd3", "um_per_px": PX, "um_per_z": a.z, "depths": a.depths, "trained_as": a.network.name}
    if judged:
        about["judged_places"] = len(judged.yes)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    torch.save({"filters": net.filters, "depths": net.depths, "weights": {name: v.cpu() for name, v in net.state_dict().items()}}, a.out.with_suffix(".pt"))
    off = write_onnx(net, a.out, about)
    a.out.with_suffix(".json").write_text(json.dumps({**says, **about, "steps": k, "minutes": a.minutes, "difference of the .onnx": off}, indent=1))
    print(f"{a.out}: at most {off:.1e} from the probabilities of torch")


if __name__ == "__main__":
    main()
