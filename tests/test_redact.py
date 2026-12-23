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
    assert redactor.text("/home/giulia/x") == "/home/<USER>/x"
    assert redactor.text(r"C:\Users\Anna Verdi\x") == r"C:\Users\<USER>\x"
    assert redactor.text("/run/user/1000/doc/ab12/BG") == "/run/user/<UID>/doc/ab12/BG"
    assert redactor.text("/tmp/.mount_iemodAb3/usr/bin") == "<APP>/usr/bin"


def test_words_that_only_contain_a_name_are_kept():
    assert Redactor(NIX).text("tanaka and mrossini") == "tanaka and mrossini"
    assert Redactor(NIX).text("/home/mrossini/x") == "/home/<USER>/x"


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
        assert redactor.text(text) == text and redactor.residue(text) == []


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
