"""
Nothing that names the player is left in text that goes into the diagnostic
zip (ADR-0073): home folder, user name, full name and computer name, in the
forms logs write them. The identity is invented, so the tests run anywhere.
"""
import pytest

from iemod_fetch.redact import Identity, Redactor, decode

WIN = Identity(roots=(("C:\\Users\\Maria Rossi", "HOME"),
                      ("D:\\Giochi\\BG2EE", "GAME_BG2EE")),
               users=("Maria Rossi",), hosts=("PC-SALOTTO",))
NIX = Identity(roots=(("/home/mrossi", "HOME"), ("/home/mrossi/bg/mods", "MODS")),
               users=("mrossi",), hosts=("tana.lan",), names=("Mario De Rossi",))
LEAKS = ("maria rossi", "mariar~1", "pc-salotto", "mrossi", "tana", "mario de rossi")


def clean(identity, text):
    redactor = Redactor(identity)
    out = redactor.text(text)
    assert not [leak for leak in LEAKS if leak in out.casefold()], out
    assert redactor.residue(out) == [], out
    return out


@pytest.mark.parametrize("text", [
    r"C:\Users\Maria Rossi\mods\a.tp2",
    r"c:\users\MARIA ROSSI\mods",
    "C:/Users/Maria Rossi/mods",
    r'"dir": "C:\\Users\\Maria Rossi\\mods"',
    "file:///C:/Users/Maria%20Rossi/mods",
    "/c/Users/Maria Rossi/mods",
    r"C:\Users\MARIAR~1\AppData\Local\Temp",
    "backup of Maria Rossi on PC-SALOTTO.",
    "host=pc-salotto;",
])
def test_windows_forms(text):
    clean(WIN, text)


@pytest.mark.parametrize("text", [
    "/home/mrossi/games",
    "/var/home/mrossi/games",
    r"Z:\home\mrossi\bg\Baldur.exe",
    "/run/media/mrossi/disk/x",
    "file:///home/mrossi/x%20y",
    "%2Fhome%2Fmrossi%2Fx",
    "user mrossi@tana: done",
    "made by Mario De Rossi",
    "backup_mrossi_2.log",
])
def test_linux_forms(text):
    clean(NIX, text)


def test_known_folders_get_their_own_names_the_longest_first():
    assert clean(NIX, "/home/mrossi/bg/mods/ub/setup-ub.tp2") == "<MODS>/ub/setup-ub.tp2"
    assert clean(WIN, r"D:\Giochi\BG2EE\lang") == r"<GAME_BG2EE>\lang"


def test_other_accounts_and_passing_folders_are_removed():
    redactor = Redactor(NIX)
    assert redactor.text("/home/giulia/x") == "/home/<USER>/<ELSEWHERE>"
    assert redactor.text(r"C:\Users\Anna Verdi\x") == r"C:\Users\<USER>\<ELSEWHERE>"
    assert redactor.text("/run/user/1000/doc/ab12/BG") == "<ELSEWHERE>"
    assert redactor.text("/tmp/.mount_iemodAb3/usr/bin") == "<APP>/usr/bin"


def test_words_that_only_contain_a_name_are_kept():
    assert Redactor(NIX).text("tanaka and mrossini") == "tanaka and mrossini"
    assert Redactor(NIX).text("/home/mrossini/x") == "/home/<USER>/<ELSEWHERE>"


def test_a_one_or_two_letter_name_is_removed_from_paths_only():
    redactor = Redactor(Identity(roots=(("/home/al", "HOME"),), users=("al",)))
    assert redactor.text("al fine /home/al/x") == "al fine <HOME>/x"


def test_a_name_that_is_a_placeholders_word_does_not_eat_it():
    redactor = Redactor(Identity(roots=(("/home/user", "HOME"),), users=("user",),
                                 hosts=("host",)))
    out = redactor.text("/home/user/a by user on host")
    assert out == "<HOME>/a by <USER> on <HOST>"
    assert redactor.residue(out) == []


