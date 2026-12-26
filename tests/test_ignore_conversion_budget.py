"""Portable ignore-import bounds; the UI path uses a fake picker/preview/descriptor."""
from __future__ import annotations

import stat
import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import patch

from mutaui.services import ignore_presets as service
from mutaui.ui import session_dialog as ui

LIMIT = 1024 * 1024


class Observation:
    def __init__(self, data, *, before=1, size=None, mode=stat.S_IFREG, fail_fdopen=False):
        self.data = data
        self.before = before
        self.size = len(data) if size is None else size
        self.mode = mode
        self.fail_fdopen = fail_fdopen
        self.reads = []
        self.opens = []
        self.closed = []
        self.preview = []
        self.warnings = []
        self.writes = []
        self.value = "original/\n!original/keep"
        self.path = self.path_type()
        self.os = SimpleNamespace(
            O_RDONLY=0, O_BINARY=0, O_NONBLOCK=2048,
            open=self.open, fdopen=self.fdopen, fstat=self.fstat, close=self.close,
        )

    def path_type(self):
        owner = self

        class FakePath:
            def __init__(self, value):
                self.name = ".dockerignore" if str(value).endswith(".dockerignore") else ".gitignore"

            @staticmethod
            def cwd():
                return "/synthetic"

            def stat(self):
                return SimpleNamespace(st_size=owner.before, st_mode=stat.S_IFREG)

            def read_bytes(self):
                owner.reads.append(None)
                return owner.data

        return FakePath

    def open(self, path, flags):
        self.opens.append((path.name, flags))
        return 42

    def fdopen(self, fd, mode):
        if self.fail_fdopen:
            raise OSError("synthetic fdopen refusal")
        owner = self

        class Stream:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                owner.close(fd)

            def fileno(self):
                return fd

            def read(self, length):
                owner.reads.append(length)
                return owner.data[:length]

        if mode != "rb":
            raise AssertionError("not a binary read")
        return Stream()

    def fstat(self, fd):
        if fd != 42:
            raise AssertionError("wrong descriptor")
        return SimpleNamespace(st_size=self.size, st_mode=self.mode)

    def close(self, fd):
        self.closed.append(fd)

    def run(self, *, language="en", filename=".gitignore", accepted=True):
        owner = self

        class Preview:
            def __init__(self, preview, _parent):
                owner.preview.append(preview)
                self.preview = preview

            def exec(self):
                return 1 if accepted else 0

            def selected_patterns(self):
                return service.apply_converted_rules(
                    self.preview, {row.line for row in self.preview.rules if row.supported}
                )

        def set_text(text):
            self.writes.append(text)
            self.value = text

        draft = SimpleNamespace(
            ignore=SimpleNamespace(toPlainText=lambda: self.value, setPlainText=set_text)
        )
        with ExitStack() as stack:
            for key, value in {
                "Path": self.path,
                "QFileDialog": SimpleNamespace(getOpenFileName=lambda *_: (filename, "")),
                "QMessageBox": SimpleNamespace(warning=lambda *_: self.warnings.append(_[-1])),
                "QDialog": SimpleNamespace(DialogCode=SimpleNamespace(Accepted=1)),
                "IgnoreConversionDialog": Preview,
                "active_language": lambda: language,
            }.items():
                stack.enter_context(patch.object(ui, key, value))
            stack.enter_context(patch.object(service, "os", self.os))
            ui.SessionDialog.import_ignore_file(draft)
        return self


