"""Starts pyRIS once with a stand-in for the user and prints when things were on the screen. argv: began(time.time()) rig user_ms"""

def run():
    import json, sys, time
    from pathlib import Path
    T0=float(sys.argv[1]); RIG=sys.argv[2]; USER=float(sys.argv[3])
    global out
    out={}
    def at(k): out.setdefault(k, round((time.time()-T0)*1000))
    at("python")
    from PySide6 import QtCore, QtGui, QtWidgets
    def exec_(self):
        self.show(); QtWidgets.QApplication.processEvents(); at("dialog")
        loop=QtCore.QEventLoop(); QtCore.QTimer.singleShot(int(USER), loop.quit); loop.exec()
        out["user"]=round((time.time()-T0)*1000)-out["dialog"]
        self.accept(); self.result(); at("chosen"); return QtWidgets.QDialog.DialogCode.Accepted
    QtWidgets.QDialog.exec=exec_
    from pyris.engine import pace
    own_call=pace.Steps.__call__; said=[]
    def call(self,name,own=True):
        own_call(self,name,own); said.append((name[:28],round((time.time()-T0)*1000)))
    pace.Steps.__call__=call
    def end(self):
        at("window"); out["steps"]=said
        QtCore.QTimer.singleShot(0, lambda: QtWidgets.QApplication.exit(0))
    pace.Steps.end=end
    from pyris.gui import iris
    ticks=[]
    orig=iris.Iris.paintEvent
    def paint(self, ev):
        t0=time.perf_counter(); orig(self, ev); out.setdefault("paint",[]).append(round((time.perf_counter()-t0)*1000,1)); ticks.append((time.perf_counter(), self.opening)); at("logo")
    iris.Iris.paintEvent=paint
    play=iris.play
    def played(*a, **k):
        if k.get("closing") or (a and a[0]):
            return
        play(*a, **k)
        t=[x for x,_ in ticks]; o=[b for _,b in ticks]
        moving=[(b-a)*1000 for a,b,p,q in zip(t,t[1:],o,o[1:]) if p!=q]
        out["pictures"]=len(moving)+1; out["longest gap"]=round(max(moving)); out["gaps"]=sorted(round(x) for x in moving)[-4:]
    iris.play=played
    from pyris import main, rigs
    try:
        from pyris import loader
        import threading
        old=loader.Loader.load
        def load(self,*n):
            ev=old(self,*n); b=time.time()
            threading.Thread(target=lambda:(ev.wait(),out.setdefault("loads",[]).append((len(n),round((b-T0)*1000),round((time.time()-T0)*1000)))),daemon=True).start()
            return ev
        loader.Loader.load=load
    except ImportError: pass
    rigs.preselect=lambda known,*a: (list(known.values()), RIG, True)
    rigs.remember=lambda *a: None
    from pyris.engine import profiles
    profiles.remember=lambda *a: None
    main.main(["--simulate"])
    open(sys.argv[4],"w").write(json.dumps(out))
    import os, multiprocessing as mp
    for c in mp.active_children(): c.kill()
    os._exit(0)


if __name__ == "__main__":  # the processes of the devices load this file too
    run()