def test_a_folder_whose_name_only_starts_like_a_known_one_is_not_a_leftover():
    redactor = Redactor(Identity(roots=(("D:\\BG2", "GAME_BG2EE"),)))
    for text in ("D:\\BG2_backup", "D:\\BG2-old\\x", "D:\\BG2.bak"):
        assert redactor.text(text) == "<ELSEWHERE>" and redactor.residue(text) == []


def test_credentials_and_url_queries_are_removed():
    out = Redactor(NIX).text("https://me:secret@example.org/a?token=abc ghp_" + "a" * 36)
    assert out == "https://example.org/a?<removed> <TOKEN>"


def test_the_residue_check_finds_what_was_not_redacted():
    redactor = Redactor(NIX)
    assert redactor.residue(r"Z:\HOME\MROSSI\x") == ["name:USER", "path:HOME"]
    assert redactor.residue("on tana") == ["name:HOST"]


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "utf-16-le",
                                      "utf-16-be", "cp1252"])
def test_every_encoding_is_read(encoding):
    text = "path C:\\Users\\Maria Rossi\\Città\n"
    assert decode(text.encode(encoding)).replace("\r", "") == text


def test_a_name_in_another_code_page_is_still_found():
    identity = Identity(users=("Дмитрий",))
    text = decode("log of Дмитрий\n".encode("cp1251"))
    redactor = Redactor(identity)
    assert redactor.text(text) == "log of <USER>\n"


def test_utf_16_inside_an_utf_8_log_is_read_and_binary_is_refused():
    mixed = b"ok\n" + "mrossi".encode("utf-16-le") + b"\nok\n" * 20
    assert "mrossi" in decode(mixed)
    assert decode(bytes(range(256)) * 20) is None


# ------------------------------------------- the independent review of #171
@pytest.mark.parametrize("page, name", [
    ("cp1254", "Şükrü"), ("cp866", "Борис"), ("cp1251", "Ќирил"), ("cp932", "ソウタ"),
    ("cp936", "张伟明"), ("cp949", "김민수"), ("cp950", "陳小明"), ("cp1253", "Γιώργος"),
    ("cp1255", "דניאל"), ("cp1256", "محمد"), ("cp874", "สมชาย"), ("cp1258", "Nguyên"),
    ("cp857", "Şükrü")])
def test_a_name_in_any_code_page_is_removed_or_seen(page, name):
    identity = Identity(roots=((f"C:\\Users\\{name}", "HOME"),), users=(name,))
    for written in (name, name.upper()):
        try:
            data = f"C:\\Users\\{written}\\Documents for {written}\n".encode(page)
        except UnicodeEncodeError:
            continue
        redactor = Redactor(identity)
        assert redactor.residue(decode(data)), "the rescan is blind to it"
        out = redactor.text(decode(data))
        assert out == "<HOME>\\Documents for <USER>\n", out
        assert redactor.residue(out) == []


def test_the_computers_own_code_page_is_tried_before_cp1252():
    assert decode("Şükrü\n".encode("cp1254"), fallback="cp1254") == "Şükrü\n"


@pytest.mark.parametrize("text", [
    '"J\\u00e9r\\u00f4me Dupont" (a cut json',
    "J%c3%a9r%c3%b4me Dupont",
    "C:\\Users\\JEROME~1\\x",
    "C:\\Users\\JEROME~12\\x",
    "C:\\Users\\JRMEDU~1\\x",
])
def test_escaped_and_short_forms_are_removed(text):
    redactor = Redactor(Identity(roots=(("C:\\Users\\Jérôme Dupont", "HOME"),),
                                 users=("Jérôme Dupont",)))
    assert redactor.residue(text), "the rescan is blind to it"
    out = redactor.text(text)
    assert "upont" not in out and "~1" not in out, out
    assert redactor.residue(out) == []


