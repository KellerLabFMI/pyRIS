import subprocess
import sys


def test_engine_imports_without_qt():
    code = ("import sys, pyris.engine.engine, pyris.engine.compression, pyris.engine.twophoton.engine; "
            "assert not any(m.startswith('PyQt') for m in sys.modules), 'engine imports Qt'")
    subprocess.run([sys.executable, "-c", code], check=True)
