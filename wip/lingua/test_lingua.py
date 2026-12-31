import os, struct, sys, pytest   # run from the repository's root, with -s
sys.path.insert(0,"tests")
from iemod_fetch import api
MI,W=os.environ["IEMOD_MOD_INSTALLER"],os.environ["IEMOD_WEIDU"]
TP2="""BACKUP ~talker/backup~
AUTHOR ~t~
VERSION ~1~
LANGUAGE ~English~ ~en_us~ ~talker/en.tra~
LANGUAGE ~Italiano~ ~it_it~ ~talker/it.tra~
BEGIN ~Talks~
OUTER_SET r = RESOLVE_STR_REF(@1)
APPEND_OUTER ~said.txt~ ~%r%~
"""
def strings(p):
    d=p.read_bytes(); n,o=struct.unpack("<II",d[10:18]); out=[]
    for i in range(n):
        off,ln=struct.unpack("<II",d[18+26*i+18:18+26*i+26]); out.append(d[o+off:o+off+ln].decode())
    return out
@pytest.mark.parametrize("kw",[{}, {"language":"it_IT"}])
def test_l(tmp_path,kw):
    from test_real_weidu import make_game
    g=tmp_path/"g"; make_game(str(g),"BG2EE")
    name=b"data/x.bif\0"; (g/"chitin.key").write_bytes(b"KEY V1  "+struct.pack("<IIII",1,1,24,36+len(name))+struct.pack("<IIHH",0,36,len(name),1)+name+struct.pack("<8sHI",b"OH6000",0x3f2,0))
    (g/"lang"/"it_IT").mkdir(); (g/"lang"/"it_IT"/"dialog.tlk").write_bytes((g/"lang"/"en_US"/"dialog.tlk").read_bytes())
    m=tmp_path/"mods"/"talker"; m.mkdir(parents=True); (m/"talker.tp2").write_text(TP2)
    (m/"en.tra").write_text("@1 = ~Hello there~\n"); (m/"it.tra").write_text("@1 = ~Salve a te~\n")
    (g/"said.txt").write_text("")
    p=tmp_path/"plan"; p.mkdir(); (p/"WeiDU.log").write_text("// Log of Currently Installed WeiDU Mods\n~talker/talker.tp2~ #1 #0 // Talks: 1\n")
    lines=[]; o=api.start_install(str(p),{"BG2EE":str(g)},str(tmp_path/"mods"),MI,W,ask=lambda q,b:None,on_event=lambda e:lines.append(e.text),**kw).run()
    print("\nKW",kw,"ok",o.ok); 
    if not o.ok: print("\n".join(lines[-25:]))
    for l in ("en_US","it_IT"): print(l,strings(g/"lang"/l/"dialog.tlk"))
    print("weidu.conf:",(g/"weidu.conf").read_text() if (g/"weidu.conf").exists() else None)
