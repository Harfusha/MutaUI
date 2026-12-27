"""Verify native Mutagen v0.18.1 launchd registration observation without macOS."""

from __future__ import annotations

import plistlib
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from mutaui.adapters import mutagen_client


def native_plist(executable: str) -> dict:
    # Matches mutagen-io/mutagen v0.18.1 pkg/daemon/register_darwin.go.
    return {
        "Label": "io.mutagen.mutagen",
        "ProgramArguments": [executable, "daemon", "run"],
        "LimitLoadToSessionType": "Aqua",
        "KeepAlive": True,
    }


class MacRegistrationObservationTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        home = Path(self.home.name)
        self.plist = home / "Library" / "LaunchAgents" / "io.mutagen.mutagen.plist"
        self.plist.parent.mkdir(parents=True)
        self.binary = str(home / "Czech žluťoučký folder" / "mutagen")
        self.platform = patch.object(mutagen_client.sys, "platform", "darwin")
        self.platform.start()
        self.addCleanup(self.platform.stop)
        self.home_patch = patch.object(mutagen_client.Path, "home", return_value=home)
        self.home_patch.start()
        self.addCleanup(self.home_patch.stop)

    def state(self):
        return mutagen_client.read_registration(self.binary)

    def write(self, obj, *, fmt=plistlib.FMT_XML):
        self.plist.write_bytes(plistlib.dumps(obj, fmt=fmt))

    def test_absence_exact_xml_and_binary(self):
        self.assertEqual(self.state(), ("unregistered", str(self.plist)))
        for fmt in (plistlib.FMT_XML, plistlib.FMT_BINARY):
            with self.subTest(fmt=fmt):
                self.write(native_plist(self.binary), fmt=fmt)
                self.assertEqual(self.state(), ("registered", str(self.plist)))

    def test_other_executable_not_a_substring_match(self):
        for other in (self.binary + "-old", self.binary + "/other", str(self.plist.parent / "other")):
            with self.subTest(other=other):
                self.write(native_plist(other))
                self.assertEqual(self.state(), ("other", str(self.plist)))

    def test_valid_symlink_executable_alias_matches_resolved_target(self):
        binary = Path(self.binary)
        binary.parent.mkdir()
        target = binary.with_name("mutagen-real")
        target.write_bytes(b"synthetic executable identity, never executed")
        try:
            binary.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are unavailable")
        self.write(native_plist(str(target)))
        self.assertEqual(self.state(), ("registered", str(self.plist)))

    def test_unknown_non_native_or_ambiguous_shape(self):
        normal = native_plist(self.binary)
        cases = [
            {**normal, "Program": str(self.plist.parent / "other")},
            {**normal, "Disabled": True},
            {**normal, "Label": "some.other.job"},
            {**normal, "KeepAlive": False},
            {**normal, "KeepAlive": 1},
            {**normal, "LimitLoadToSessionType": "Background"},
            {**normal, "ProgramArguments": [self.binary, "daemon", "start"]},
            {**normal, "ProgramArguments": [self.binary, "daemon", "run", "extra"]},
            {**normal, "ProgramArguments": ["relative-mutagen", "daemon", "run"]},
            {**normal, "ProgramArguments": self.binary},
            {**normal, "ProgramArguments": [self.binary+"\x00", "daemon", "run"]},
            {key: val for key, val in normal.items() if key != "Label"},
            [self.binary],
        ]
        for index, obj in enumerate(cases):
            with self.subTest(case=index):
                self.write(obj, fmt=plistlib.FMT_BINARY)
                self.assertEqual(self.state(), ("unknown", ""))
        self.write(normal)
        self.assertEqual(mutagen_client.read_registration(""), ("unknown", ""))

    def test_invalid_duplicate_and_oversize_are_not_registered(self):
        xml = plistlib.dumps(native_plist(self.binary))
        duplicate = xml.replace(b"</dict>", b"<key>Label</key><string>io.mutagen.mutagen</string></dict>", 1)
        for payload in (
            self.binary.encode(),
            xml[:-12],
            duplicate,
            b"bplist00not-a-plist",
            xml + b" " * (64 * 1024),
        ):
            with self.subTest(payload_size=len(payload)):
                self.plist.write_bytes(payload)
                self.assertEqual(self.state(), ("unknown", ""))

    def test_nonregular_and_symlink_are_unknown(self):
        self.plist.mkdir()
        self.assertEqual(self.state(), ("unknown", ""))
        self.plist.rmdir()
        target = self.plist.with_name("fake-other.plist")
        target.write_bytes(plistlib.dumps(native_plist(self.binary)))
        try:
            self.plist.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are unavailable")
        self.assertEqual(self.state(), ("unknown", ""))
        target.unlink()
        self.assertEqual(self.state(), ("unknown", ""))

    def test_linux_and_windows_existing_rules_are_unchanged(self):
        with patch.object(mutagen_client.sys, "platform", "linux"):
            self.assertEqual(mutagen_client.read_registration(self.binary), ("unsupported", ""))
        windows = r"C:\Example\mutagen.exe"
        raw = f'"{windows}" daemon start'
        class Key:
            def __enter__(self): return self
            def __exit__(self, *_args): return False
        registry = SimpleNamespace(
            HKEY_CURRENT_USER=object(), KEY_READ=1,
            OpenKey=lambda *_args: Key(),
            QueryValueEx=lambda *_args: (raw, 1),
        )
        with patch.object(mutagen_client.sys, "platform", "win32"), patch.dict(sys.modules, {"winreg": registry}):
            self.assertEqual(mutagen_client.read_registration(windows), ("registered", raw))
            self.assertEqual(mutagen_client.read_registration(windows+"-old"), ("other", raw))


if __name__ == "__main__":
    unittest.main()
