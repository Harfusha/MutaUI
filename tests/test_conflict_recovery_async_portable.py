"""Execute exact dialog worker/receipt methods with inert Qt-shaped boundaries."""

import ast
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from threading import Thread, get_ident
from types import SimpleNamespace

import pytest

from mutaui.services.conflict_recovery_journal import RecoveryJournalInspection
from mutaui.services.conflict_resolver import PendingManualRecovery, PendingManualRecoveryScan


DIALOG = Path(__file__).resolve().parents[1] / "src/mutaui/ui/conflict_inspector_dialog.py"


class _Signal:
    def __init__(self):
        self.items = []

    def emit(self, *args):
        self.items.append(args)


class _Signals:
    def __init__(self):
        self.completed = _Signal()
        self.deleted = False

    def deleteLater(self):
        self.deleted = True


class _Widget:
    def __init__(self):
        self.text = ""
        self.visible = False
        self.enabled = False
        self.tooltip = ""

    def setText(self, text):
        self.text = text

    def setVisible(self, visible):
        self.visible = visible

    def setEnabled(self, enabled):
        self.enabled = enabled

    def setToolTip(self, tooltip):
        self.tooltip = tooltip


def _exact_module():
    tree = ast.parse(DIALOG.read_text(encoding="utf-8"))
    owner = next(node for node in tree.body if isinstance(node, ast.ClassDef)
                 and node.name == "ConflictInspectorDialog")
    names = {
        "_recovery_completed", "_supports_manual_resolution", "_resolve_selected",
        "_update_manual_resolution_action",
    }
    methods = [node for node in owner.body if isinstance(node, ast.FunctionDef) and node.name in names]
    assert {node.name for node in methods} == names
    worker = [node for node in tree.body if isinstance(node, ast.ClassDef)
              and node.name in {"_RecoveryScanResult", "_RecoveryTask"}]
    assert len(worker) == 2
    namespace = {
        "__name__": __name__, "dataclass": dataclass, "Path": Path, "QRunnable": object,
        "_InspectionSignals": _Signals, "RecoveryJournalInspection": RecoveryJournalInspection,
        "PendingManualRecoveryScan": PendingManualRecoveryScan, "PendingManualRecovery": PendingManualRecovery,
        "suppress": suppress, "_text": lambda value: value, "MANUAL_RESOLUTION_ENABLED": True,
        "MANUAL_RESOLUTION_DISABLED_REASON": "disabled", "manual_resolution_winners": lambda config: ("alpha", "beta"),
        "QObject": SimpleNamespace(disconnect=lambda connection: connection.append("disconnected")),
    }
    module = ast.Module(body=[
        ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0),
        *worker, *methods,
    ], type_ignores=[])
    exec(compile(ast.fix_missing_locations(module), str(DIALOG), "exec"), namespace)
    return namespace, owner


def _dialog(namespace, task, *, close_pending=False):
    selected = SimpleNamespace(session_identifier="sync-id", relative_path="synthetic.txt")
    endpoint = SimpleNamespace(kind="local", path="/synthetic")
    snapshot = SimpleNamespace(identity=SimpleNamespace(kind="sync"), stale_reason=None,
                               alpha_or_source=endpoint, beta_or_destination=endpoint,
                               native_config={"configuration": {"synchronizationMode": "two-way-safe"}})
    calls, disconnected = [], []
    dialog = SimpleNamespace(
        _recovery_task=task, _recovery_pending=True, _recovery_connection=disconnected,
        _close_pending=close_pending, _recovery_path=Path("/synthetic/journal"),
        _recovery_inspection=RecoveryJournalInspection({}, (), ()), _recovery_records={},
        _manual_recovery_directories=(), recovery_status=_Widget(), recovery_button=_Widget(),
        resolve_selected=_Widget(), _selected=lambda: selected, _snapshots={"sync-id": snapshot},
        _on_manual_resolution=lambda record: calls.append(record) or False,
        close=lambda: calls.append("close"), accept=lambda: calls.append("accept"),
    )
    for name in ("_recovery_completed", "_supports_manual_resolution", "_resolve_selected", "_update_manual_resolution_action"):
        setattr(dialog, name, namespace[name].__get__(dialog))
    return dialog, selected, calls, disconnected