def test_a_mixed_separator_is_cleaned_not_only_refused():
    redactor = Redactor(Identity(roots=(("/home/jo", "HOME"),), users=("jo",)))
    out = redactor.text(r'"\/home\/jo\/x"')
    assert out == r'"<HOME>\/x"' and redactor.residue(out) == []


def test_a_path_inside_another_folder_is_not_taken_for_the_home():
    redactor = Redactor(Identity(roots=(("/Users/jerome", "HOME"),), users=("jerome",)))
    out = redactor.text("/x/wine/drive_c/users/jerome/a")
    assert out == "<ELSEWHERE>" and redactor.residue(out) == []


def test_a_sentence_after_a_home_is_not_eaten():
    redactor = Redactor(Identity())
    assert redactor.text("/home/jerome is here /x") == "/home/<USER> is here /x"
    assert redactor.text(r"C:\Users\Mary Jane Watson\x") == r"C:\Users\<USER>\<ELSEWHERE>"


@pytest.mark.parametrize("secret", [
    "Authorization: Bearer abcDEF123456.ghiJKL",
    "token=0123456789abcdef0123456789abcdef01234567"])
def test_other_tokens_are_removed_and_commit_ids_kept(secret):
    out = Redactor(Identity()).text(secret + " commit 0123456789abcdef0123456789abcdef01234567")
    assert "<TOKEN>" in out and out.endswith("commit 0123456789abcdef0123456789abcdef01234567")


def test_another_accounts_name_with_spaces_goes_whole_whatever_the_slashes():
    for sep in ("\\", "\\\\", "/", "%5C"):
        text = sep.join(["C:", "Users", "Anna Verdi", "x"])
        shown = "\\" if sep == "%5C" else sep            # escapes are read whole
        assert Redactor(Identity()).text(text) == shown.join(["C:", "Users", "<USER>", "<ELSEWHERE>"])


# ------------------------------------------- the second review of #171
@pytest.mark.parametrize("name, wrote, reader, beside", [
    ("Jérôme Dupont", "utf-8", "cp936", "中文"),
    ("Şükrü", "utf-8", "cp1251", "Привет"),
    ("Борис", "cp866", "cp1251", ""),
    ("Şükrü", "cp857", "cp1254", "")])
def test_a_name_read_in_the_computers_code_page_is_removed(name, wrote, reader, beside):
    data = f"by {name}".encode(wrote) + b" -- " + beside.encode(reader) + b"\n"
    text = decode(data, fallback=reader)
    redactor = Redactor(Identity(users=(name,)), reader=reader)
    assert redactor.residue(text), "the rescan is blind to it"
    out = redactor.text(text)
    assert out.startswith("by <USER> -- "), out
    assert redactor.residue(out) == []


@pytest.mark.parametrize("text", [
    "C:%5CUsers%5CJ%C3%A9r%C3%B4me%20Dupont%5Cx",
    "file:///C:/Users/J%C3%A9r%C3%B4me%20Dupont/x",
    "/home/J%C3%A9r%C3%B4me%20Dupont",
    "by J%C3%A9r%C3%B4me%20Dupont",
    "by J%C3%A9r%C3%B4me+Dupont",
    "by \\u004a\\u00e9r\\u00f4me\\u0020Dupont",
    "J%E9r%F4me%20Dupont"])
def test_percent_and_escaped_names_go_whole(text):
    redactor = Redactor(Identity(roots=(("C:\\Users\\Jérôme Dupont", "HOME"),),
                                 users=("Jérôme Dupont",)))
    assert redactor.residue(text), "the rescan is blind to it"
    out = redactor.text(text)
    assert "upont" not in out, out
    assert redactor.residue(out) == []


def test_a_japanese_name_split_by_its_backslash_byte_goes_without_a_home_root():
    text = decode("C:\\Users\\ソウタ\\Documents\n".encode("cp932"))
    redactor = Redactor(Identity(users=("ソウタ",)))
    assert redactor.text(text) == "C:\\Users\\<USER>\\<ELSEWHERE>\n"


