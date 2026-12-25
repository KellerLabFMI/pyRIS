import subprocess
import sys


def test_engine_imports_without_qt():
    code = ("import sys, pyris.engine.engine, pyris.engine.compression, pyris.engine.twophoton.engine, pyris.engine.auxrec.engine, "
            "pyris.engine.vrcontrol.process, pyris.engine.vr.engine, pyris.engine.photometry.engine, pyris.engine.ephys.engine, "
            "pyris.engine.behaviour.engine; "
            "assert not any(m.startswith(('PyQt', 'PySide')) for m in sys.modules), 'engine imports Qt'")
    subprocess.run([sys.executable, "-c", code], check=True)
