"""Synthetic per-call path lookup memo; no actual local or mounted files."""

from __future__ import annotations

from collections import Counter
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from mutaui.services import path_lookup


BASE = r"C:\synthetic" if os.name == "nt" else "/synthetic"
ROOT = os.path.join(BASE, "root")
QUERY = os.path.join(ROOT, "nested", "file.txt")
OTHER = os.path.join(BASE, "root-other")
ALIAS = os.path.join(BASE, "alias")
MISSING = os.path.join(BASE, "missing")
NOT_DIR = os.path.join(BASE, "not-directory")


class SyntheticPath:
    def __init__(self, value, fixture, *, resolved=False):
        self.value = str(value)
        self.fixture = fixture
        self.resolved = resolved

    def __str__(self):
        return self.value

    def expanduser(self):
        return self

    def resolve(self, *, strict):
        assert strict
        self.fixture.resolutions[self.value] += 1
        resolved = self.fixture.targets.get(self.value, self.value)
        if isinstance(resolved, Exception):
            raise resolved
        return SyntheticPath(resolved, self.fixture, resolved=True)

    def is_dir(self):
        assert self.resolved
        self.fixture.dir_checks[self.value] += 1
        return self.value not in self.fixture.nondirectories


def endpoint(path, kind="local"):
    return SimpleNamespace(path=path, kind=kind)


def snapshot(identifier, alpha, beta=None, *, kind="sync", stale=None):
    return SimpleNamespace(
        identity=SimpleNamespace(kind=kind, identifier=identifier),
        stale_reason=stale, alpha_or_source=alpha, beta_or_destination=beta,
    )


class PathLookupRootMemoTest(unittest.TestCase):
    def setUp(self):
        self.resolutions = Counter()
        self.dir_checks = Counter()
        self.targets = {ALIAS: ROOT, MISSING: FileNotFoundError("synthetic")}
        self.nondirectories = {NOT_DIR}
        patcher = patch.object(path_lookup, "Path", lambda value: SyntheticPath(value, self))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_many_sessions_same_root_resolve_once_and_keep_all_ambiguity(self):
        items = [snapshot(f"id-{i:04d}", endpoint(ROOT)) for i in range(1000)]
        result = path_lookup.find_local_sessions_for_path(items, QUERY)
        self.assertEqual(result, tuple(f"id-{i:04d}" for i in range(1000)))
        self.assertEqual(self.resolutions, {QUERY: 1, ROOT: 1})
        self.assertEqual(self.dir_checks, {ROOT: 1})

    def test_failing_and_non_directory_roots_are_memoized_without_losing_other_endpoint(self):
        items = [
            snapshot("one", endpoint(MISSING), endpoint(ROOT)),
            snapshot("two", endpoint(MISSING), endpoint(ROOT)),
            snapshot("skip", endpoint(NOT_DIR)),
            snapshot("skip2", endpoint(NOT_DIR)),
        ]
        self.assertEqual(path_lookup.find_local_sessions_for_path(items, QUERY), ("one", "two"))
        self.assertEqual(self.resolutions, {QUERY: 1, MISSING: 1, ROOT: 1, NOT_DIR: 1})
        self.assertEqual(self.dir_checks, {ROOT: 1, NOT_DIR: 1})

    def test_distinct_lexical_aliases_retain_resolved_containment_and_exact_ids(self):
        items = [
            snapshot("one", endpoint(ROOT)),
            snapshot("two", endpoint(ALIAS)),
            snapshot("two", endpoint(ROOT), endpoint(ALIAS)),
            snapshot("outside", endpoint(OTHER)),
        ]
        self.assertEqual(path_lookup.find_local_sessions_for_path(items, QUERY), ("one", "two"))
        self.assertEqual(self.resolutions, {QUERY: 1, ROOT: 1, ALIAS: 1, OTHER: 1})
        self.assertEqual(self.dir_checks, {ROOT: 2, OTHER: 1})

    def test_memo_never_survives_separate_requests_or_symlink_change(self):
        items = [snapshot("one", endpoint(ALIAS)), snapshot("two", endpoint(ALIAS))]
        self.assertEqual(path_lookup.find_local_sessions_for_path(items, QUERY), ("one", "two"))
        self.targets[ALIAS] = OTHER
        self.assertEqual(path_lookup.find_local_sessions_for_path(items, QUERY), ())
        self.assertEqual(self.resolutions[ALIAS], 2)
        self.assertEqual(self.resolutions[QUERY], 2)

    def test_stale_forward_remote_and_invalid_query_keep_current_skip_rules(self):
        items = [
            snapshot("stale", endpoint(ROOT), stale="unknown"),
            snapshot("forward", endpoint(ROOT), kind="forward"),
            snapshot("remote", endpoint(ROOT, kind="ssh")),
            snapshot("valid", endpoint(ROOT)),
        ]
        self.assertEqual(path_lookup.find_local_sessions_for_path(items, QUERY), ("valid",))
        self.assertEqual(self.resolutions, {QUERY: 1, ROOT: 1})
        self.resolutions.clear()
        self.targets[QUERY] = RuntimeError("synthetic symlink cycle")
        self.assertEqual(path_lookup.find_local_sessions_for_path(items, QUERY), ())
        self.assertEqual(self.resolutions, {QUERY: 1})

    def test_same_root_prefix_is_not_containment(self):
        outside_query = os.path.join(OTHER, "file.txt")
        self.assertEqual(path_lookup.find_local_sessions_for_path(
            [snapshot("root", endpoint(ROOT)), snapshot("other", endpoint(OTHER))],
            outside_query,
        ), ("other",))


if __name__ == "__main__":
    unittest.main()
