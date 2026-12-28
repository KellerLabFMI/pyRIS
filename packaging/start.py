"""Where the packed pyRIS starts, with its icon (pyris.exe) and on the command line (pyris-console.exe)."""

import logging
import multiprocessing
import sys

if __name__ == "__main__":
    # The SZ compressors are left out (licences/SOURCES.md). hdf5plugin would tell that at the start of every process
    logging.getLogger("hdf5plugin._utils").addFilter(lambda r: not r.getMessage().startswith(("Cannot initialize filter sz:", "Cannot initialize filter sz3:")))
    if "--multiprocessing-fork" in sys.argv:  # a process of a recording, such as that of a camera
        from pyris.engine import added, own_process
        own_process.begin()
        added.use()
    multiprocessing.freeze_support()
    from pyris.main import main
    sys.exit(main())
