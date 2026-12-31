import sys,os,pickle,time
sys.path.insert(0,sys.argv[1])
from iemod_fetch import api,tra
from iemod_fetch.weidu_lex import *
out={}; slow=[]
for a,ds,fs in os.walk("cat"):
    ds[:]=[d for d in ds if d!=".git"]
    for f in fs:
        if f.lower().endswith(".tra"):
            p=os.path.join(a,f); t=api._text_under(a,f)
            if t is None: continue
            s=time.perf_counter(); out[p]=tra.parse_tra(t); s=time.perf_counter()-s
            if s>.5: slow.append((round(s,2),p))
pickle.dump(out,open(sys.argv[2],"wb")); print(len(out),sum(map(len,out.values())),"lenti",sorted(slow)[-3:])
