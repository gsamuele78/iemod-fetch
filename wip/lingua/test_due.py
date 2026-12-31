import sys,os; sys.path.insert(0,os.path.dirname(__file__))
from test_lingua import *
import test_lingua as t
def world(tmp_path):
    from test_real_weidu import make_game
    g=tmp_path/"g"; make_game(str(g),"BG2EE")
    name=b"data/x.bif\0"; (g/"chitin.key").write_bytes(b"KEY V1  "+struct.pack("<IIII",1,1,24,36+len(name))+struct.pack("<IIHH",0,36,len(name),1)+name+struct.pack("<8sHI",b"OH6000",0x3f2,0))
    (g/"lang"/"it_IT").mkdir(); (g/"lang"/"it_IT"/"dialog.tlk").write_bytes((g/"lang"/"en_US"/"dialog.tlk").read_bytes())
    m=tmp_path/"mods"/"talker"; m.mkdir(parents=True)
    (m/"talker.tp2").write_text(t.TP2+"BEGIN ~Two~\nACTION_IF FILE_EXISTS ~stop.txt~ BEGIN FAIL ~stopped~ END\nOUTER_SET r = RESOLVE_STR_REF(@2)\n")
    (m/"en.tra").write_text("@1 = ~Hello~\n@2 = ~Second~\n"); (m/"it.tra").write_text("@1 = ~Salve~\n@2 = ~Seconda~\n")
    (g/"said.txt").write_text("")
    p=tmp_path/"plan"; p.mkdir(); (p/"WeiDU.log").write_text("// Log\n~talker/talker.tp2~ #1 #0 // Talks: 1\n~talker/talker.tp2~ #1 #1 // Two: 1\n")
    return g,p
def go(tmp_path,g,p,**kw):
    lines=[]; o=api.start_install(str(p),{"BG2EE":str(g)},str(tmp_path/"mods"),MI,W,ask=lambda q,b:None,on_event=lambda e:lines.append(e.text),**kw).run(); return o,lines
def test_resume(tmp_path):
    g,p=world(tmp_path); (g/"stop.txt").write_text("")
    o,_=go(tmp_path,g,p); print("\nfirst en_US ok",o.ok)
    (g/"stop.txt").unlink(); o,l=go(tmp_path,g,p,language="it_IT",resume=True); print("resume it_IT ok",o.ok)
    for x in ("en_US","it_IT"): print(x,strings(g/"lang"/x/"dialog.tlk"))
def test_missing(tmp_path):
    g,p=world(tmp_path); o,l=go(tmp_path,g,p,language="ja_JP"); print("\nja_JP ok",o.ok, getattr(o,"problem",None)); print("\n".join(l[-14:]))
def test_case(tmp_path):
    g,p=world(tmp_path); o,l=go(tmp_path,g,p,language="it_it"); print("\nit_it ok",o.ok,(g/"weidu.conf").read_text())
