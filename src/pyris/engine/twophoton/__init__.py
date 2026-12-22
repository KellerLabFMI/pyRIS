"""The two-photon engine: a resonant scanner, two detectors, a tuneable laser and a motorised stage.

  settings.py     default values of a two-photon rig file
  devices.py      what every driver of a two-photon device has to offer (drivers/scanner, digitizer, ...)
  scan.py         imaging region, piezo layers, frame rate, galvo and piezo waveforms
  acquisition.py  time series, z series and both together: what is recorded where, and in which files
  binfile.py      the lab's .bin and .ini files
  worker.py       the acquisition process: digitizer -> queue -> file
  stage.py        origin and saved locations
  rois.py         ROIs with their reference image, live traces
  link.py         one thread per slow device, so that neither the GUI nor the scan waits for a serial port
  engine.py       the object that the GUI (or a script) talks to

No Qt in here.
"""
