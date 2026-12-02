"""Portable import decisions preserve stable IDs, reviewed state and skipped data."""

from dataclasses import replace

import pytest

from mutaui.services import ignore_presets, portable_bundle
from mutaui.services.connection_profiles import ConnectionProfileStore
from mutaui.services.ignore_presets import IgnorePresetError, IgnorePresetStore, preset_to_record
from mutaui.services.portable_bundle import PortableBundleError


@pytest.fixture(params=["profiles", "ignores"])
def import_case(request, tmp_path):
    if request.param == "profiles":
        store = ConnectionProfileStore(tmp_path / "profiles.json")
        original = store.create("Reviewed", "host:/source", "host:/target", kind="sync")

        def apply(incoming, choices):
            bundle = portable_bundle.load_bundle(
                portable_bundle.build_bundle(incoming, {}, app_version="test").text
            )
            assert bundle.valid
            return portable_bundle.apply_profile_import(store, bundle, choices)

        return store, original, apply, PortableBundleError, "profiles"
    store = IgnorePresetStore(tmp_path / "ignores.json")
    original = store.create("Reviewed", ("build/", "!build/retained.txt"))

    def apply(incoming, choices):
        return ignore_presets.apply_preset_import(
            store, [preset_to_record(p) for p in incoming], choices
        )

    return store, original, apply, IgnorePresetError, "presets"


@pytest.mark.parametrize("decision", ["merge", "create", "skip"])
def test_import_stable_id_conflict_requires_the_selected_resolution(import_case, decision):
    store, original, apply, _, attr = import_case
    incoming = replace(original, name="Incoming change", updated_at="2026-12-02T12:00:00Z")
    before = store.path.read_bytes()

    assert apply([incoming], {original.id: decision}) == (decision,)

    persisted = getattr(type(store)(store.path), attr)
    assert persisted == getattr(store, attr)
    if decision == "merge":
        assert persisted == [incoming]
        assert persisted[0].id == original.id
    elif decision == "create":
        assert len(persisted) == 2 and persisted[0] == original
        assert persisted[1].id != original.id
        assert replace(persisted[1], id=original.id) == incoming
    else:
        assert persisted == [original]
        assert store.path.read_bytes() == before


@pytest.mark.parametrize("decision", ["replace", "merge"])
def test_unreviewed_or_inapplicable_import_decision_cannot_partially_save(import_case, decision):
    store, original, apply, error, attr = import_case
    first = replace(original, id="first-new", name="First new item")
    second = replace(original, id="second-new", name="Second new item")
    before = store.path.read_bytes()
    backups = set(store.path.parent.glob("*.bak"))

    with pytest.raises(error, match="Invalid import choice|Merge is available only"):
        apply([first, second], {first.id: "create", second.id: decision})

    assert store.path.read_bytes() == before
    assert getattr(store, attr) == [original]
    assert set(store.path.parent.glob("*.bak")) == backups


def test_import_with_no_selected_decisions_preserves_both_new_and_conflicting_rows(import_case):
    store, original, apply, _, attr = import_case
    before = store.path.read_bytes()
    assert apply([replace(original, name="Conflict"), replace(original, id="new")], {}) == (
        "skip",
        "skip",
    )
    assert store.path.read_bytes() == before
    assert getattr(store, attr) == [original]


def test_corrupt_local_store_blocks_import_before_replacing_any_bytes(import_case):
    store, original, apply, error, attr = import_case
    corrupt = b'{"future": "preserve this generation"}'
    store.path.write_bytes(corrupt)

    with pytest.raises(error, match="became invalid|changed after preview"):
        apply([replace(original, name="Incoming")], {original.id: "merge"})

    assert store.path.read_bytes() == corrupt
    assert getattr(store, attr) == [original]


def test_ignore_import_preview_distinguishes_identity_from_equivalent_content(tmp_path):
    store = IgnorePresetStore(tmp_path / "ignores.json")
    original = store.create("Project", ("build/",))
    candidates = [
        original,
        replace(original, name="Conflicting name"),
        replace(original, id="equivalent"),
        replace(original, id="new", patterns=("dist/",)),
    ]
    rows = ignore_presets.preview_preset_import(
        [preset_to_record(p) for p in candidates], store.presets
    )
    assert [row.action for row in rows] == ["skip", "conflict", "skip", "create"]
    assert "Same ID" in rows[0].reason
    assert "Equivalent" in rows[2].reason
    assert store.presets == [original]


