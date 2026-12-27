"""Bind exact macOS registration bytes to daemon action consent, without a daemon."""

from __future__ import annotations

import hashlib
import json
import os
import plistlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mutaui.adapters import mutagen_client
from mutaui.adapters.mutagen_client import MutagenClient, MutagenError


def native_plist(executable: str) -> bytes:
    return plistlib.dumps({
        "Label": "io.mutagen.mutagen",
        "ProgramArguments": [executable, "daemon", "run"],
        "LimitLoadToSessionType": "Aqua",
        "KeepAlive": True,
    })


class FakeDaemonClient(MutagenClient):
    def __init__(self, binary, plist):
        super().__init__(binary)
        self.plist = plist
        self.running = False
        self.commands = []
        self.probes = 0

    def _daemon_state(self):
        self.probes += 1
        return self.running

    def command(self, arguments, *, timeout):
        self.commands.append(tuple(arguments))
        if arguments == ["daemon", "start"]:
            self.running = True
        elif arguments == ["daemon", "stop"]:
            self.running = False
        elif arguments == ["daemon", "register"]:
            self.plist.write_bytes(native_plist(self.binary))
        elif arguments == ["daemon", "unregister"]:
            self.plist.unlink(missing_ok=True)
        else:
            raise AssertionError(arguments)
        return "synthetic native receipt"


class MacRegistrationIdentityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name)
        self.plist = home / "Library" / "LaunchAgents" / "io.mutagen.mutagen.plist"
        self.plist.parent.mkdir(parents=True)
        binary = home / "mutagen"
        binary.write_bytes(b"synthetic identity, never executed")
        self.client = FakeDaemonClient(str(binary), self.plist)
        platform = patch.object(mutagen_client.sys, "platform", "darwin")
        platform.start()
        self.addCleanup(platform.stop)
        home_patch = patch.object(mutagen_client.Path, "home", return_value=home)
        home_patch.start()
        self.addCleanup(home_patch.stop)

    def plan(self, action):
        plan = self.client.prepare_daemon_plan(action)
        return self.client.consent_action_plan(
            plan, consent=True, typed_confirmation=plan.typed_confirmation
        )

    def execute(self, action, plan):
        return self.client.execute(
            "daemon", action, operator_consent=True, action_plan=plan
        )

    def test_same_other_status_changed_target_refuses_unregistration(self):
        first = native_plist(self.client.binary + "-old-a")
        second = native_plist(self.client.binary + "-old-b")
        self.plist.write_bytes(first)
        self.assertEqual(mutagen_client.read_registration(self.client.binary)[0], "other")
        plan = self.plan("unregister")
        self.plist.write_bytes(second)
        self.assertEqual(mutagen_client.read_registration(self.client.binary)[0], "other")
        with self.assertRaisesRegex(MutagenError, "changed after its action preview"):
            self.execute("unregister", plan)
        self.assertEqual(self.client.commands, [])
        self.assertEqual(self.plist.read_bytes(), second)

    def test_same_registered_status_changed_bytes_refuses_start(self):
        first = native_plist(self.client.binary)
        second = plistlib.dumps(plistlib.loads(first), fmt=plistlib.FMT_BINARY)
        self.plist.write_bytes(first)
        plan = self.plan("start")
        self.plist.write_bytes(second)
        self.assertEqual(mutagen_client.read_registration(self.client.binary)[0], "registered")
        with self.assertRaisesRegex(MutagenError, "changed after its action preview"):
            self.execute("start", plan)
        self.assertEqual(self.client.commands, [])
        self.assertFalse(self.client.running)

    def test_same_unknown_readable_bytes_still_bound_to_review(self):
        self.plist.write_bytes(b"malformed A")
        plan = self.plan("unregister")
        self.plist.write_bytes(b"malformed B")
        with self.assertRaisesRegex(MutagenError, "changed after its action preview"):
            self.execute("unregister", plan)
        self.assertEqual(self.client.commands, [])

    def test_unreadable_evidence_not_admitted(self):
        plan = self.plan("start")
        with patch.object(mutagen_client, "read_private_bytes", side_effect=OSError("unreadable")) as read:
            with self.assertRaisesRegex(MutagenError, "registration could not be verified"):
                self.execute("start", plan)
            self.assertEqual(read.call_count, 1)
        self.assertEqual(self.client.commands, [])
        with patch.object(mutagen_client, "read_private_bytes", side_effect=OSError("unreadable")) as read:
            with self.assertRaisesRegex(MutagenError, "registration could not be verified"):
                self.client.prepare_daemon_plan("register")
            self.assertEqual(read.call_count, 1)

    def test_known_registration_actions_keep_one_read_per_review(self):
        read_original = mutagen_client.read_private_bytes
        binary = self.client.binary
        cases = [
            ("register", False, False, 3, 2),
            ("unregister", True, False, 3, 2),
            ("start", True, False, 2, 3),
            ("stop", True, True, 2, 3),
        ]
        for action, present, running, read_count, probe_count in cases:
            with self.subTest(action=action):
                self.client = FakeDaemonClient(binary, self.plist)
                if present:
                    self.plist.write_bytes(native_plist(self.client.binary))
                else:
                    self.plist.unlink(missing_ok=True)
                self.client.commands.clear()
                self.client.running = running
                self.client.probes = 0
                with patch.object(mutagen_client, "read_private_bytes", wraps=read_original) as read:
                    plan = self.plan(action)
                    self.assertEqual(read.call_count, 1)
                    self.assertEqual(self.execute(action, plan), "synthetic native receipt")
                    self.assertEqual(read.call_count, read_count)
                self.assertEqual(self.client.probes, probe_count)
                self.assertEqual(self.client.commands, [("daemon", action)])

    def test_passive_poll_does_not_hash_and_other_platform_fingerprint_unchanged(self):
        self.plist.write_bytes(native_plist(self.client.binary))
        original_sha = hashlib.sha256
        with patch.object(mutagen_client.hashlib, "sha256", wraps=original_sha) as digest:
            self.assertEqual(mutagen_client.read_registration(self.client.binary)[0], "registered")
            self.assertEqual(digest.call_count, 0)
        for platform, receipt in (
            ("linux", ("unsupported", "")),
            ("win32", ("registered", "example")),
        ):
            with self.subTest(platform=platform):
                with patch.object(mutagen_client.sys, "platform", platform), patch.object(
                    mutagen_client, "read_registration", return_value=receipt
                ):
                    expected = original_sha(json.dumps({
                        "binary": os.path.normcase(os.path.realpath(self.client.binary)),
                        "action": "start",
                        "running": "not-checked",
                        "registration": receipt[0],
                        "registration_command": receipt[1],
                    }, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
                    self.assertEqual(self.client._daemon_fingerprint("start", probe=False), expected)


if __name__ == "__main__":
    unittest.main()
