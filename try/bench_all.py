import json, os, tempfile, subprocess, sys, time, statistics as st
trees=sys.argv[1].split(","); n=int(sys.argv[2]); res={}
here=os.path.dirname(os.path.abspath(__file__))
def one(tree,rig,user):
    env={**os.environ,"PYTHONPATH":os.pathsep.join([os.path.join(tree,"src"),tree]),"PYTHONUTF8":"1"}
    f=os.path.join(tempfile.gettempdir(),"bench.json"); e=f+".err"
    if os.path.exists(f): os.remove(f)
    with open(e,"w") as err:
        p=subprocess.Popen([sys.executable,os.path.join(here,"start_bench.py"),str(time.time()),rig,str(user),f],env=env,cwd=tree,stdout=err,stderr=err)
        try: p.wait(40)
        except subprocess.TimeoutExpired: p.kill()
    if not os.path.exists(f): print(open(e,errors="replace").read()[-3000:]); raise SystemExit(1)
    return json.load(open(f))
for tree in trees: one(tree,"rig1-wf-2c",0)
for k in range(n):
    for rig in ("rig1-wf-2c","rig2-2p"):
        for user in (0,):
            for tree in trees[::1 if k%2==0 else -1]:
                res.setdefault((rig,user,tree),[]).append(one(tree,rig,user))
for (rig,user,tree),r in res.items():
    m=lambda k: round(st.median(x[k] for x in r))
    r0=[x["window"]-x["chosen"] for x in r]
    print(f"{rig} user {user:4d} {os.path.basename(tree):8s} logo {m('logo'):5d} dialog {m('dialog'):5d} chosen->window {round(st.median(r0)):5d} all {m('window'):5d} | pictures {m('pictures')} longest gap {[x['longest gap'] for x in r]} {r[-1]['gaps']}")
for tree in trees: r=res["rig2-2p",0,tree][-1]; print(os.path.basename(tree), "paint median", st.median(r["paint"]), "max", max(r["paint"]), r["steps"], r.get("loads"))
