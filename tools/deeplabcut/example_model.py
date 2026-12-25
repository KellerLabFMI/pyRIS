"""Makes src/pyris/engine/behaviour/example.onnx: a network that nobody trained. It finds the middle of the brightest spot (a bright
pupil, for example), to try the program without a network of one's own. It has the same form as those of export_model.py.

    python example_model.py        needs the package onnx
"""

from pathlib import Path

import onnx
import onnx.parser

TEXT = """
<ir_version: 8, opset_import: ["" : 17]>
brightest_spot (uint8[height, width] image) => (float[1, 3] pose)
<int64[2] front = {0, 1}, int64[1] rows = {0}, int64[1] columns = {1}, int64[1] one = {1}, int64 zero = {0}, int64 step = {1}, int64 second = {1},
 float share = {0.8}, float tiny = {0.001}, float sure = {80.0}, float none = {0.0}, float all = {1.0}, int64[2] form = {1, 3}>
{
  grey = Cast <to = 1> (image)
  batch = Unsqueeze (grey, front)
  soft = AveragePool <kernel_shape = [5, 5], pads = [2, 2, 2, 2], count_include_pad = 0> (batch)
  blurred = Squeeze (soft, front)
  top = ReduceMax <keepdims = 0> (blurred)
  mean = ReduceMean <keepdims = 0> (blurred)
  least = Mul (top, share)
  above = Sub (blurred, least)
  spot = Relu (above)
  total = ReduceSum <keepdims = 0> (spot)
  weight = Add (total, tiny)
  size = Shape (image)
  height_n = Gather <axis = 0> (size, zero)
  width_n = Gather <axis = 0> (size, second)
  y_int = Range (zero, height_n, step)
  x_int = Range (zero, width_n, step)
  y_all = Cast <to = 1> (y_int)
  x_all = Cast <to = 1> (x_int)
  in_rows = ReduceSum <keepdims = 0> (spot, columns)
  in_columns = ReduceSum <keepdims = 0> (spot, rows)
  y_sum = MatMul (y_all, in_rows)
  x_sum = MatMul (x_all, in_columns)
  y = Div (y_sum, weight)
  x = Div (x_sum, weight)
  contrast = Sub (top, mean)
  part = Div (contrast, sure)
  likelihood = Clip (part, none, all)
  x1 = Unsqueeze (x, rows)
  y1 = Unsqueeze (y, rows)
  l1 = Unsqueeze (likelihood, rows)
  flat = Concat <axis = 0> (x1, y1, l1)
  pose = Reshape (flat, form)
}
"""

if __name__ == "__main__":
    model = onnx.parser.parse_model(TEXT)
    model.producer_name = "pyRIS"
    onnx.helper.set_model_props(model, {"bodyparts": '["brightest_spot"]', "divisor": "1", "network": "example, not trained"})
    onnx.checker.check_model(model, full_check=True)
    file = Path(__file__).resolve().parents[2] / "src/pyris/engine/behaviour/example.onnx"
    onnx.save(model, file)
    print(file, file.stat().st_size, "bytes")