@pytest.mark.parametrize("name", ["王伟", "ソウタ", "김민"])
def test_a_short_name_in_a_script_without_spaces_is_removed(name):
    redactor = Redactor(Identity(users=(name,)))
    out = redactor.text(f"用户{name}的文件 and {name}.")
    assert name not in out and redactor.residue(out) == []


def test_wines_own_users_folder_is_not_the_windows_home():
    redactor = Redactor(Identity(roots=(("C:\\Users\\jerome", "HOME"),), users=("jerome",)))
    out = redactor.text("Z:\\home\\jerome\\.wine\\drive_c\\users\\jerome\\x")
    assert out == "Z:\\home\\<USER>\\<ELSEWHERE>"
    assert redactor.residue(out) == []
    assert redactor.text("c:\\users\\jerome\\x") == "<HOME>\\x"


def test_a_url_with_an_escaped_space_still_loses_its_query_and_credentials():
    out = Redactor(Identity()).text("https://me:pw@example.org/a%20b?sig=s3cret%20x end")
    assert out == "https://example.org/a b?<removed> end", out


def test_a_name_in_angle_brackets_is_not_taken_for_a_placeholder():
    redactor = Redactor(Identity(users=("zaphodx",)))
    assert redactor.residue("<ZAPHODX>")
    assert redactor.text("<ZAPHODX> %3CZAPHODX%3E") == "<<USER>> <<USER>>"


# ------------------------------------------- the third review of #171
@pytest.mark.parametrize("opening, name, closing", [
    ("“", "jerome", "”"), ("„", "Jürgen", "“"), ("‘", "jerome", "’")])
def test_a_name_beside_a_misread_quote_is_removed(opening, name, closing):
    redactor = Redactor(Identity(users=(name,)))
    for said in (f"said {opening}{name}{closing} -- ".encode() + "café".encode("cp1252"),
                 f"said {opening}{name}{closing} -- ".encode("cp1252")):
        out = redactor.text(decode(said + b"\n"))
        assert name not in out and redactor.residue(out) == [], out
    misread = f"said {opening}{name}{closing}".encode().decode("cp1252", "replace")
    assert redactor.residue(misread), "the rescan is blind to it"
    assert name not in redactor.text(misread)


@pytest.mark.parametrize("text", [
    "/home/J%C3%A9r%C3%B4me%2520Dupont/x",
    "C:%5CUsers%5CJ%25C3%25A9r%25C3%25B4me%2520Dupont%5Cx",
    "/home/jd%2575pont/x"])
def test_an_escape_of_an_escape_is_read(text):
    redactor = Redactor(Identity(users=("Jérôme Dupont", "jdupont")))
    assert redactor.residue(text), "the rescan is blind to it"
    out = redactor.text(text)
    assert "upont" not in out and "%75pont" not in out, out
    assert redactor.residue(out) == []


TOKEN = "ghp_" + "a" * 36


@pytest.mark.parametrize("text", [
    f"a%253Ftoken%253D{TOKEN}", f"https://x/a%3Ftoken%3D{TOKEN}", f"3D{TOKEN}"])
def test_an_escaped_token_is_removed_and_one_left_is_seen(text):
    redactor = Redactor(Identity())
    assert "token" in redactor.residue(text)
    out = redactor.text(text)
    assert TOKEN not in out and "><" not in out, out
    assert redactor.residue(out) == []


def test_escaped_control_characters_stay_escaped():
    text = "a%0Ab%00c \\u0000 \\u001b %7F"
    out = Redactor(Identity()).text(text)
    assert out.startswith("a%0Ab%00c \\u0000 \\u001b ") and "\n" not in out, out


def test_a_home_ends_before_an_escape_left_undecoded():
    assert Redactor(Identity()).text("/home/anna%0Ax") == "/home/<USER>%0Ax"
    assert Redactor(Identity()).text("/home/100%sure/x") == "/home/<USER>/<ELSEWHERE>"


