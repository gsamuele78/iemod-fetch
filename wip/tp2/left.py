import sys,os,re,json
sys.path.insert(0,sys.argv[1])
from iemod_fetch import api,tra
from iemod_fetch.tp2 import _COMPONENT_START,_INLINED_FILE
from collections import Counter
C=Counter();ex={}
for k in json.load(open("e-new.json")):
    full="cat/"+k; d=os.path.dirname(full); t=api._text_under(os.path.dirname(d),os.path.basename(d)+"/"+os.path.basename(k))
    if t is None: continue
    body=_INLINED_FILE.sub("",tra._strip(t)); got={m.start() for m in _COMPONENT_START.finditer(body)}
    for m in re.finditer(r'(?im)^[ \t]*BEGIN\b\s*(~[^~]*~|"[^"]*"|%[^%\n]*%|@-?\d+|\S+)\s*(\S{0,3})',body):
        if m.start() in got: C["component"]+=1; continue
        kind="string" if m[1][0] in '~"%@' else "code word"
        C[kind]+=1
        if kind=="string": ex.setdefault(k,[]).append((m[1][:40],m[2]))
    lower=len(re.findall(r'(?m)^[ \t]*[Bb]egin\b\s*[~"@]',body))
    if lower: C["begin non maiuscolo"]+=lower
print(C)
for k,v in ex.items(): print(len(v),k,Counter(x[1] for x in v).most_common(4),v[:2])
