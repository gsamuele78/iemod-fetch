import json,os,sys,re
root=sys.argv[1]; sys.path.insert(0,root)
from iemod_fetch import api,tra
from collections import Counter
b=json.load(open("d-night.json")); old=tra.mod_folder
diff=Counter(); fixed=[]; worse=[]; changed=0; ndiff=0; rest=Counter()
for k,x in b.items():
    if "components" not in x: continue
    full="cat/"+k; d=os.path.dirname(full); top=os.path.dirname(d); base=os.path.basename(d); f=os.path.basename(k)
    t=api._text_under(top,base+"/"+f)
    stem=re.sub(r"(?i)\.tp2$","",f); stem=re.sub(r"(?i)^setup-","",stem)
    def weidu(tp2,base=base,stem=stem):
        if base.lower()==stem.lower(): return base
        c=tra._strip(tp2); m=tra._BACKUP.search(c)
        if not m: return ""
        v,_=tra._string(c,m.end()); return (v or "").replace("\\","/").split("/")[0]
    o,n=old(t),weidu(t)
    if o.lower()!=n.lower(): ndiff+=1
    tra.mod_folder=weidu
    y=tra.describe(t,lambda p:api._text_under(top,p),["en_US"],weidu_os="unix")
    tra.mod_folder=old
    A=x["components"];B=y["components"]
    ua=sum(not c["resolved"] for c in A); ub=sum(not c["resolved"] for c in B)
    if A!=B or x["version"]!=y["version"]:
        changed+=1; (fixed if ub<=ua else worse).append((k,o,n,ua,ub,len(B),[c["name"][:70] for c in B[:2]]))
    if ub: rest[k]=ub
print("cartella diversa",ndiff,"tp2 cambiati",changed,"non risolti prima",sum(not c["resolved"] for x in b.values() for c in x.get("components",[])),"dopo",sum(rest.values()),"in",len(rest))
for r in fixed: print("+",r)
for r in worse: print("-",r)
print(rest.most_common(12))