# ------------------------------------------ the fourth review of #171
@pytest.mark.parametrize("name, said", [
    ("王伟", "正在安装 王伟BG2EE 的日志，用户王伟123"),
    ("ソウタ", "ソウタMod をインストール中、ソウタ2"),
    ("김민준", "김민준PC 에서 실행"),
    ("สมชาย", "ผู้ใช้สมชายPC")])
def test_a_name_in_a_script_without_spaces_goes_beside_latin_letters(name, said):
    redactor = Redactor(Identity(users=(name,)))
    assert redactor.residue(said), "the rescan is blind to it"
    out = redactor.text(said)
    assert name not in out and redactor.residue(out) == [], out


def test_a_quote_in_utf_8_stays_one_on_a_line_of_another_page():
    data = "said “jerome” -- ".encode() + "café".encode("cp1252")
    assert decode(data) == "said “jerome” -- café"


def test_a_name_is_looked_for_as_the_stretches_would_read_it():
    """"Р’" in cp1251 is also the utf-8 of "В": the stretches read it so."""
    name = "Р’ Иван"
    text = decode(f"by {name}\n".encode("cp1251"), fallback="cp1251")
    assert text == "by В Иван\n"
    redactor = Redactor(Identity(users=(name,)), reader="cp1251")
    assert redactor.residue(text)
    assert redactor.text(text) == "by <USER>\n"


def test_the_rescan_sees_a_name_after_the_second_half_of_a_byte_pair():
    text = decode("“jerome”\n".encode("cp932"))
    assert text == "\ufffdgjerome\ufffdh\n"
    redactor = Redactor(Identity(users=("jerome",)))
    assert redactor.residue(text) == ["name:USER"]
    assert redactor.text(text) == "\ufffdg<USER>\ufffdh\n"


def test_an_escape_three_deep_is_read():
    redactor = Redactor(Identity(users=("jdupont",)))
    assert redactor.residue("/x/jd%252575pont")
    assert "pont" not in redactor.text("/x/jd%252575pont")


def test_a_letter_that_folds_to_two_does_not_hide_a_neighbour():
    redactor = Redactor(Identity(users=("jerome",)))
    assert redactor.residue("ßgjerome") == ["name:USER"]


def test_a_short_folder_under_the_players_name_is_not_taken_for_one_at_the_root():
    """`/x` chosen once in a file dialog, and `/games/Anna Rossi/x` in a log: the name
    goes, and what is left is not `/x`. The whole report was refused for it."""
    who = Identity(roots=(("/x", "FOLDER"),), users=("Rossi",))
    red = Redactor(who)
    text = red.text("Copying games/Anna Rossi/x and /x/y")
    assert text == "Copying games/Anna <USER>/x and <FOLDER>/<ELSEWHERE>" and red.residue(text) == []
    assert red.residue("at /x/y") == ["path:FOLDER"]
    deeper = Redactor(Identity(roots=(("/x", "FOLDER"), ("/mnt/bg", "GAME"))))
    assert deeper.text("/mnt/bg/x/y log>/x/y") == "<GAME>/x/y log><FOLDER>/<ELSEWHERE>"
    # a folder of Windows' without its drive too, as \\x is written there
    windows = Redactor(Identity(roots=(("D:\\x", "FOLDER"), ("C:\\bg", "GAME"), ("C:\\c", "MODS"))))
    assert windows.text("C:\\bg\\x, C:\\bg/c/c, \\x\\y") == "<GAME>\\x, <GAME>/c/c, <FOLDER>/<ELSEWHERE>"


