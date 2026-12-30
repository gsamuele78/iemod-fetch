"""
Language codes: every spelling a tp2, a catalogue or a player uses for a
language, and which mods a preference offers (ADR-0024). Pure, and at the
bottom of the layers, so the mod list (available.py) can name a mod's
languages as codes; languages.py does the rest of ADR-0024.
"""
import re
from collections.abc import Sequence

from .naming import normalize_key

# canonical code -> every spelling seen in tp2 LANGUAGE declarations, in the
# catalogues and in what an operator would type. Lower-case, without accents
# where tp2s vary. lcc-docs writes a country for some languages (cn, kr, cz,
# br, jp, se, ua: 466 of its 2,273 mods), krion64 a BCP 47 tag (zh-cn); the
# same mods in both, side by side, say which language each means.
_ALIASES: dict[str, tuple[str, ...]] = {
    "en_US": ("english", "american", "en", "en_us", "en_gb", "en-us", "en-gb",
              "eng", "anglais", "englisch", "inglese", "ingles"),
    "it_IT": ("italian", "italiano", "it", "it_it", "ita"),
    "fr_FR": ("french", "francais", "francaise", "fr", "fr_fr", "fra", "fre"),
    "de_DE": ("german", "deutsch", "de", "de_de", "ger", "deu", "allemand"),
    "es_ES": ("spanish", "espanol", "castellano", "castilian", "es", "es_es",
              "spa"),
    "pl_PL": ("polish", "polski", "pl", "pl_pl", "pol"),
    "ru_RU": ("russian", "russkiy", "ru", "ru_ru", "rus"),
    "pt_BR": ("portuguese", "portugues", "brazilian", "brasileiro", "pt",
              "pt_br", "pt-br", "br", "pt_pt", "por"),
    "cs_CZ": ("czech", "cesky", "cestina", "cs", "cs_cz", "cze", "cz"),
    "zh_CN": ("chinese", "schinese", "zh", "zh_cn", "zh-cn", "chs", "cn"),
    "ja_JP": ("japanese", "ja", "ja_jp", "jpn", "jp"),
    "ko_KR": ("korean", "ko", "ko_kr", "kor", "kr"),
    "uk_UA": ("ukrainian", "uk", "uk_ua", "ukr", "ua"),
    "nl_NL": ("dutch", "nederlands", "nl", "nl_nl"),
    "hu_HU": ("hungarian", "magyar", "hu", "hu_hu"),
    "tr_TR": ("turkish", "turkce", "tr", "tr_tr"),
    "sv_SE": ("swedish", "svenska", "sv", "sv_se", "se"),
}
# Every language a preference can name: (code, English name), for a UI's list.
LANGUAGES: tuple[tuple[str, str], ...] = tuple(
    (code, names[0].capitalize()) for code, names in _ALIASES.items())
_LOOKUP = {alias: code for code, names in _ALIASES.items() for alias in names}
_FOLD = str.maketrans("àáâãäçèéêëìíîïñòóôõöùúûüčěřšž", "aaaaaceeeeiiiinooooouuuucersz")


def _fold(text: str) -> str:
    return text.strip().lower().translate(_FOLD)


def canonical(text: str) -> str | None:
    """The language a name, code or language path means; None if unknown."""
    folded = _fold(text or "")
    if not folded:
        return None
    last = re.split(r"[\\/]", folded.rstrip("\\/"))[-1]
    # a BCP 47 tag's dash is the codes' underscore (it-IT, zh-cn)
    for whole in (last, folded, last.replace("-", "_"), folded.replace("-", "_")):
        if whole in _LOOKUP:
            return _LOOKUP[whole]
    # "American English", "Italiano (traduzione di ...)": the language is a
    # word of the name, but only the FIRST word that is a language counts -
    # later words are credits ("traduccion de X" must not read as German).
    for word in re.findall(r"[a-z_]+", last):
        if word in _LOOKUP and len(word) > 2:
            return _LOOKUP[word]
    return None


# ------------------------------------------------- the mods a preference offers
# Never hidden for their language: what an EET install is built on.
ALWAYS_OFFERED = frozenset(normalize_key(name) for name in
                           ("EET", "EET_end", "dlcmerger", "eefixpack"))


def mod_languages(names) -> tuple[str, ...]:
    """The languages a source names for a mod, as codes, in order and once
    each; a name no alias knows is left out."""
    out: list[str] = []
    for name in names or ():
        code = canonical(str(name)) if name else None
        if code and code not in out:
            out.append(code)
    return tuple(out)


def language_verdict(languages: Sequence[str], preference: Sequence[str], *,
                     text_free: bool = False, any_language: bool = False,
                     chosen: bool = False, key: str = "") -> str:
    """
    What the mods page does with a mod, for a language preference:

    * "shown" - it offers a preferred language, or every language
      (`any_language`: BWS-NG's `all`), or nothing is preferred, or it is
      one of ALWAYS_OFFERED;
    * "hidden" - a language it offers is known and none is preferred;
    * "kept" - as "hidden", but the player chose it: shown, and said;
    * "unknown" - no language of it is known (no source lists one, or none
      that an alias knows): unknown is not "does not have it";
    * "no text" - its own tp2 declares no LANGUAGE (`text_free`): nothing to
      translate.
    """
    if not preference or any_language or key in ALWAYS_OFFERED:
        return "shown"
    if not languages:
        return "no text" if text_free else "unknown"
    if any(code in preference for code in languages):
        return "shown"
    return "kept" if chosen else "hidden"
