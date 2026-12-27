"""Profile search matches ordinary unaccented typing without changing stored names."""
from __future__ import annotations

from unicodedata import normalize

from mutaui.services.connection_profiles import ConnectionProfile, ConnectionProfileStore


def _store():
    # The real search method only uses the current in-memory profile list.
    store = object.__new__(ConnectionProfileStore)
    store.profiles = [
        ConnectionProfile(
            "accented", "Práce na serveru", "sync", "./a", "fixture:/b",
            tags=("Příprava", "Žluťoučký kůň"), favorite=True,
        ),
        ConnectionProfile(
            "ascii", "Prace jinde", "forward", "tcp:1", "tcp:2", tags=("Network",),
        ),
        ConnectionProfile(
            "tag", "Other name", "sync", "./c", "fixture:/d", tags=("ČÍSLO",),
        ),
        ConnectionProfile(
            "name", "Žluťoučký kůň", "sync", "./e", "fixture:/f", favorite=True,
        ),
    ]
    return store


def _ids(profiles):
    return [profile.id for profile in profiles]


def test_profile_search_matches_unaccented_name_and_tag():
    store = _store()
    assert _ids(store.search("prace")) == ["accented", "ascii"]
    assert _ids(store.search("PRÁCE")) == ["accented", "ascii"]
    assert _ids(store.search("priprava")) == ["accented"]
    assert _ids(store.search("cislo")) == ["tag"]
    assert _ids(store.search("zlutoucky kun")) == ["accented", "name"]


def test_profile_search_accepts_decomposed_equivalent_input():
    store = _store()
    query = normalize("NFD", "Příprava")
    assert _ids(store.search(query)) == ["accented"]
    assert _ids(store.search("  " + normalize("NFD", "Práce") + "  ")) == [
        "accented", "ascii"
    ]


def test_profile_search_preserves_kind_favorite_and_substring_semantics():
    store = _store()
    assert _ids(store.search("prace", kind="forward")) == ["ascii"]
    assert _ids(store.search("prace", kind="sync", favorites_only=True)) == ["accented"]
    assert _ids(store.search("", favorites_only=True)) == ["accented", "name"]
    assert _ids(store.search("  ", kind="sync")) == ["accented", "tag", "name"]
    assert _ids(store.search("netw")) == ["ascii"]
    assert _ids(store.search("prace priprava")) == []
    assert _ids(store.search("fixture:/b")) == []


def test_profile_search_never_normalizes_stored_identity_or_values():
    store = _store()
    before = tuple(store.profiles)
    result = store.search("Práce")
    assert result[0] is before[0]
    assert result[0].name == "Práce na serveru"
    assert result[0].tags == ("Příprava", "Žluťoučký kůň")
    assert tuple(store.profiles) == before


def test_existing_ascii_substring_and_empty_filters():
    store = _store()
    assert _ids(store.search("netw")) == ["ascii"]
    assert _ids(store.search("", favorites_only=True)) == ["accented", "name"]
    assert _ids(store.search("  ", kind="sync")) == ["accented", "tag", "name"]
    assert _ids(store.search("fixture:/b")) == []
