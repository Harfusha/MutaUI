"""Double-click reviews are owned by the clicked model and exact current session."""

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QModelIndex
from PySide6.QtWidgets import QApplication, QMessageBox, QTableView

from mutaui.ui.controllers.session_table_controller import SessionTableMixin
from mutaui.ui.widgets.session_table import SessionTableModel


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def row(identifier, name):
    return {"identifier": identifier, "name": name, "status": 6}


def table(kind, rows):
    view = QTableView()
    model = SessionTableModel(["Name", "Status", "First", "Second", "Count"], kind, parent=view)
    model.set_sessions(rows)
    view.setModel(model)
    return view, model


def test_clicked_nonselection_row_owns_exact_current_snapshot_and_kind(qapp):
    prior_a, prior_b = row("a", "A old"), row("b", "B old")
    current_a, current_b = row("a", "A current"), row("b", "B current")
    forward_b = row("b", "Forward B")
    sync, sync_model = table("sync", [prior_a, prior_b])
    forward, forward_model = table("forward", [forward_b])
    sync.setCurrentIndex(sync_model.index(0, 0))
    opens = []
    owner = SimpleNamespace(
        sync_table=sync, forward_table=forward,
        snapshot=SimpleNamespace(sync=[current_a, current_b], forward=[forward_b]),
        open_session_preferences=lambda kind, session=None: opens.append((kind, session)),
    )
    SessionTableMixin.session_double_click(owner, "sync", sync_model.index(1, 2))
    assert opens == [("sync", current_b)]
    assert opens[0][1] is current_b
    assert sync.currentIndex().row() == 0
    SessionTableMixin.session_double_click(owner, "forward", forward_model.index(0, 1))
    assert opens[-1] == ("forward", forward_b)
    assert opens[-1][1] is forward_b


def test_missing_duplicate_hidden_and_other_model_indices_never_open_review(qapp, monkeypatch):
    a, b = row("a", "A"), row("b", "B")
    sync, model = table("sync", [a, b])
    forward, foreign = table("forward", [b])
    sync.setCurrentIndex(model.index(0, 0))
    opens, notices = [], []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: notices.append(args[-1]))
    owner = SimpleNamespace(
        sync_table=sync, forward_table=forward,
        snapshot=SimpleNamespace(sync=[a], forward=[b]),
        open_session_preferences=lambda *args, **kwargs: opens.append((args, kwargs)),
    )
    SessionTableMixin.session_double_click(owner, "sync", model.index(1, 1))
    owner.snapshot.sync = [a, b, row("b", "duplicate")]
    SessionTableMixin.session_double_click(owner, "sync", model.index(1, 0))
    owner.snapshot.sync = [a, b]
    sync.setRowHidden(1, True)
    SessionTableMixin.session_double_click(owner, "sync", model.index(1, 0))
    sync.setRowHidden(1, False)
    SessionTableMixin.session_double_click(owner, "sync", foreign.index(0, 0))
    SessionTableMixin.session_double_click(owner, "sync", QModelIndex())
    assert opens == []
    assert len(notices) == 4
    assert sync.currentIndex().row() == 0
