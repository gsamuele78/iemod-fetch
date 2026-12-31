import sys,os,json,time,dataclasses
root,cat,out=sys.argv[1:4]; sys.path.insert(0,root)
import iemod_fetch; assert iemod_fetch.__file__.startswith(root)
from iemod_fetch import api,tra,tp2 as T
from iemod_fetch.languages import choose_language
res={}; err=0; slow=[]
for repo in sorted(os.listdir(cat)):
    for d,ds,fs in os.walk(os.path.join(cat,repo)):
        ds[:]=[x for x in ds if x!=".git"]
        for f in fs:
            if not f.lower().endswith(".tp2"): continue
            top=os.path.dirname(d); rel=os.path.basename(d)+"/"+f; key=os.path.relpath(os.path.join(d,f),cat)
            t=api._text_under(top,rel)
            if t is None: res[key]={"unread":True}; continue
            a=time.perf_counter()
            try:
                x=tra.describe(t,lambda p:api._text_under(top,p),["en_US"],weidu_os="unix",path=rel)
                info=T.parse_tp2(t)
                res[key]={"version":x["version"],"components":x["components"],"parse":json.loads(json.dumps(dataclasses.asdict(info),default=lambda o:sorted(map(str,o)) if isinstance(o,(set,frozenset)) else str(o)))}
            except Exception as e: err+=1; res[key]={"error":repr(e)}
            b=time.perf_counter()-a
            if b>1: slow.append((round(b,1),key))
json.dump(res,open(out,"w")); print(root,"tp2",len(res),"errors",err,"slow",sorted(slow,reverse=True)[:5])
