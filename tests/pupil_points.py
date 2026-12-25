"""Makes pupil_points.onnx, a network that nobody trained: four points on the edge of a bright pupil, and one in its middle. It has the form
of a file from tools/deeplabcut/export_model.py. test_behaviour*.py use it to test the way from the points of a network to the pupil.

    uv run --no-project --with onnx python tests/pupil_points.py
"""

import json
from pathlib import Path

FILE = Path(__file__).with_suffix(".onnx")
EDGE = ["right_1", "bottom_2", "left_3", "top_4"]
PARTS = [*EDGE, "nose"]
TEXT = """
<ir_version: 8, opset_import: ["" : 17]>
pupil_points (uint8[height, width] image) => (float[5, 3] pose)
<int64[2] front = {0, 1}, int64[1] first = {0}, int64 zero = {0}, int64 one = {1}, float limit = {128.0}, float half = {0.5}, float far = {100000.0},
 float near = {-100000.0}, int64[2] form = {5, 3}>
{
  grey = Cast <to = 1> (image)
  batch = Unsqueeze (grey, front)
  soft = AveragePool <kernel_shape = [5, 5], pads = [2, 2, 2, 2], count_include_pad = 0> (batch)
  blurred = Squeeze (soft, front)
  bright = Greater (blurred, limit)
  mask = Cast <to = 1> (bright)
  rows = ReduceMax <axes = [1], keepdims = 0> (mask)
  columns = ReduceMax <axes = [0], keepdims = 0> (mask)
  any = ReduceMax <keepdims = 0> (mask)
  in_rows = Cast <to = 9> (rows)
  in_columns = Cast <to = 9> (columns)
  size = Shape (image)
  height_n = Gather <axis = 0> (size, zero)
  width_n = Gather <axis = 0> (size, one)
  y_int = Range (zero, height_n, one)
  x_int = Range (zero, width_n, one)
  y_all = Cast <to = 1> (y_int)
  x_all = Cast <to = 1> (x_int)
  y_low = Where (in_rows, y_all, far)
  y_high = Where (in_rows, y_all, near)
  x_low = Where (in_columns, x_all, far)
  x_high = Where (in_columns, x_all, near)
  top = ReduceMin <keepdims = 0> (y_low)
  bottom = ReduceMax <keepdims = 0> (y_high)
  left = ReduceMin <keepdims = 0> (x_low)
  right = ReduceMax <keepdims = 0> (x_high)
  y_sum = Add (top, bottom)
  x_sum = Add (left, right)
  y_middle = Mul (y_sum, half)
  x_middle = Mul (x_sum, half)
  r = Unsqueeze (right, first)
  l = Unsqueeze (left, first)
  t = Unsqueeze (top, first)
  b = Unsqueeze (bottom, first)
  x = Unsqueeze (x_middle, first)
  y = Unsqueeze (y_middle, first)
  p = Unsqueeze (any, first)
  flat = Concat <axis = 0> (r, y, p, x, b, p, l, y, p, x, t, p, x, y, p)
  pose = Reshape (flat, form)
}
"""

if __name__ == "__main__":
    import onnx
    import onnx.parser
    model = onnx.parser.parse_model(TEXT)
    model.producer_name = "pyRIS"
    onnx.helper.set_model_props(model, {"bodyparts": json.dumps(PARTS), "divisor": "1", "network": "not trained", "pupil": json.dumps(EDGE)})
    onnx.checker.check_model(model, full_check=True)
    onnx.save(model, FILE)
    print(FILE, FILE.stat().st_size, "bytes")