class IgnoreConversionBudgetTests(unittest.TestCase):
    def assert_refused(self, result, word):
        self.assertEqual(result.writes, [])
        self.assertEqual(result.value, "original/\n!original/keep")
        self.assertEqual(result.preview, [])
        self.assertEqual(len(result.warnings), 1)
        self.assertIn(word, result.warnings[0])

    def test_exact_byte_limit_and_growth(self):
        exact = b"#" + b"x" * (LIMIT - 1)
        preview = service.parse_ignore_file(exact, source_format="gitignore")
        self.assertEqual(len(preview.rules), 1)
        self.assertFalse(preview.rules[0].supported)
        with self.assertRaises(service.IgnorePresetError):
            service.parse_ignore_file(exact + b"x", source_format="gitignore")
        observed = Observation(exact, size=LIMIT).run()
        self.assertEqual(len(observed.preview), 1)
        self.assertEqual(observed.reads, [LIMIT + 1])
        self.assertEqual(observed.closed, [42])

    def test_file_already_oversized_refused_before_read(self):
        result = Observation(b"cache/\n", size=LIMIT + 1).run()
        self.assert_refused(result, "1 MiB")
        self.assertEqual(result.reads, [])
        self.assertEqual(result.closed, [42])

    def test_growing_file_read_is_bounded_and_no_partial_draft(self):
        result = Observation(b"x" * (LIMIT + 4), size=1).run(language="cs")
        self.assert_refused(result, "Rozdělte")
        self.assertEqual(result.reads, [LIMIT + 1])
        self.assertEqual(result.closed, [42])

    def test_nonregular_descriptor_and_fdopen_failure(self):
        result = Observation(b"cache/\n", mode=stat.S_IFIFO).run()
        self.assert_refused(result, "regular")
        self.assertEqual(result.reads, [])
        self.assertEqual(result.closed, [42])
        result = Observation(b"cache/\n", fail_fdopen=True).run()
        self.assert_refused(result, "fdopen refusal")
        self.assertEqual(result.closed, [42])

    def test_line_budget_includes_blank_and_comment_rows(self):
        preview = service.parse_ignore_file("\n" * 2048, source_format="gitignore")
        self.assertEqual(len(preview.rules), 2048)
        with patch.object(service, "_possible_overrides", wraps=service._possible_overrides) as match:
            with self.assertRaisesRegex(service.IgnorePresetError, "too many lines"):
                service.parse_ignore_file("build/\n" + "\n" * 2048, source_format="gitignore")
            self.assertEqual(match.call_count, 0)
        result = Observation(b"build/\n" + b"#\n" * 2048).run(language="cs")
        self.assert_refused(result, "2048")

    def test_exact_negation_budget_keeps_all_reviewed_order_and_repetition(self):
        source = "*\n" * 256 + "!keep\n" * 256
        preview = service.parse_ignore_file(source, source_format="gitignore")
        self.assertEqual(len(preview.rules), 512)
        self.assertEqual(preview.rules[-1].overrides, tuple(range(1, 257)))
        self.assertEqual(service.apply_converted_rules(preview, set(range(1, 513))),
                         ("*",) * 256 + ("!keep",) * 256)

    def test_negation_budget_rejects_before_excess_matching_and_ui(self):
        source = "*\n" * 256 + "!keep\n" * 257
        comparisons = []

        def observe(pattern, previous):
            if pattern.startswith("!"):
                comparisons.append(len(previous))
            return original(pattern, previous)

        original = service._possible_overrides
        with patch.object(service, "_possible_overrides", side_effect=observe):
            with self.assertRaisesRegex(service.IgnorePresetError, "negation comparisons"):
                service.parse_ignore_file(source, source_format="gitignore")
        self.assertEqual(sum(comparisons), 65_536)
        self.assertEqual(len(comparisons), 256)
        result = Observation(source.encode()).run(language="cs")
        self.assert_refused(result, "negací")

    def test_ordinary_selected_rules_remain_ordered_and_draft_appended_once(self):
        data = b"*.txt\n!keep.txt\n*.txt\n../outside\n# comment\n"
        result = Observation(data).run()
        self.assertEqual(result.warnings, [])
        self.assertEqual(len(result.preview), 1)
        self.assertEqual(result.writes, ["original/\n!original/keep\n*.txt\n!keep.txt\n*.txt"])
        self.assertEqual(result.preview[0].rules[1].overrides, (1,))
        cancelled = Observation(data).run(accepted=False)
        self.assertEqual(cancelled.writes, [])
        self.assertEqual(len(cancelled.preview), 1)

    def test_docker_format_and_invalid_encoding_unchanged(self):
        result = Observation(b"/build\ncache\n").run(filename=".dockerignore")
        self.assertEqual(result.preview[0].source_format, "dockerignore")
        self.assertEqual(result.writes, ["original/\n!original/keep\ncache"])
        result = Observation(b"\xff").run()
        self.assert_refused(result, "decode")


if __name__ == "__main__":
    unittest.main()
