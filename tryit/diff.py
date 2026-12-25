import pickle, sys
(a, ca), (b, cb) = (pickle.load(open(p, "rb")) for p in sys.argv[1:3])
print("total own", round(sum(v[1] for v in a.values()), 2), round(sum(v[1] for v in b.values()), 2))
for i, what in ((1, "OWN"), (2, "CUMULATIVE pyris")):
    ks = [k for k in b if i == 1 or "pyris/" in k[0] or "labstyle" in k[0]]
    print("==", what)
    for k in sorted(ks, key=lambda k: a.get(k, (0, 0, 0))[i] - b[k][i])[:40 if i == 1 else 70]:
        x, y = a.get(k, (0, 0, 0)), b[k]
        print(f"{y[i]-x[i]:+7.3f}  {x[i]:7.3f} -> {y[i]:7.3f}  calls {x[0]:7d} -> {y[0]:7d}  {k[0][-60:]}:{k[1]}")
        if i == 1:
            z = sorted(cb.get(k, {}).items(), key=lambda q: ca.get(k, {}).get(q[0], (0, 0))[1] - q[1][1])[:3]
            print("          by", "; ".join(f"{q[0][-35:]}:{q[1]} {ca.get(k,{}).get(q,(0,0))[0]}->{n[0]} {n[1]-ca.get(k,{}).get(q,(0,0))[1]:+.3f}" for q, n in z))
