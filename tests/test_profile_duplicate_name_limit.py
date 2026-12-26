"""The default duplicate action must keep a valid maximum-length profile name."""
import pytest

from mutaui.services.connection_profiles import (
    ProfileStoreError, _parse_profile, _profile_json, duplicate_profile,
)


def _profile(name):
    return _parse_profile({
        "id": "synthetic-original", "name": name, "kind": "sync",
        "endpoint_a": "host:/source", "endpoint_b": "host:/destination",
        "tags": ["test"], "favorite": True, "defaults": {},
        "created_at": "2026-01-01", "updated_at": "2026-01-01",
    })


@pytest.mark.parametrize("name", ["x" * 116, "x" * 119, "x" * 120, "ž" * 120])
def test_default_duplicate_name_is_valid_at_profile_name_boundary(name):
    original = _profile(name)
    duplicate = duplicate_profile(original)
    # This is the exact validator used by ConnectionProfileStore._save_locked.
    checked = _parse_profile(_profile_json(duplicate))
    assert checked.name.endswith(" copy")
    assert len(checked.name) <= 120
    assert checked.name == name[:115].rstrip() + " copy"
    assert checked.id != original.id and original.favorite and not checked.favorite
    assert (checked.endpoint_a, checked.endpoint_b, checked.tags, checked.defaults) == (
        original.endpoint_a, original.endpoint_b, original.tags, original.defaults
    )


def test_default_and_explicit_short_names_are_unchanged():
    original = _profile("Existing")
    assert duplicate_profile(original).name == "Existing copy"
    assert duplicate_profile(original, name="  Custom copy  ").name == "Custom copy"
    assert duplicate_profile(original, name=" ").name == "Existing copy"
    explicit = "y" * 120
    assert _parse_profile(_profile_json(duplicate_profile(original, name=explicit))).name == explicit


def test_overlong_explicit_name_is_not_silently_truncated():
    original = _profile("Existing")
    supplied = "x" * 121
    duplicate = duplicate_profile(original, name=supplied)
    assert duplicate.name == supplied
    with pytest.raises(ProfileStoreError, match="Profile name must be"):
        _parse_profile(_profile_json(duplicate))
