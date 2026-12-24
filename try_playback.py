"""Playback times of several processes: 20 and 100 frames, every repetition."""
import subprocess, sys, tempfile, time
from pathlib import Path
def one():
    import numpy as np
    from pyris.engine.playback import Player
    from pyris.engine.widfile import WidWriter
    folder = Path(tempfile.mkdtemp()); path = folder/"S1-T1_ch525.wid"; rng = np.random.default_rng(0)
    fr = [rng.integers(0,4000,(1024,1024)).astype(np.uint16) for _ in range(4)]
    w = WidWriter(path)
    for i in range(100): w.write(fr[i%4])
    w.close(False); path.with_suffix(".wii").write_text("FrameRate=100\n")
    p = Player()
    def show(n, nap=0.0005):
        b=time.perf_counter()
        for i in range(n):
            p.request(i)
            while not p.take_frames(): nap is None or time.sleep(nap)
        return (time.perf_counter()-b)*1000
    p.open(str(path))
    while not p.take_frames(): time.sleep(0.0005)
    a=[show(20) for _ in range(6)]; c=[show(20, 0) for _ in range(8)]; d=[show(20, None) for _ in range(8)]
    print("20:", *(f"{x:.1f}" for x in a), "| sleep(0):", *(f"{x:.1f}" for x in c), "| none:", *(f"{x:.1f}" for x in d), flush=True)
    p.shutdown()
if __name__ == "__main__":
    if len(sys.argv) > 1: one()
    else:
        for _ in range(12): subprocess.run([sys.executable, __file__, "one"], check=True, timeout=60)
