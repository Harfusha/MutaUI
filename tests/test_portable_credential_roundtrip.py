"""Portable export must never generate an unimportable or credential-bearing endpoint."""
import hashlib
import json

import pytest

from mutaui.services.connection_profiles import ConnectionProfile
from mutaui.services.portable_bundle import _canonical, build_bundle, load_bundle


def _profile(first, second="deploy@example.test:/dest"):
    return ConnectionProfile("synthetic-profile", "Synthetic", "sync", first, second)


@pytest.mark.parametrize("include_local_paths", [False, True])
def test_export_removes_endpoint_password_and_roundtrips(include_local_paths):
    profile = _profile("https://synthetic-user:synthetic-secret@example.test/repo", "/synthetic/local")
    built = build_bundle([profile], {}, app_version="10.2.6",
                         include_local_paths=include_local_paths)
    assert built.valid and "synthetic-secret" not in built.text
    assert any("Embedded endpoint credentials" in warning for warning in built.warnings)
    loaded = load_bundle(built.text)
    assert loaded.valid
    item = loaded.data["items"]["connection_profiles"][0]
    assert item["endpoint_a"] == "https://synthetic-user@example.test/repo"
    assert item["endpoint_b"] == ("/synthetic/local" if include_local_paths else "[redacted-local-path]")


@pytest.mark.parametrize(("endpoint", "expected"), [
    ("https://:synthetic-secret@example.test/repo", "https://example.test/repo"),
    ("https://synthetic-user:synthetic-secret@part@example.test/repo",
     "https://synthetic-user@example.test/repo"),
    ("ssh://synthetic-user:@example.test:2222/path", "ssh://synthetic-user@example.test:2222/path"),
])
def test_export_normalizes_other_credential_authorities(endpoint, expected):
    built = build_bundle([_profile("host:/src", endpoint)], {}, app_version="10.2.6")
    assert built.valid and "synthetic-secret" not in built.text
    loaded = load_bundle(built.text)
    assert loaded.valid
    assert loaded.data["items"]["connection_profiles"][0]["endpoint_b"] == expected


@pytest.mark.parametrize("credential", [
    "https://synthetic-user:synthetic-secret@example.test/repo",
    "https://:synthetic-secret@example.test/repo",
    "https://synthetic-user:synthetic-secret@part@example.test/repo",
])
def test_rechecksummed_import_still_refuses_actual_credentials(credential):
    payload = json.loads(build_bundle([_profile("host:/src")], {},
                                      app_version="10.2.6").text)
    payload["items"]["connection_profiles"][0]["endpoint_a"] = credential
    unsigned = {key: value for key, value in payload.items() if key != "checksum"}
    payload["checksum"] = hashlib.sha256(_canonical(unsigned)).hexdigest()
    assert not load_bundle(json.dumps(payload)).valid


def test_username_only_endpoint_and_optional_redaction_remain_supported():
    built = build_bundle(
        [_profile("ssh://synthetic-user@example.test:2222/path")], {},
        app_version="10.2.6",
        project_references=[{"id": "p1", "name": "https://alice:private-fixture@example.test/repo",
                             "path": "/synthetic/local/project.yml", "created_at": "2026-01-01"}],
    )
    assert built.valid and "private-fixture" not in built.text and "[redacted]" in built.text
    loaded = load_bundle(built.text)
    assert loaded.valid
    assert loaded.data["items"]["connection_profiles"][0]["endpoint_a"] == "ssh://synthetic-user@example.test:2222/path"
    assert loaded.data["items"]["project_references"][0]["name"] == "https://alice:[redacted]@example.test/repo"


def test_optional_metadata_also_redacts_empty_username_and_unescaped_at():
    built = build_bundle([], {}, app_version="10.2.6", project_references=[
        {"id":"p1","name":"https://:private-fixture@example.test/repo",
         "path":"/synthetic/project.yml","created_at":"2026-01-01"},
        {"id":"p2","name":"https://alice:private-fixture@part@example.test/repo",
         "path":"/synthetic/other.yml","created_at":"2026-01-01"},
    ])
    assert built.valid and "private-fixture" not in built.text and "@part@" not in built.text
    assert load_bundle(built.text).valid
