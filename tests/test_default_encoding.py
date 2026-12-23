"""
PEP 686: Python 3.15 reads and writes text as UTF-8 by default, on Windows too,
where 3.14 used the ANSI code page. The program never takes the default
(ADR-0043, amendment), so nothing it reads changes; these tests hold it there.
"""
import ast
import os
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
TEXT_PIPES = ("run", "Popen", "check_output", "check_call", "call")


def runtime_files():
    return sorted(p for package in ("iemod_fetch", "iemod_fetch_gui")
                  for p in (ROOT / package).rglob("*.py"))


def implicit(call: ast.Call) -> str | None:
    """Why `call` reads or writes text in the default encoding, or None."""
    fn = call.func
    name = getattr(fn, "id", None) or getattr(fn, "attr", "")
    owner = getattr(getattr(fn, "value", None), "id", "")
    keywords = {k.arg: k.value for k in call.keywords}
    if "encoding" in keywords:
        return None
    builtin = isinstance(fn, ast.Name) or owner == "io"
    if (name == "open" and builtin) or name == "fdopen":
        mode = keywords.get("mode") or (call.args[1] if len(call.args) > 1 else None)
        if isinstance(mode, ast.Constant) and "b" in str(mode.value):
            return None
        return "open() without encoding"
    if name in ("read_text", "write_text") and owner != "atomic":
        given = 1 if name == "write_text" else 0
        return f"{name}() without encoding" if len(call.args) <= given else None
    if owner == "subprocess" and name in TEXT_PIPES and \
            keywords.keys() & {"text", "universal_newlines", "errors"}:
        return "a text pipe without encoding"
    return None


def test_the_program_names_every_text_encoding():
    found = [f"{path.relative_to(ROOT)}:{node.lineno}: {why}"
             for path in runtime_files()
             for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
             if isinstance(node, ast.Call) and (why := implicit(node))]
    assert not found


@pytest.mark.parametrize("source", [
    "open('x')", "io.open('x', 'w')", "p.read_text()", "p.write_text('a')",
    "subprocess.run(a, text=True)", "os.fdopen(fd, 'w')"])
def test_the_check_sees_each_way_to_take_the_default(source):
    assert implicit(ast.parse(source).body[0].value)


# What a mod folder of a Russian, a Polish and a Western mod holds: bytes in
# code pages that are not UTF-8, and a UTF-8 tp2
READ = r'''
import sys
from iemod_fetch import api, tp2, tra
folder = sys.argv[1]
for name, charset in (("russian", "cp1251"), ("polish", "cp1250"), ("german", "cp1252")):
    with open(f"{folder}/{name}/setup.tra", "rb") as fh:
        text = api._decode_text(fh.read(), f"{folder}/{name}/setup.tra")
    print(ascii(tra.parse_tra(text)))
print(ascii(tp2.read_tp2(f"{folder}/mod.tp2")))
'''


def test_the_code_pages_of_mods_read_the_same_in_and_out_of_utf8_mode(tmp_path):
    words = {"russian": ("cp1251", "Улучшенный лук"),
             "polish": ("cp1250", "Zażółć gęślą jaźń"),
             "german": ("cp1252", "Größere Äxte")}
    for name, (charset, text) in words.items():
        (tmp_path / name).mkdir()
        (tmp_path / name / "setup.tra").write_bytes(f"@1 = ~{text}~\n".encode(charset))
    (tmp_path / "mod.tp2").write_text(
        "BACKUP ~mod/backup~\nVERSION ~v1 – é~\nBEGIN ~Größe~\n", encoding="utf-8")
    said = []
    for mode in "0", "1":
        env = dict(os.environ, PYTHONUTF8=mode, PYTHONWARNDEFAULTENCODING="1",
                   PYTHONPATH=str(ROOT))
        done = subprocess.run(
            [sys.executable, "-X", f"utf8={mode}", "-W", "error::EncodingWarning",
             "-c", READ, str(tmp_path)], env=env, capture_output=True, text=True,
            encoding="utf-8", timeout=60, check=False)
        assert done.returncode == 0, done.stderr
        said.append(done.stdout)
    assert said[0] == said[1]
    # read in the code page, not mangled: the words are there
    assert ascii(words["russian"][1])[1:-1] in said[0]
