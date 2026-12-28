"""Where the packed pyRIS starts, with its icon (pyris.exe) and on the command line (pyris-console.exe)."""

import multiprocessing
import sys

if __name__ == "__main__":
    if "--multiprocessing-fork" in sys.argv:  # a process of a recording, such as that of a camera
        from pyris.engine import added, own_process
        own_process.begin()
        added.use()
    multiprocessing.freeze_support()
    from pyris.main import main
    sys.exit(main())
