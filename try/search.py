"""One search with the simulated engine, with a timeline."""
import sys, time, os, tempfile
from pathlib import Path
import numpy as np
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
sys.path.insert(0, os.path.join(os.getcwd(),"tests"))
def main():
    from test_twophoton_engine import light, make
    from test_twophoton_mouse import until, screen, to, choose
    from pyris.engine.twophoton.engine import TwoPhotonEngine
    from pyris.engine.twophoton import finder as F, stagejob as S
    tmp=Path(tempfile.mkdtemp()); cfg=make(tmp,"rig2-2p"); cfg["test_mouse_folder"]=str(tmp/"pc"); cfg["acquisition"].update(roi=None,average=20)
    e=TwoPhotonEngine(cfg); e.mouse.folders.server=tmp/"nas"
    try:
        e.wait_ready(); light(e); choose(e)
        e.map.set_calibration(np.eye(2)*float(sys.argv[2]) if len(sys.argv)>2 else np.eye(2), 0.0) if False else None
        e.start_live(); until(e,lambda:e.state=="live")
        e.finder.calibrate(); until(e,lambda:not e.finder.busy); assert not e.finder.error,e.finder.error
        im=screen(e); print("scan",e.job["scan"].rate_hz,type(im),{k:np.shape(v) for k,v in im.items()})
        e.mouse.add(im) if hasattr(e.mouse,"add") else None
        from pyris.engine.twophoton.register import Picture
        ref=Picture.of(np.stack([np.asarray(v[0]) for v in im.values()]), e.job["scan"].roi)
        F.Finder.reference=property(lambda s: ref); F.Finder._reference_channels=lambda s:list(range(len(ref.images)))
        e.finder.file={"stage":{},"saved":"2026-12-24","images":im}; 
        say=[]; t0=time.monotonic()
        def wrap(cls,name):
            f=getattr(cls,name)
            def g(self,*a,**k):
                s=time.monotonic(); r=f(self,*a,**k); say.append((name,s-t0,time.monotonic()-t0)); return r
            setattr(cls,name,g)
        for n in ("_to","_grab","_wait_for","_shift"): wrap(F.Finder,n)
        wrap(F.Comparer,"__init__")
        for r in (30.,0.):
            say.clear(); t0=time.monotonic(); e.finder.measure(r); until(e,lambda:not e.finder.busy); tot=time.monotonic()-t0
            print("range",r,"total",round(tot,2),"s",e.finder.error,e.finder.result and (e.finder.result.clear,round(e.finder.result.score,3),{a:round(v,2) for a,v in e.finder.result.move.items()}))
            for n in ("_to","_grab","_wait_for","__init__","_shift"):
                d=[b-a for k,a,b in say if k==n]; print("  ",n,len(d),"sum",round(sum(d),2),"longest",round(max(d,default=0),2))
            print("   waits >0.05:",[(round(a,1),round(b-a,2)) for k,a,b in say if k=="_wait_for" and b-a>.05])
    finally: e.shutdown()
if __name__=="__main__": main()