@pytest.mark.parametrize("text,out", [
    # with no quotes: a surname, a % in a name, a redirection
    ("/mnt/disk/Mario Rossi: No such file", "<ELSEWHERE>: No such file"),
    ("cannot stat /mnt/disk/Mario Rossi now", "cannot stat <ELSEWHERE> now"),
    ("/mnt/Slarti 50%10 Prefect/y", "<ELSEWHERE>"), ("ECHO>/mnt/slarti/x", "ECHO><ELSEWHERE>"),
    ("/home/Slarti Prefect", "/home/<USER>"), ("/home/slarti ERROR", "/home/<USER> ERROR"),
    ("/mnt/\u0434\u0438\u0441\u043a/\u0418\u0432\u0430\u043d \u041f\u0435\u0442\u0440\u043e\u0432 \u043d\u0435\u0442",
     "<ELSEWHERE> \u043d\u0435\u0442"),
    ("[/mnt/games/bg2] WeiDU version 25100", "[<ELSEWHERE>] WeiDU version 25100"),
    ("/mnt/x/WeiDU-BGEE.log Installing", "<ELSEWHERE>/WeiDU-BGEE.log Installing"),
    # a file somebody named, and a disk on a Mac
    ("/mnt/x/Ford Prefect.log", "<ELSEWHERE>"), ("/mnt/x/setup-ub.debug", "<ELSEWHERE>/setup-ub.debug"),
    ("/System/Volumes/Data/Volumes/Slarti/x", "<ELSEWHERE>"),
    ("/System/Library/x.dylib", "/System/Library/x.dylib"),
    # a chosen folder's files
    ("/x/Ford Prefect.log", "<FOLDER>/<ELSEWHERE>"), ("'/x/a b'", "'<FOLDER>/<ELSEWHERE>'"),
    ("written: /x/iemod-fetch-report.zip. Check it", "written: <FOLDER>/<ELSEWHERE>/iemod-fetch-report.zip. Check it"),
    ("run ['/x/a b/weidu', '--version']", "run ['<FOLDER>/<ELSEWHERE>/weidu', '--version']"),
    ("/x/weidu.log", "<FOLDER>/<ELSEWHERE>/weidu.log"), ("/x is", "<FOLDER> is"),
    # a traceback is of use only with its files
    ('File "/app/lib/python3.14/site-packages/iemod_fetch/api.py", line 3',
     'File "<ELSEWHERE>/python3.14/site-packages/iemod_fetch/api.py", line 3'),
    ('File "/mnt/slarti/iemod_fetch/gui/page.py", line 3', 'File "<ELSEWHERE>/iemod_fetch/gui/page.py", line 3'),
    ('File "/mnt/slarti/my own.py", line 3', 'File "<ELSEWHERE>", line 3'),
])
def test_what_the_first_report_that_hides_all_still_told(text, out):
    """Left by the review of #254 for after 4.6.0."""
    red = Redactor(Identity(roots=(("/x", "FOLDER"),)))
    assert red.text(text) == out and red.text(out) == out and red.residue(out) == []


def test_a_windows_folder_with_no_letter_goes_whatever_is_before_it():
    r"""It stayed after `z\\`, and the second look said nothing; after ">" it refused the zip."""
    red = Redactor(Identity(roots=((r"D:\Giochi Slarti\bg2", "GAME"), (r"D:\bg", "MODS"))))
    for text, out in ((r"z\\Giochi Slarti\bg2", "z<GAME>"), (r"x/\Giochi Slarti\bg2\y", r"x<GAME>\y"),
                      (r"ECHO>\Giochi Slarti\bg2\x", r"ECHO><GAME>\x")):
        assert red.residue(text) == ["path:GAME"]
        assert red.text(text) == out and red.residue(out) == []
    assert red.text(r"override\bg\x") == r"override\bg\x" and red.residue(r"override\bg\x") == []


@pytest.mark.parametrize("folder", [r"D:\bg", r"D:\Giochi\bg2", "/x", "/mnt/bg"])
@pytest.mark.parametrize("before", ["7z -o", "'-o", "~-o", "-o", "(-o", "a-o", "/-o", "--o", "1-o"])
def test_both_looks_agree_on_an_option(folder, before):
    """One that saw a folder where the other did not refused the whole zip."""
    red = Redactor(Identity(roots=((folder, "GAME"),)))
    bare = folder[2:] if folder[1] == ":" else folder
    assert red.residue(red.text(before + bare + " y")) == []
    if before in ("7z -o", "'-o", "~-o", "-o", "(-o"):
        assert red.text(before + bare + " y") == before + "<GAME> y"


