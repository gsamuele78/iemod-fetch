import sys,os,json,re
sys.path.insert(0,sys.argv[1])
from iemod_fetch import api,tra
b=json.load(open("d-night2.json"))
for k,x in b.items():
    u=[c for c in x.get("components",[]) if not c["resolved"]]
    if not u: continue
    full="cat/"+k; d=os.path.dirname(full); top=os.path.dirname(d); rel=os.path.basename(d)+"/"+os.path.basename(k)
    t=api._text_under(top,rel); asked=[]
    def rd(p): 
        r=api._text_under(top,p); asked.append((p,r is not None)); return r
    tra.describe(t,rd,["en_US"],weidu_os="unix",path=rel)
    root="ROOT" if k.count("/")==1 else "in cartella"
    miss=[p for p,ok in dict(asked).items() if not ok]
    # does a file of that name exist anywhere in the clone
    names={os.path.basename(p).lower() for p in miss}; have=[os.path.join(a,f)[len("cat/"):] for a,_,fs in os.walk("cat/"+k.split("/")[0]) for f in fs if f.lower() in names][:2]
    print(len(u),root,k,"| manca",miss[:2],"| c'e'",have,"|",u[0]["name"][:45])
