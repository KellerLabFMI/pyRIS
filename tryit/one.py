import cProfile, os, pickle, pstats, sys
sys.path.insert(0, "tools")
import performance as P
rig, out, how = sys.argv[1:]
if how == "t":
    print(os.getcwd()[-3:], rig, round(P._window(rig)[0], 2), flush=True)
    os._exit(0)
pr = cProfile.Profile(); pr.enable(); P._window(rig); pr.disable()
s, here, d, callers = pstats.Stats(pr), os.getcwd().replace("\\", "/").lower() + "/", {}, {}
key = lambda k: (k[0].replace("\\", "/").split("site-packages/")[-1].lower().replace(here, ""), k[2])
for k, (cc, nc, tt, ct, by) in s.stats.items():
    a = d.get(key(k), (0, 0, 0)); d[key(k)] = (a[0] + nc, a[1] + tt, a[2] + ct)
    for b, (_, n, t, c) in by.items():
        q = callers.setdefault(key(k), {}); x = q.get(key(b), (0, 0)); q[key(b)] = (x[0] + n, x[1] + t)
pickle.dump((d, callers), open(out, "wb")); sys.stdout.flush(); os._exit(0)