def test_a_home_whose_name_goes_on_is_no_option():
    red = Redactor(Identity(roots=(("/x", "FOLDER"),), users=("ford",)))
    out = red.text("at /home/ford-b/x")
    assert "ford" not in out and red.residue(out) == []


FIRST = ["/mnt/a", "/home/x", "/mnt/disk/Mario Rossi", "/mnt/x/a.log", "/x", r"D:\Backup\a", r"C:\Tools", "E:/Scelta/a",
         r"C:\Users\giulia", r"\\nas\share\a", r"D:\Giochi\bg2", r"-oD:\a\b"]


@pytest.mark.parametrize("first", FIRST)
@pytest.mark.parametrize("second", ["/mnt/Slarti/Prefect/x", "/mnt/Slarti Prefect/x", "/home/Slarti/Prefect", r"C:\Slarti\Prefect\x",
                                    r"D:\Slarti Prefect\bin", "E:/Slarti/Prefect", r"\\nas\Slarti\Prefect\x",
                                    r"C:\Users\Slarti\Prefect", r"-oD:\Slarti\Prefect", "-o/mnt/Slarti/Prefect"])
def test_the_second_of_two_paths_is_never_read(first, second):
    """The drive's letter was taken for the first one's surname (review of #266)."""
    red = Redactor(Identity(roots=(("/x", "FOLDER"), (r"D:\Giochi\bg2", "GAME"))))
    for text in (f"copy {first} {second}", f"{first} {second} now", f"{first} {second}: {first}"):
        out = red.text(text)
        assert "Slarti" not in out and "Prefect" not in out and red.residue(out) == [], (text, out)


def test_what_is_hidden_is_not_hidden_again():
    red = Redactor(Identity(roots=(("/x", "FOLDER"),), users=("ford",)))
    once = red.text(r"/x\Users\ford\a, '/x/Users/ford'")
    assert red.text(once) == once


def test_nothing_of_somebody_elses_home_is_told():
    """Its name was gone, and the folders in it were not: `Anna's thesis`."""
    red = Redactor(NIX)
    assert red.text("'/home/giulia/Tesi di Anna/x y'") == "'/home/<USER>/<ELSEWHERE>'"
    assert red.text(r"C:\Users\giulia\AppData\Local\Temp\Anna Rossi\a.tp2") == r"C:\Users\<USER>\<ELSEWHERE>/a.tp2"


