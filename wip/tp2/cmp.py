import json
from collections import Counter
a=json.load(open("d-main.json")); b=json.load(open("d-night.json"))
assert a.keys()==b.keys()
C=Counter(); out=[]
for k in a:
    x,y=a[k],b[k]
    if "components" not in x or "components" not in y:
        if x!=y: out.append(("ERR",k,x if "error" in x else "",y if "error" in y else ""))
        else: C["same unread/err"]+=1
        continue
    X={}; Y={}
    for s,D in ((x,X),(y,Y)):
        for c in s["components"]: D.setdefault(c["number"],[]).append(c)
    C["components main"]+=len(x["components"]); C["components night"]+=len(y["components"])
    lost=[n for n in X if n not in Y]; new=[n for n in Y if n not in X]
    dup=[n for n in X if n in Y and len(X[n])!=len(Y[n])]
    ren=[(n,X[n][0]["name"],Y[n][0]["name"]) for n in X if n in Y and [c["name"] for c in X[n]]!=[c["name"] for c in Y[n]]]
    oth=[n for n in X if n in Y and [{q:v for q,v in c.items() if q!="name"} for c in X[n]]!=[{q:v for q,v in c.items() if q!="name"} for c in Y[n]]]
    if lost or new or dup or ren or oth or x["version"]!=y["version"] or x["parse"]!=y["parse"]:
        out.append((k,dict(lost=[(n,X[n][0]["name"][:90]) for n in lost],new=[(n,Y[n][0]["name"][:90]) for n in new],dup=dup,ren=ren,other=oth,version=(x["version"],y["version"]) if x["version"]!=y["version"] else None,parse=[q for q in x["parse"] if x["parse"][q]!=y["parse"][q]])))
        C["changed"]+=1; C["lost"]+=len(lost); C["new"]+=len(new); C["renamed"]+=len(ren); C["other"]+=len(oth); C["dup"]+=len(dup); C["version"]+=x["version"]!=y["version"]; C["parse"]+=x["parse"]!=y["parse"]
    else: C["same"]+=1
print(C)
json.dump(out,open("d-cmp.json","w"),ensure_ascii=False,indent=1)
for o in out:
    if o[0]=="ERR": print(o); continue
    k,v=o; print("*",k); 
    for q,w in v.items():
        if w: print("   ",q,(str(w[:3])+(f" ...{len(w)}" if len(w)>3 else "")) if isinstance(w,list) else w)
