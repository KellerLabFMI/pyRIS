# Whose work is in this installer

pyRIS is free software under the GNU General Public License, version 3 only (the file LICENSE in the folder of pyRIS). Its source code, of exactly this version:
https://github.com/KellerLabFMI/pyRIS, at the version that stands in `version.txt`. `uv.lock` there names every package, with its address and checksum, and
`packaging/` holds what the installer is made with.

It comes with the work of many others. In this folder is the licence of each package, as its authors deliver it. The table at the end names them all, and where their
source code is. The Python code of the packages lies readable in the folder `_internal`.

Some parts ask for more to be said:

| Part | Where | Licence | Source code |
|---|---|---|---|
| Qt 6.7.3 | `_internal/PySide6/Qt6*.dll` and `plugins` | LGPL-3.0 (`LGPL-3.0.txt`, and `LICENSE` for the GPL-3.0 to which it refers) | https://github.com/qt/qtbase/tree/v6.7.3, https://github.com/qt/qtsvg/tree/v6.7.3, also https://download.qt.io/archive/qt/6.7/6.7.3/ |
| PySide6 and Shiboken 6.7.3 | `_internal/PySide6`, `_internal/shiboken6` | LGPL-3.0 | https://github.com/qtproject/pyside-pyside-setup/tree/v6.7.3 |
| FFmpeg 9.1 with x264, x265 and others, for PyAV | `_internal/av.libs` | GPL-2.0 or later, used here under the GPL-3.0 (`LICENSE`); parts LGPL-2.1 or later (`LGPL-2.1.txt`) | https://github.com/PyAV-Org/pyav-ffmpeg/tree/9.1-2: how it is built, and in `scripts/pkg.py` the address of the source code of each part |
| x264 | `_internal/av.libs/libx264*.dll` | GPL-2.0 or later | https://code.videolan.org/videolan/x264, version 0480cb05fa188d37ae87e8f4fd8f1aea3711f7ee |
| x265 4.3 | `_internal/av.libs/libx265*.dll` | GPL-2.0 or later | https://github.com/Multicorewareinc/x265/releases/download/4.3/x265_4.3.tar.gz |
| FriBidi 1.0.18, LAME (bwlame 4.1.0), GNU libiconv | `_internal/av.libs` | LGPL-2.1 or later, LAME LGPL-2.0 or later | https://github.com/fribidi/fribidi, https://github.com/basswood-io/bwlame, https://ftp.gnu.org/gnu/libiconv/ |
| FFmpeg in OpenCV | `_internal/cv2/opencv_videoio_ffmpeg*.dll` | LGPL-2.1 or later | https://github.com/opencv/opencv_3rdparty (branches `ffmpeg/`), https://ffmpeg.org |
| pylablib | `_internal/pylablib` | GPL-3.0 | https://github.com/AlexShkarin/pyLabLib-lightweight |
| tqdm, certifi | `_internal/tqdm`, `_internal/certifi` | MPL-2.0 | there, as readable code |
| Python 3.12 | `_internal/python312.dll` and others | PSF licence (`Python.txt`) | https://github.com/python/cpython |
| The network that places the grid on the cortex | `models/widefield/cortex_grid.onnx` | GPL-3.0, as pyRIS. It was trained further from the weights `resnet18.a1_in1k` of timm, Copyright 2019 Ross Wightman, Apache-2.0 (`models/widefield/LICENSE-timm.txt`); changed: trained with images of the lab, other outputs, smaller numbers | https://huggingface.co/timm/resnet18.a1_in1k, https://github.com/huggingface/pytorch-image-models; how it was trained: `tools/quests` |
| Microsoft Visual C++ runtime | `msvcp140*.dll`, `vcruntime140*.dll` and others | handed on as Microsoft allows it for programs that need it | |

Qt, PySide6 and FFmpeg are files of their own. You may replace them by your own versions of the same interface; nothing in pyRIS checks them.

Not in the installer, because their terms do not allow it or their source code is not published: packages with libraries of the makers of devices, which you can have downloaded
from PyPI (their licence is in their package); the SZ and SZ3 compressors; the HEIF and Jetraw codecs; PortAudio with ASIO.