@pytest.mark.parametrize("text,out", [
    ("7z x '-o/mnt/disk/Anna Rossi/mods/.staging/a' -y", "7z x '-o<ELSEWHERE>' -y"),
    ("7z x -o/mnt/disk/x -y", "7z x -o<ELSEWHERE> -y"),
    ("--manifest=/mnt/anna/m.json, '--log=/mnt/anna b/c d'", "--manifest=<ELSEWHERE>, '--log=<ELSEWHERE>'"),
    ("cannot read \"/media/disk/D'Angelo old/WeiDU log\"", 'cannot read "<ELSEWHERE>"'),
    ("open /mnt/D'Angelo/x failed", "open <ELSEWHERE> failed"),
    ("['/mnt/a b/c d', '/srv/anna/mod_installer', 'x']", "['<ELSEWHERE>', '<ELSEWHERE>/mod_installer', 'x']"),
    (r"run D:\Anna Rossi\WeiDU\weidu.exe --game", "run <ELSEWHERE>/weidu.exe --game"),
    (r'"D:\\Anna\\b c"', '"<ELSEWHERE>"'), (r"at \\\\nas-anna\\games\\x now", "at <ELSEWHERE> now"),
    ("file:///mnt/anna%20rossi/x", "file:<ELSEWHERE>"),
    # a Windows disk after slashes: its letter was taken for the one name of a lone "/D"
    (r"file://D:\a b\c", "file://<ELSEWHERE>"), ("file:///D:/a%20b/c", "file:///<ELSEWHERE>"),
    (r"file:///C:\Users\giulia\x y/z", r"file:///C:\Users\<USER>\<ELSEWHERE>"),
    ("note:/D:/Anna B/c", "note:/<ELSEWHERE>"), (r"x -o/D:\Anna B/c", "x -o/<ELSEWHERE>"),
    ("COPY ~/mnt/anna/x.itm~ ~override~", "COPY ~<ELSEWHERE>~ ~override~"),
    ("Copying 1 file from /mnt/anna/a/x.itm to override/x.itm", "Copying 1 file from <ELSEWHERE> to override/x.itm"),
    ("/mnt/anna b/weidu ub/setup-ub.tp2 --game .", "<ELSEWHERE>/weidu ub/setup-ub.tp2 --game ."),
    ("(/srv/anna/x).", "(<ELSEWHERE>)."), ("weidu >/mnt/anna/x 2>/dev/null", "weidu ><ELSEWHERE> 2>/dev/null"),
])
def test_a_folder_nobody_thought_of_is_hidden(text, out):
    """The known ones are never all of them: a temporary folder, a disk, the game's
    old place (review of #254)."""
    red = Redactor(NIX)
    assert red.text(text) == out and red.text(out) == out and red.residue(out) == []


@pytest.mark.parametrize("text", [
    "override/x.itm and mods/ub/setup-ub.tp2, data\\25areas.bif", "and/or, 3/4, 31/12/2026, n/a, /help, a / b",
    "https://example.org/anna/x and http://127.0.0.1:8791/a/b.zip", "/usr/lib/x.so /etc/os-release /proc/1/exe",
    r"C:\Windows\System32\cmd.exe C:\Program Files (x86)\7-Zip\7z.exe", "[./override/x.itm] ../a/b",
    "<GAME>/override/x.itm <HOME>/a b/c", "ub.tp2 #0: 12:30 C: x", "~eet/eet.tp2~ #0 #0 // a: b/c",
    "/home/<USER> is", "in /home/<USER>/"])
def test_what_is_no_folder_of_the_players_stays(text):
    assert Redactor(NIX).text(text) == text


def test_an_options_letter_does_not_hide_a_known_folder_from_the_second_look():
    red = Redactor(Identity(roots=(("/home/anna rossi", "HOME"),)))
    assert red.text("7z -o/home/anna rossi/x") == "7z -o<HOME>/x"
    assert red.residue("7z -o/home/anna rossi/x") == ["path:HOME"]


def test_windows_own_short_names_refuse_no_report():
    red = Redactor(Identity(roots=((r"C:\Program Files\WeiDU", "PROGRAMS"),)))
    assert red.residue(red.text(r"C:\PROGRA~1\7-Zip\7z.exe and C:\PROGRA~2\x")) == []
    assert red.residue(r"C:\PROGRA~1\WeiDU\x, C:\Program Files\WeiDU\x") == ["path:PROGRAMS"]


@pytest.mark.parametrize("piece", ["/", "/a", "a ", "/a b", "/a b c d e f g h", "'/a", "'/a '", "\\", "\\\\a\\",
                                   "C:\\", "~/a", "-o/", "<USER>/", "' ", "/a.b ", "/a B", " B", "/x/", ">/", "/iemod_fetch/a"])
@pytest.mark.parametrize("before", ["", "'", 'x "'])
@pytest.mark.parametrize("who", [NIX, Identity(roots=((r"D:\Giochi\BG2EE", "GAME"),))], ids=["nix", "windows"])
def test_a_long_line_takes_no_time(piece, before, who):
    import time
    text = before + piece * (100_000 // len(piece))
    began = time.monotonic()
    Redactor(who).text(text)
    assert time.monotonic() - began < 5
