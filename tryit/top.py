import pickle,sys
d,c=pickle.load(open(sys.argv[1],'rb'))
for i,n in ((1,45),(2,60)):
    print("== TOP", "own cum".split()[i-1])
    for k in sorted((k for k in d if i==1 or "pyris/" in k[0] or 'labstyle' in k[0]),key=lambda k:-d[k][i])[:n]:
        print(f"{d[k][i]:7.3f} {d[k][0]:7d} {k[0][-45:]}:{k[1]}", "| "+"; ".join(f"{q[0][-25:]}:{q[1]} {v[0]} {v[1]:.3f}" for q,v in sorted(c.get(k,{}).items(),key=lambda z:-z[1][1])[:3]) if i==1 else "")
