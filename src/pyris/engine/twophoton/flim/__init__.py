"""Fluorescence lifetime imaging (FLIM): when each photon came after its laser pulse, for every pixel. Only on setups with a photon timing unit
(hardware.lifetime), beside the images of the digitizer.

  drivers/lifetime/  the unit: it counts the laser pulses (sync), times each photon after its pulse, and marks the line pulses of the scanner
  records.py         its records -> photons -> lines and pixels
  ptu.py             the file with every photon, in the format of PicoQuant
  images.py          what is shown: intensity and lifetime of the pixels, decays of the ROIs
  decay.py           the mathematics: phasor, exponential decays with the response of the instrument
  worker.py          the process of its own that reads the unit and writes the file
  control.py         what the engine and the window talk to
  offline.py         the same images and decays from a saved file

The photons are raw data like the frames, but the images never wait for them: without the unit, or after an error of it, a recording goes on.
"""
