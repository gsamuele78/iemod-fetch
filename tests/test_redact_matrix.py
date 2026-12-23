"""
The diagnostic zip against mixed code pages (ADR-0073, third review of #171):
a name written in one page, on a line a computer with another reads, through
diagnostics.write. Forms: A `by NAME -- <text>`, B `said “NAME” -- <text>`,
C `C:\\Users\\NAME\\Documents`.
"""
import zipfile

import pytest

from iemod_fetch import diagnostics, redact

WRITERS = ("utf-8", "cp874", "cp932", "cp936", "cp949", "cp950", "cp1250", "cp1251",
           "cp1252", "cp1253", "cp1254", "cp1255", "cp1256", "cp1257", "cp1258", "cp437",
           "cp850", "cp852", "cp857", "cp866")
# what the computer's page is, and a word it writes
READERS = {"utf-8": "café", "cp874": "ไฟล์", "cp932": "ファイル", "cp936": "中文",
           "cp949": "파일", "cp950": "檔案", "cp1250": "źródło", "cp1251": "файл",
           "cp1252": "café", "cp1253": "αρχείο", "cp1254": "dosyası", "cp1255": "קובץ",
           "cp1256": "ملف", "cp1257": "failą", "cp1258": "tệp"}
NAMES = ("Jérôme Dupont", "Şükrü Yılmaz", "Борис Иванов", "Ελένη", "王伟", "ソウタ",
         "김민준", "שרה", "محمد", "Nguyễn Văn An", "สมชาย", "jerome")
FORMS = {"A": "by {} -- ", "B": "said “{}” -- ", "C": "C:\\Users\\{}\\Documents "}
# a byte pair of the computer's page starts one byte early and swallows the
# name's end: what no reading of the line can give back (ADR-0073)
KNOWN = {("Борис Иванов", "cp1251", "cp932", "B"), ("محمد", "cp1256", "cp936", "B")}


def lines(name, reader):
    """{(name, writer, reader, form): the line's bytes}; a page that cannot
    write the name is skipped."""
    made = {}
    for writer in WRITERS:
        for form, shape in FORMS.items():
            try:
                made[(name, writer, reader, form)] = (
                    shape.format(name).encode(writer)
                    + READERS[reader].encode(reader if reader != "utf-8" else "cp1252"))
            except UnicodeEncodeError:
                continue
    return made


@pytest.mark.parametrize("reader", READERS)
def test_no_name_is_left_whatever_page_wrote_it(tmp_path, monkeypatch, reader):
    monkeypatch.setattr(diagnostics.locale, "getencoding", lambda: reader)
    plan = tmp_path / "install-plan"
    plan.mkdir()
    (plan / "WeiDU.log").write_text("")
    leaked = []
    for name in NAMES:
        made = lines(name, reader)
        (plan / "output.log").write_bytes(
            b"".join(f"{n:04d} ".encode() + data + b"\n"
                     for n, data in enumerate(made.values())))
        out = tmp_path / "r.zip"
        # no wrong refusal either: LeftOver fails the test
        diagnostics.write(str(out), str(tmp_path), {},
                          who=redact.Identity(users=(name,)))
        with zipfile.ZipFile(out) as archive:
            written = archive.read("output.log").decode().split("\n")
        leaked += [key for key, line in zip(made, written, strict=False)
                   if "<USER>" not in line or name in line]
    assert set(leaked) <= KNOWN, f"{len(leaked)} left: {leaked[:12]}"
