import numpy as np
from pathlib import Path
from pyris.engine.widfile import WidWriter
rng=np.random.default_rng(0); d=Path("D:/data"); d.mkdir(exist_ok=True)
base=(rng.gamma(2,2000,(1024,1024))+300)
fr=[rng.poisson(np.minimum(base,60000)*(1+.02*i)).clip(0,65535).astype(np.uint16) for i in range(8)]
for ch in ("ch525",):
    p=d/f"S1-T1_{ch}.wid"; w=WidWriter(p)
    for i in range(2500): w.write(fr[(i*7+i//5)%8])
    w.close(False); p.with_suffix(".wii").write_text("FrameRate=100\n")
