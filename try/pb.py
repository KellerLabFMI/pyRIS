import sys,time,threading
from pyris.engine.playback import Player, Region
import numpy as np
def wait(f,gap=.002):
    while not f(): time.sleep(gap)
def main(nroi=20):
    p=Player(); p.open("D:/data/S1-T1_ch525.wid"); wait(p.take_frames)
    n=len(p.recording.movies)
    for rep in range(2):
        t=time.perf_counter(); p._medians.clear(); p.show_dff(True); wait(lambda: len(p._medians)==n or p.errors); print("median",n,"channels",round(time.perf_counter()-t,2),"s",p.errors); p.show_dff(False)
    for nroi in (1,20,100):
        rng=np.random.default_rng(1+nroi); R=[Region(f"r{i}","circle",x,y,radius=15) for i,(x,y) in enumerate(rng.uniform(40,980,(nroi,2)))]
        late=[]; go=[1]
        def tick():
            while go: a=time.perf_counter(); time.sleep(.005); late.append(time.perf_counter()-a-.005)
        th=threading.Thread(target=tick); th.start()
        t=time.perf_counter(); p.set_regions(R)
        def done():
            ts=[p.trace(k,r) for k in range(n) for r in R]; return all(x is not None and x.complete for x in ts)
        wait(done,.01); d=time.perf_counter()-t; go.clear(); th.join()
        print(nroi,"ROIs, 2500 frames,",n,"channels:",round(d,2),"s =",round(2500*n/d),"frames/s; other work late by (99 %)",round(np.percentile(late,99)*1000,1),"ms")
        np.save(f"D:/data/tr_{sys.argv[1]}_{nroi}.npy",np.array([p.trace(k,r).values for k in range(n) for r in R]))
    np.save(f"D:/data/md_{sys.argv[1]}.npy",np.array([p._medians[k] for k in range(n)]))
    p.shutdown()
if __name__=="__main__": main()
