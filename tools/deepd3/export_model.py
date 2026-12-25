"""Makes the .onnx file for the 3D view of pyRIS (data viewer, z series) out of a network that was trained in DeepD3 (Keras, .h5).

On the computer with DeepD3, in its environment, with the packages tf2onnx, onnx and onnxruntime added:

    python export_model.py DeepD3_lab.h5 --um-per-px 0.094  [--out DeepD3_lab.onnx]

--um-per-px: the size of a pixel (µm) with which it was trained, "target_resolution" of its training; two numbers, x and y, if its pixels were
not square. 0 for a network that gets the images as they were recorded, whatever their pixels. Otherwise pyRIS brings the images to this
size, so a wrong number gives a bad result. The program says how far the results of
the new file are from those of Keras. The .h5 file is not changed.
"""

import argparse
import sys
from pathlib import Path

import numpy as np
import onnx
import onnxruntime
import tensorflow as tf
import tf2onnx


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("model", type=Path)
    p.add_argument("--um-per-px", type=float, nargs="+", required=True, metavar="UM")
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    if len(a.um_per_px) > 2 or min(a.um_per_px) < 0:
        p.error("--um-per-px is one number, or two (x y), and not negative")
    out = a.out or a.model.with_suffix(".onnx")
    if out.exists():
        p.error(f"{out} is there already")
    trained = tf.keras.models.load_model(a.model, compile=False)
    names = [x.name.split("/")[0] for x in trained.outputs]
    order = [next((k for k, n in enumerate(names) if word in n.lower()), None) for word in ("dendrite", "spine")]
    if len(names) != 2 or None in order or trained.input_shape[-1] != 1:
        p.error(f"this is not a network of DeepD3: it gives {', '.join(names)}")
    # any size of image, also if it was made for one size only
    inside = trained
    if trained.input_shape[1:3] != (None, None):
        def free(layer):
            c = layer.get_config()
            if isinstance(layer, tf.keras.layers.InputLayer):
                c["batch_input_shape"] = (None, None, None, 1)
            return layer.__class__.from_config(c)
        inside = tf.keras.models.clone_model(trained, clone_function=free)
        inside.set_weights(trained.get_weights())

    @tf.function(input_signature=[tf.TensorSpec((None, None, None, 1), tf.float32, name="image")])
    def both(image):
        got = inside(image, training=False)
        return {"dendrites": got[order[0]], "spines": got[order[1]]}
    made, _ = tf2onnx.convert.from_function(both, input_signature=both.input_signature, opset=15)
    onnx.helper.set_model_props(made, {"made_by": "pyRIS tools/deepd3", "um_per_px": " ".join(f"{v:g}" for v in a.um_per_px), "trained_as": a.model.name})
    onnx.checker.check_model(made)
    onnx.save(made, str(out))

    session = onnxruntime.InferenceSession(str(out), providers=["CPUExecutionProvider"])
    rng, worst = np.random.default_rng(0), 0.0
    for _ in range(4):
        x = rng.uniform(-1, 1, (2, 128, 128, 1)).astype(np.float32)
        x = np.asarray(tf.nn.avg_pool2d(x, 5, 1, "SAME")) * 3
        want = trained.predict(x, verbose=0)
        got = session.run(["dendrites", "spines"], {session.get_inputs()[0].name: x})
        worst = max(worst, *(float(np.abs(g - want[k]).max()) for g, k in zip(got, order)))
    print(f"{out}: at most {worst:.1e} from the probabilities of Keras")
    if worst > 1e-3:
        out.unlink()
        print("That is too much. The file was not kept.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
