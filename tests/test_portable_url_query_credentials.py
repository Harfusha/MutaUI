"""Portable bundles remove credential-bearing named query values in complete URLs."""

from __future__ import annotations

import hashlib
import json
import unittest

from mutaui.services.connection_profiles import ConnectionProfile
from mutaui.services.portable_bundle import _redact_endpoint, build_bundle, load_bundle


SYNTHETIC = "SYNTHETIC-NOT-A-SECRET"


def profile(endpoint: str) -> ConnectionProfile:
    return ConnectionProfile("fixture-profile", "Synthetic", "sync", endpoint, "host:/dest")


def project(name: str) -> dict[str, str]:
    return dict(id="fixture-project", name=name, path="/synthetic/project.yml", created_at="2026-01-01")


def checksummed(payload):
    unsigned = {k: v for k, v in payload.items() if k != "checksum"}
    payload["checksum"] = hashlib.sha256(
        json.dumps(unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return json.dumps(payload, ensure_ascii=False)


class PortableUrlQueryCredentialTests(unittest.TestCase):
    def test_export_known_query_values_without_reencoding_unrelated_segments(self):
        raw = (
            "https://example.test/repo?mode=read%2Fwrite&access%5Ftoken="+SYNTHETIC
            +"&Access-Token=second&apiKey=third&X-Amz-Signature=fourth"
            +"&token=fifth&token=&key=ordinary&view=a+b#anchor"
        )
        expected = "https://example.test/repo?mode=read%2Fwrite&token=&key=ordinary&view=a+b#anchor"
        for include in (False, True):
            with self.subTest(include=include):
                built = build_bundle([profile(raw)], {}, app_version="fixture", include_local_paths=include)
                self.assertTrue(built.valid)
                self.assertNotIn(SYNTHETIC, built.text)
                self.assertNotIn("fifth", built.text)
                self.assertTrue(any("Embedded endpoint credentials" in w for w in built.warnings))
                self.assertTrue(all(SYNTHETIC not in w for w in built.warnings))
                loaded = load_bundle(built.text)
                self.assertTrue(loaded.valid, loaded.warnings)
                self.assertEqual(loaded.data["items"]["connection_profiles"][0]["endpoint_a"], expected)

    def test_authority_and_query_both_removed(self):
        raw = "https://alice:"+SYNTHETIC+"@example.test/repo?password="+SYNTHETIC
        built = build_bundle([profile(raw)], {}, app_version="fixture")
        self.assertTrue(built.valid)
        self.assertNotIn(SYNTHETIC, built.text)
        loaded = load_bundle(built.text)
        self.assertTrue(loaded.valid, loaded.warnings)
        self.assertEqual(loaded.data["items"]["connection_profiles"][0]["endpoint_a"], "https://alice@example.test/repo")

    def test_only_complete_url_queries_and_nonempty_known_named_values_change(self):
        for value in (
            "C://folder/file?token=literal",
            "/synthetic/file?token=literal",
            "host:/folder/file?access_token=literal",
            "//server/share?token=literal",
            "note https://example.test/repo?token=literal",
            "https://example.test/repo?mode=read&key=ordinary&token=&token#anchor",
            "https://example.test/repo#section?token=fragment",
        ):
            with self.subTest(value=value):
                warnings = []
                self.assertEqual(_redact_endpoint(value, include_local_paths=True, warnings=warnings), value)
                self.assertEqual(warnings, [])

    def test_rechecksummed_profile_query_credential_import_rejected(self):
        built = build_bundle([profile("https://example.test/repo?mode=read")], {}, app_version="fixture")
        self.assertTrue(built.valid)
        for endpoint in ("endpoint_a", "endpoint_b"):
            with self.subTest(endpoint=endpoint):
                payload = json.loads(built.text)
                payload["items"]["connection_profiles"][0][endpoint] = (
                    "https://example.test/repo?mode=read&refreshToken="+SYNTHETIC
                )
                loaded = load_bundle(checksummed(payload))
                self.assertFalse(loaded.valid)
                self.assertTrue(all(SYNTHETIC not in w for w in loaded.warnings))

    def test_project_display_url_export_redacted_and_rechecksummed_import_rejected(self):
        raw = "https://example.test/repo?mode=read&access_token="+SYNTHETIC
        built = build_bundle([], {}, app_version="fixture", project_references=[project(raw)])
        self.assertTrue(built.valid, built.warnings)
        self.assertNotIn(SYNTHETIC, built.text)
        self.assertTrue(any("URL query" in warning for warning in built.warnings))
        loaded = load_bundle(built.text)
        self.assertTrue(loaded.valid, loaded.warnings)
        self.assertEqual(loaded.data["items"]["project_references"][0]["name"], "https://example.test/repo?mode=read")
        payload = json.loads(built.text)
        payload["items"]["project_references"][0]["name"] = raw
        refused = load_bundle(checksummed(payload))
        self.assertFalse(refused.valid)
        self.assertTrue(all(SYNTHETIC not in w for w in refused.warnings))

    def test_sensitive_query_in_stable_project_identity_refuses_export_not_rewrite(self):
        for key in ("id", "created_at"):
            with self.subTest(key=key):
                record = project("normal")
                record[key] = "https://example.test/?token="+SYNTHETIC
                built = build_bundle([], {}, app_version="fixture", project_references=[record])
                self.assertFalse(built.valid)
                self.assertEqual(built.text, "")
                self.assertTrue(all(SYNTHETIC not in w for w in built.warnings))


if __name__ == "__main__":
    unittest.main()
