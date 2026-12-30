"""lcc-docs' `compatibilities.conflicts`: read, and never shown until now."""

import json
from pathlib import Path

import pytest

from iemod_fetch import api
from iemod_fetch.catalogues import CatalogueSet


def _record(ident, tp2, conflicts=(), name=None):
    return {"id": ident, "tp2": tp2, "name": name or tp2.upper(),
            "compatibilities": {"conflicts": list(conflicts)}}


@pytest.fixture
def catalogue(tmp_path):
    path = tmp_path / "mods.json"
    path.write_text(json.dumps([
        _record(1, "alpha", [2, 3, 4, "ToB"]), _record(2, "beta", [1]),
        _record(3, "alpha"),                  # the same mod listed twice
        _record(4, "gamma"),                  # not installed
    ]), encoding="utf-8")
    return str(path)


def test_each_listed_pair_is_named_once(catalogue):
    [(_source, a, b)] = CatalogueSet.load([catalogue]).conflicting_pairs({"alpha", "beta"})
    assert (a, b) == (("alpha", "ALPHA"), ("beta", "BETA"))


def test_a_few_words_stay_a_note(catalogue):
    entry = CatalogueSet.load([catalogue]).lookup("alpha")
    assert any("does not work with ToB" in note for note in entry.advisories())


def _log(tmp_path, *mods):
    path = tmp_path / "WeiDU.log"
    path.write_text("".join(f"~{m}/{m}.tp2~ #0 #0 // {m}\n" for m in mods), encoding="utf-8")
    return str(path)


def _check(tmp_path, catalogue, rules=()):
    settings = api.Settings(weidu_log=[_log(tmp_path, "alpha", "beta")], rules=list(rules),
                            catalogue=[catalogue], quiet=True,
                            target=str(tmp_path / "Mods"), data_dir=str(tmp_path / "data"))
    installed = api.parse_weidu_files([api.split_log_spec(settings.weidu_log[0])])
    analysis = api._check_rules(settings, installed, api._Silent())
    return api._conflict_report(settings, analysis, None)


def test_a_listed_pair_is_a_warning(tmp_path, catalogue):
    [finding] = _check(tmp_path, catalogue).findings
    assert (finding.kind, finding.severity) == ("incompatible", "warning")
    assert "gives no reason" in finding.reason


def test_a_rule_that_names_the_pair_replaces_it(tmp_path, catalogue):
    rules = tmp_path / "incompatibilities.json"
    rules.write_text(json.dumps({"rules": [{"rule": "beta(5):alpha(0)",
                                            "severity": "error"}]}), encoding="utf-8")
    assert _check(tmp_path, catalogue, [str(rules)]).findings == []


def test_the_wizard_shows_it_too(tmp_path, catalogue):
    data = tmp_path / "data"
    cached = api.datasync.data_paths(str(data))
    assert cached.catalogue is None            # nothing synced yet
    where = data / "lcc-docs" / "db"
    where.mkdir(parents=True)
    (where / "mods.json").write_bytes(Path(catalogue).read_bytes())
    result = api.selection_conflicts("BG2EE", [("alpha/alpha.tp2", 0), ("beta/beta.tp2", 0)],
                                     folder=str(tmp_path), data_dir=str(data))
    assert [f["severity"] for f in result["findings"]] == ["warning"]
