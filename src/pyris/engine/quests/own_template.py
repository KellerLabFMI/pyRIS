"""The template from which the code of a quest begins (quest.py, see own.py). What it does by itself is simple, but it works: so there is something to change.
It is given out as text only; pyRIS never runs it from here."""

HEAD = '''"""Code of the quest "TITLE" in pyRIS.

pyRIS calls these functions, if they are here. What is not here, pyRIS does in its own way:

  images(file)                   the images of one file
  propose(image, network)        what is proposed in an image, before somebody answers
  train(labels, old, new, say)   trains your network with the answers; propose() is needed too then, because only you know how to use this network

images() and propose() run in a process that pyRIS starts for new images, with the packages of pyRIS (numpy, scipy, tifffile, h5py ...). train() runs in the
environment for the training (PyTorch, onnx, numpy, scipy ...). Both processes are ended at once when this computer begins to record, so write files only into
the folder `new`, and never change the images. pyRIS asks once on each computer whether this code may run, and again after each change.
"""

from pathlib import Path

import numpy as np

'''

IMAGES = '''
def images(file):
    """Gives (yield) the images of one file, one after the other: arrays [line, pixel], or [line, pixel, 3] in colour, which become grey.
    Which files come is said in quest.yaml (files). For another question or other answers for one image, give a dict in place of the array:
        {"image": a, "question": "Is the left one larger?"CHOICES}"""
    data = np.load(file, allow_pickle=False)
    yield from data if data.ndim == 3 else [data]

'''

# choose an answer
SMALL = '''
def _small(image):
    """16 x 16 numbers that say how the image looks, whatever its size and brightness."""
    y, x = (np.linspace(0, n - 1, 16).astype(int) for n in image.shape)
    a = image[np.ix_(y, x)].astype(float).ravel()
    return (a - a.mean()) / (a.std() + 1e-6)

'''

CHOICE = '''
def propose(image, network):
    """(one of the answers, how sure 0 to 1), or None. network: the file that train() has made last; None: there is none yet."""
    if network is None:
        return None
    with open(network, "rb") as f, np.load(f, allow_pickle=False) as known:
        away = np.linalg.norm(known["means"] - _small(image), axis=1)
        likely = np.exp(-(away - away.min()))
        return str(known["choices"][away.argmin()]), float(likely.max() / likely.sum())

'''

CHOICE_ALONE = '''
def propose(image, network):
    """(one of the answers, how sure 0 to 1), or None. network: the file that the training has made last; None: there is none yet."""
    from pyris.engine.quests.choice import Network
    return Network(network)(image) if network else None  # as pyRIS does it by itself

'''

TRAIN_CHOICE = '''
def train(labels, old, new, say):
    """labels: folder with the questions and answers; old: the network that is in use, or None; new: folder for the new one, network.onnx. It may have any
    content that propose() can read. say(step, steps, words) shows how far it is.
    Gives the name of the file, and how many images the old and the new network answer rightly, in images that were not trained with."""
    from pyris.engine.quests import files, networks
    seen = [(q.place or q.recording, np.asarray(q.image[0]), a[0].chosen) for q, a in files.answered(labels.parent, labels.name) if a[0].chosen]
    apart = networks.kept_apart(place for place, _, _ in seen)  # one of five places is never trained with
    choices = sorted({chosen for place, _, chosen in seen if place not in apart})
    means = []
    for k, choice in enumerate(choices):
        say(k + 1, len(choices), choice)
        means.append(np.mean([_small(image) for place, image, chosen in seen if place not in apart and chosen == choice], axis=0))
    Path(new).mkdir(parents=True, exist_ok=True)
    with open(Path(new) / "network.onnx", "wb") as f:
        np.savez(f, means=np.array(means), choices=np.array(choices))

    def tested(network):
        test = [(image, chosen) for place, image, chosen in seen if place in apart]
        right = sum((propose(image, network) or ("",))[0] == chosen for image, chosen in test)
        return {"right": right, "missed": len(test) - right, "wrong": 0}
    return {"network": "network.onnx", "old": tested(old), "new": tested(Path(new) / "network.onnx")}
'''

# place points
POSE = '''
def propose(image, network):
    """{name of a point: (line, pixel, how sure 0 to 1)}. Those that are left out are asked for without a proposal.
    network: the file that the training has made last (.onnx); None: there is none yet."""
    y, x = np.unravel_index(np.argmax(image), image.shape)  # only as an example: the brightest place
    return {"POINT": (y, x, 0.5)}

'''

# outline objects
CELLS = '''
def propose(image, network):
    """[line, pixel] with 0 where nothing is, 1 in the first object, 2 in the second one ...
    network: the file that the training has made last (.onnx); None: there is none yet."""
    from scipy import ndimage
    smooth = ndimage.gaussian_filter(image.astype(float), 2)  # only as an example: all that is much brighter than the rest
    return ndimage.label(smooth > smooth.mean() + 2 * smooth.std())[0]

'''

# place a template
PLACE = '''
def propose(image, network):
    """Where the template lies: the five numbers of pyris.engine.quests.template, or None. network: the file that the training has made last; None: there is none yet."""
    from pyris.engine.quests.placing import Network
    found = Network(network)(image) if network else None  # as pyRIS does it by itself
    return found.placed if found and found.good else None

'''

TRAIN = '''
def train(labels, old, new, say):
    """labels: folder with the questions and answers; old: the network that is in use, or None; new: folder for the new one, network.onnx. It may have any
    content that propose() can read. say(step, steps, words) shows how far it is.
    Gives the name of the file, and what the old and the new network find in images that were not trained with: right, missed, and wrong (where nothing is)."""
    from pyris.engine.quests import files, networks
    seen = [(q.place or q.recording, q.image[0], a[0]) for q, a in files.answered(labels.parent, labels.name)]
    apart = networks.kept_apart(place for place, _, _ in seen)  # one of five places is never trained with
    learn = [(image, answer) for place, image, answer in seen if place not in apart]
    test = [(image, answer) for place, image, answer in seen if place in apart]
    # of each answer: WHAT
    raise ValueError(f"The training is not written yet: {len(learn)} images to learn from, {len(test)} to compare with")
    return {"network": "network.onnx", "old": {"right": 0, "missed": 0, "wrong": 0}, "new": {"right": 0, "missed": 0, "wrong": 0}}
'''
WHAT = {"pose": "parts, the names of the points; places, their (line, pixel); said, files.YES for those that can be seen",
        "cells": "marks, the numbered outlines; whole, True if nothing is missing; left_out, where the person could not tell",
        "place": "placed, the five numbers that say where the template lies (pyris.engine.quests.template); empty if the person could not tell"}
PARTS = ("images", "propose", "train")


def code_template(kind: str, title: str, parts=PARTS, point: str = "point") -> str:
    """parts: which functions it has. Who trains has to propose, too."""
    parts = {*parts, *(("propose",) if "train" in parts else ())}
    out = HEAD.replace("TITLE", " ".join(title.replace("\\", " ").replace('"', "'").split()))
    if "images" in parts:
        out += IMAGES.replace("CHOICES", ', "choices": ["yes", "no"]' if kind == "choice" else "")
    if "propose" in parts:
        out += {"choice": SMALL + CHOICE if "train" in parts else CHOICE_ALONE, "pose": POSE.replace("POINT", point), "cells": CELLS, "place": PLACE}[kind]
    if "train" in parts:
        out += TRAIN_CHOICE if kind == "choice" else TRAIN.replace("WHAT", WHAT[kind])
    return out.rstrip("\n") + "\n"