@pytest.mark.parametrize("failed_source", ["none", "journal", "manual", "partial", "both"])
def test_worker_observations_are_independent_and_pending_gate_released_only_on_delivery(
    tmp_path, failed_source,
):
    ns, _ = _exact_module()
    journal = tmp_path / "synthetic-journal"
    journal.mkdir()
    observations = []
    manual = PendingManualRecovery(tmp_path / "synthetic", "sync-id")
    row = {"session": "synthetic"}

    def journal_read(path):
        assert path == journal
        observations.append(("journal", get_ident()))
        if failed_source in {"journal", "both"}:
            raise OSError("synthetic journal failure")
        return RecoveryJournalInspection({"entry": row}, (), ())

    def manual_read():
        observations.append(("manual", get_ident()))
        if failed_source in {"manual", "both"}:
            raise OSError("synthetic manual failure")
        return PendingManualRecoveryScan((manual,), failed_source == "partial")

    ns.update(inspect_recovery_journal=journal_read, scan_pending_manual_recovery=manual_read)
    task = ns["_RecoveryTask"](journal, scan_manual=True)
    dialog, record, calls, disconnected = _dialog(ns, task)
    dialog._update_manual_resolution_action(record)
    assert not dialog.resolve_selected.enabled
    assert "Checking interrupted" in dialog.resolve_selected.tooltip
    dialog._resolve_selected()
    assert calls == []
    worker = Thread(target=task.run)
    worker.start()
    worker.join(2)
    assert not worker.is_alive()
    assert len(task.signals.completed.items) == 1
    assert [name for name, _ in observations] == ["journal", "manual"]
    assert all(ident != get_ident() for _, ident in observations)
    assert not dialog._supports_manual_resolution(record)
    dialog._recovery_completed(*task.signals.completed.items[0])
    assert dialog._recovery_task is None and not dialog._recovery_pending
    assert dialog._recovery_connection is None and disconnected == ["disconnected"]
    assert task.signals.deleted
    assert dialog.resolve_selected.enabled
    dialog._resolve_selected()
    assert calls == [record]
    assert ("Recovery records could not be read" in dialog.recovery_status.text) == (failed_source in {"journal", "both"})
    assert ("Temporary recovery folders could not all be checked" in dialog.recovery_status.text) == (failed_source in {"manual", "partial", "both"})
    assert dialog.recovery_button.visible == (failed_source != "both")
    assert dialog._recovery_records == ({} if failed_source in {"journal", "both"} else {"entry": row})
    assert dialog._manual_recovery_directories == (() if failed_source in {"manual", "both"} else (manual,))
    # A duplicate late delivery cannot repaint the retired task or dispatch anything.
    before = dialog.recovery_status.text
    dialog._recovery_completed(None, RuntimeError("foreign"))
    assert dialog.recovery_status.text == before and calls == [record]


@pytest.mark.parametrize("scan_manual", [False, True])
def test_optional_missing_journal_and_disabled_manual_do_not_invent_error(tmp_path, scan_manual):
    ns, _ = _exact_module()
    calls = []

    def unexpected(_path):
        raise AssertionError("missing journal must not be read")

    def read_manual():
        calls.append("manual")
        return PendingManualRecoveryScan(())

    ns.update(inspect_recovery_journal=unexpected, scan_pending_manual_recovery=read_manual)
    task = ns["_RecoveryTask"](tmp_path / "missing", scan_manual=scan_manual)
    dialog, _, _, _ = _dialog(ns, task)
    task.run()
    dialog._recovery_completed(*task.signals.completed.items[0])
    assert calls == (["manual"] if scan_manual else [])
    assert not dialog.recovery_status.visible and not dialog.recovery_button.visible


def test_close_pending_drains_exact_worker_without_painting_or_mutation(tmp_path):
    ns, _ = _exact_module()
    ns.update(inspect_recovery_journal=lambda _path: RecoveryJournalInspection({}, (), ()),
              scan_pending_manual_recovery=lambda: PendingManualRecoveryScan((
                  PendingManualRecovery(tmp_path / "manual", "sync-id"),
              )))
    task = ns["_RecoveryTask"](tmp_path, scan_manual=True)
    dialog, record, calls, disconnected = _dialog(ns, task, close_pending=True)
    task.run()
    dialog._recovery_completed(*task.signals.completed.items[0])
    assert dialog._recovery_task is None and disconnected == ["disconnected"] and task.signals.deleted
    assert dialog._manual_recovery_directories == ()
    assert not dialog.recovery_status.visible and not dialog.recovery_button.visible
    assert calls == ["close"]


def test_constructor_only_starts_owned_background_read_when_configured():
    _, owner = _exact_module()
    method = next(node for node in owner.body if isinstance(node, ast.FunctionDef) and node.name == "__init__")
    calls = [node for node in ast.walk(method) if isinstance(node, ast.Call)]
    assert not any(isinstance(node.func, ast.Name) and node.func.id == "scan_pending_manual_recovery" for node in calls)
    task_start = next(node for node in calls if isinstance(node.func, ast.Name) and node.func.id == "_RecoveryTask")
    configured = [
        node for node in ast.walk(method) if isinstance(node, ast.If)
        and ast.unparse(node.test) == "self._recovery_path is not None"
    ]
    assert len(configured) == 1 and task_start in list(ast.walk(configured[0]))
    pending = next(node for node in method.body if isinstance(node, ast.Assign)
                   and any(ast.unparse(target) == "self._recovery_pending" for target in node.targets))
    assert ast.unparse(pending.value) == "self._recovery_path is not None"
    assert pending.lineno < task_start.lineno
