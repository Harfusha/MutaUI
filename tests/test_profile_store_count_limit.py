"""The profile writer cannot produce a store larger than its own loader allows."""
import pytest

from mutaui.services.connection_profiles import (
    ConnectionProfile, ConnectionProfileStore, ProfileStoreError, load_profile_store,
)


def _profiles(count):
    return [
        ConnectionProfile(
            f"synthetic-{index}", "Synthetic", "sync", "host:/source", "host:/destination",
            created_at="2026-01-01", updated_at="2026-01-01",
        )
        for index in range(count)
    ]


def test_over_limit_generation_is_refused_before_replacing_existing_store(tmp_path):
    path = tmp_path / "profiles.json"
    store = ConnectionProfileStore(path)
    store._save_locked(_profiles(1))
    original = path.read_bytes()
    with pytest.raises(ProfileStoreError, match="at most 10000"):
        store._save_locked(_profiles(10001))
    assert path.read_bytes() == original
    assert len(store.profiles) == 1
    loaded = load_profile_store(path)
    assert loaded.valid and len(loaded.profiles) == 1


def test_exact_existing_maximum_generation_still_roundtrips(tmp_path):
    path = tmp_path / "profiles.json"
    store = ConnectionProfileStore(path)
    store._save_locked(_profiles(10000))
    loaded = load_profile_store(path)
    assert loaded.valid and len(loaded.profiles) == 10000
    assert loaded.profiles[-1].id == "synthetic-9999"