def test_profile_preview_handles_equivalent_content_without_losing_original_id(tmp_path):
    store = ConnectionProfileStore(tmp_path / "profiles.json")
    original = store.create("Project", "host:/source", "host:/target", kind="sync")
    equivalent = replace(original, id="another-id")
    loaded = portable_bundle.load_bundle(
        portable_bundle.build_bundle([equivalent], {}, app_version="test").text
    )
    (preview,) = portable_bundle.preview_profile_import(loaded, store.profiles)
    assert preview.action == "skip" and "Equivalent" in preview.reason
    assert portable_bundle.apply_profile_import(store, loaded, {}) == ("skip",)
    assert store.profiles == [original]


def test_invalid_bundle_never_produces_a_reviewable_profile_preview():
    with pytest.raises(PortableBundleError, match="invalid bundle"):
        portable_bundle.preview_profile_import(portable_bundle.load_bundle("invalid"), [])


@pytest.mark.parametrize("preferences", [{"language": "unknown"}, {"theme": "invalid"}])
def test_export_rejects_invalid_preferences_without_emitting_importable_payload(preferences):
    result = portable_bundle.build_bundle([], preferences, app_version="test")
    assert not result.valid and not result.text and result.warnings


@pytest.mark.parametrize("presets", ["not-a-list", [{}] * 10001])
def test_export_rejects_unbounded_or_nonrecord_preset_collection(presets):
    result = portable_bundle.build_bundle([], {}, app_version="test", ignore_presets=presets)
    assert not result.valid and not result.text
    assert "bounded list" in result.warnings[0]


def test_export_measures_serialized_utf8_size_before_returning_payload(monkeypatch):
    monkeypatch.setattr(portable_bundle, "MAX_BUNDLE_BYTES", 128)
    result = portable_bundle.build_bundle([], {}, app_version="č" * 64)
    assert not result.valid and not result.text
    assert "size limit" in result.warnings[0]


def test_missing_ignore_preset_update_preserves_current_generation(tmp_path):
    store = IgnorePresetStore(tmp_path / "presets.json")
    original = store.create("Retained", ("build/",))
    before = store.path.read_bytes()
    with pytest.raises(KeyError, match="unknown-id"):
        store.update("unknown-id", name="Lost edit", patterns=("dist/",))
    assert store.presets == [original] and store.path.read_bytes() == before


def test_ignore_search_matches_description_and_tolerates_surrounding_space(tmp_path):
    store = IgnorePresetStore(tmp_path / "presets.json")
    first = store.create("Build", ("build/",), "Temporary PYTHON products")
    store.create("Assets", ("dist/",), "Static site assets")
    assert store.search("  python  ") == (first,)
    assert len(store.search()) == 2
    assert store.search("not present") == ()


@pytest.mark.parametrize("path", ["", "bad\0path", "/", "a/../b", "./a", "C:/outside"])
def test_ignore_explanation_rejects_nonrelative_or_ambiguous_paths(path):
    with pytest.raises(IgnorePresetError):
        ignore_presets.explain_ignore_path(path, session_rules=("**",))


@pytest.mark.parametrize(
    ("path", "rule", "ignored"),
    [
        ("build/file.txt", "/build/", True),
        ("nested/build/file.txt", "/build/", False),
        ("nested/cache/build/file.txt", "cache/build/", True),
        ("cache/build/file.txt", "cache/build/", True),
        ("cache/other/file.txt", "cache/build/", False),
        ("build/file.txt", "/", False),
    ],
)
def test_ignore_explanation_preserves_root_anchor_and_directory_boundaries(path, rule, ignored):
    result = ignore_presets.explain_ignore_path(path, session_rules=(rule,))
    assert result.ignored is ignored
    assert result.rule_count == 1
    assert result.matched_rule == (rule if ignored else None)
    assert "Approximate" in result.note
