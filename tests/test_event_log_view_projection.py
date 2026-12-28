"""Portable actual LoggingMixin method-body regression and bounded view model."""
import ast
from collections import deque
from contextlib import suppress
from datetime import datetime
from pathlib import Path
import sqlite3
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

ROOT=Path(__file__).resolve().parents[1]
CONTROLLER=ROOT/"src/mutaui/ui/controllers/logging_controller.py"


class FakeView:
    """Models QPlainTextEdit's documented max-block prefix behavior; native separate."""
    def __init__(self):
        self.text=""
        self.cap=1000
        self.visible=True
        self.position=0
        self.appends=0
        self.rebuilds=0
        self.trims=0
        self.cursor=SimpleNamespace(hasSelection=lambda:False)
    def isVisible(self):return self.visible
    def verticalScrollBar(self):return self
    def value(self):return self.position
    def maximum(self):return max(0,self.blockCount()-1)
    def setValue(self,value):self.position=value
    def document(self):return self
    def blockCount(self):return self.text.count("\n")+1
    def textCursor(self):return self.cursor
    def setTextCursor(self,cursor):self.cursor=cursor
    def _trim(self):
        if self.cap and self.blockCount()>self.cap:
            self.text="\n".join(self.text.split("\n")[-self.cap:])
    def setMaximumBlockCount(self,value):
        self.cap=value
        if value!=1000:self.trims+=1
        self._trim()
    def setPlainText(self,text):
        self.rebuilds+=1;self.text=text;self._trim()
    def appendPlainText(self,text):
        self.appends+=1
        self.text=f"{self.text}\n{text}" if self.text else text
        self._trim()
    def clear(self):self.text=""


def controller_module():
    cls_node=next(n for n in ast.parse(CONTROLLER.read_text()).body if isinstance(n,ast.ClassDef) and n.name=="LoggingMixin")
    def set_text(widget,text,*,czech=None):widget.text=text
    def append(view,text,**_kwargs):view.appendPlainText(text)
    module=ModuleType("synthetic_logging_controller")
    ns=module.__dict__
    ns.update(globals())
    ns.update(set_localized_text=set_text,active_language=lambda:"en",translate_text=lambda text,_lang:text,
              append_plain_text_preserving_view=append,
              _czech_plural=lambda n,forms:forms[0] if n==1 else forms[1] if 2<=n<=4 else forms[2],
              QTimer=SimpleNamespace(singleShot=lambda *_args:None),
              QMessageBox=SimpleNamespace(information=lambda *_args:None,critical=lambda *_args:None))
    try:
        from mutaui.services import event_log_view
    except ImportError:
        pass
    else:
        for name in ("EVENT_VIEW_BLOCK_LIMIT","EventViewBudget","project_event_entry","project_event_suffix"):
            ns[name]=getattr(event_log_view,name)
    exec(compile(ast.Module(body=[cls_node],type_ignores=[]),str(CONTROLLER),"exec"),ns)
    return module


def fixture():
    mixin=controller_module().LoggingMixin
    class Host(mixin):
        def isMinimized(self):return self.minimized
    h=Host()
    h.minimized=False
    h.logs=deque(maxlen=800);h.log_view=FakeView();h.log_count_label=SimpleNamespace()
    h.saved=[]
    h.recorder=SimpleNamespace(add_event=lambda message,severity:h.saved.append((message,severity)))
    h.history=SimpleNamespace()
    h.render_log_view()
    return h


def test_single_line_evictions_keep_visible_entries_equal_to_retained_export_deque():
    h=fixture()
    for i in range(1000):h.add_log(f"synthetic event {i}")
    assert len(h.logs)==800 and len(h.saved)==1000
    assert h.log_view.text=="\n".join(h.logs)
    assert h.log_count_label.text=="800 entries"
    # An ordinary full deque update must not rebuild all 800 entries each time.
    assert h.log_view.rebuilds==1


def test_multiline_limit_retains_only_complete_suffix_not_detached_fragments():
    h=fixture()
    for i in range(400):h.add_log(f"synthetic event {i}\ndetail A\ndetail B")
    assert len(h.logs)==400 and len(h.saved)==400
    assert h.log_view.blockCount()==999
    assert h.log_view.text=="\n".join(list(h.logs)[-333:])
    assert "333 of 400" in h.log_count_label.text
    assert h.log_view.rebuilds==1


def test_oversized_single_entry_is_explicit_notice_not_partial_fragment():
    h=fixture()
    message="synthetic event\n"+"\n".join(f"line {i}" for i in range(1200))
    h.add_log(message)
    assert len(h.logs)==1 and h.saved==[(message,"info")]
    assert message in h.logs[0]
    assert "export" in h.log_view.text.lower()
    assert "line 1199" not in h.log_view.text
    assert h.log_view.blockCount()<=1000


def test_hidden_work_records_all_events_but_performs_one_visible_rebuild():
    h=fixture();h.log_view.visible=False
    for i in range(1000):h.add_log(f"synthetic event {i}")
    assert len(h.saved)==1000 and len(h.logs)==800
    assert h.log_view.appends==0 and h.log_view.rebuilds==1
    h.log_view.visible=True
    h.refresh_log_view_if_needed()
    h.refresh_log_view_if_needed()
    assert h.log_view.rebuilds==2
    assert h.log_view.text=="\n".join(h.logs)
    assert h.log_count_label.text=="800 entries"


def test_mixed_incremental_complete_suffix_matches_projection_at_every_step():
    import random
    from mutaui.services.event_log_view import project_event_suffix
    rng=random.Random(42)
    h=fixture()
    for i in range(1100):
        lines=rng.randrange(1,8)
        h.add_log(f"synthetic event {i}"+"\ndetail"*(lines-1))
        expected=project_event_suffix(h.logs,h._localized_log_entry,h._oversized_event_notice())
        assert h.log_view.text=="\n".join(entry.text for entry in expected)
        assert h.log_view.blockCount()<=1000
    assert h.log_view.rebuilds==1 and len(h.saved)==1100


def test_minimized_view_defers_projection_until_window_restores():
    h=fixture();h.minimized=True
    for i in range(20):h.add_log(f"synthetic hidden {i}")
    h.refresh_log_view_if_needed()
    assert h.log_view.rebuilds==1 and h.log_view.appends==0
    h.minimized=False;h.refresh_log_view_if_needed()
    assert h.log_view.rebuilds==2 and h.log_view.text=="\n".join(h.logs)


def test_clear_view_resets_projection_without_deleting_saved_history():
    h=fixture()
    for i in range(1000):h.add_log(f"synthetic event {i}")
    h.clear_logs()
    assert not h.logs and h.log_view.text=="" and len(h.saved)==1000
    h.add_log("synthetic next")
    assert h.log_view.text==h.logs[0] and h.log_count_label.text=="1 entry"


@pytest.mark.parametrize("case",[
    "delayed_new","delayed_same_text","delayed_no_view","delayed_empty","delayed_retry",
    "delayed_failure","immediate_success","immediate_failure","fallback_success","clear_view","append",
])
def test_existing_history_cleanup_count_contract_without_qt(case):
    from test_history_log_count import exercise_history_count
    exercise_history_count(controller_module(),case)


def test_native_qt_complete_prefix_and_surviving_selection():
    # Authored native fixture. Cloud has no PySide6; a skip is not a native pass.
    pytest.importorskip("PySide6")
    import os
    os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
    from PySide6.QtWidgets import QApplication,QPlainTextEdit,QLabel
    from mutaui.ui.controllers.logging_controller import LoggingMixin
    app=QApplication.instance() or QApplication([])
    class Host(LoggingMixin):
        def isMinimized(self):return False
    h=Host();h.logs=deque(maxlen=3);h.log_view=QPlainTextEdit();h.log_view.setMaximumBlockCount(1000)
    h.log_view.setReadOnly(True);h.log_view.show();h.log_count_label=QLabel()
    h.recorder=SimpleNamespace(add_event=lambda *_args:None)
    try:
        h.render_log_view()
        for i in range(3):h.add_log(f"synthetic {i}\ndetail")
        selected=h.log_view.document().find("synthetic 1")
        h.log_view.setTextCursor(selected)
        assert h.log_view.textCursor().selectedText()=="synthetic 1"
        h.add_log("synthetic 3\ndetail")
        assert "synthetic 0" not in h.log_view.toPlainText()
        assert h.log_view.toPlainText().count("detail")==3
        assert h.log_view.textCursor().selectedText()=="synthetic 1"
    finally:
        h.log_view.close();app.processEvents()


def test_visible_prefix_trim_preserves_non_following_scroll_and_selected_cursor_owner():
    h=fixture();h.logs=deque(maxlen=3)
    for i in range(3):h.add_log(f"synthetic {i}\ndetail")
    h.log_view.position=3
    cursor=SimpleNamespace(hasSelection=lambda:True)
    h.log_view.cursor=cursor
    h.add_log("synthetic 3\ndetail")
    assert h.log_view.position==1  # two evicted leading blocks
    assert h.log_view.cursor is cursor
    assert h.log_view.text=="\n".join(h.logs)
    h.log_view.cursor=SimpleNamespace(hasSelection=lambda:False)
    h.log_view.position=h.log_view.maximum()
    h.add_log("synthetic 4\ndetail")
    assert h.log_view.position==h.log_view.maximum()


def test_current_show_page_and_events_subtab_routes_refresh_dirty_view_only():
    main=ast.parse((ROOT/"src/mutaui/ui/main_window.py").read_text())
    functions={n.name:n for n in ast.walk(main) if isinstance(n,ast.FunctionDef)}
    for name in ("showEvent","changeEvent","set_page"):
        route=functions[name]
        assert any(isinstance(n,ast.Attribute) and n.attr=="refresh_log_view_if_needed" for n in ast.walk(route))
    pages=(ROOT/"src/mutaui/ui/controllers/pages_controller.py").read_text()
    assert "self.history_tabs.currentChanged.connect(self.refresh_log_view_if_needed)" in pages
    assert "self.log_view.setMaximumBlockCount(EVENT_VIEW_BLOCK_LIMIT)" in pages


def test_full_export_still_uses_original_retained_deque_not_display_suffix_or_notice():
    h=fixture()
    for i in range(400):h.add_log(f"synthetic {i}\ndetail A\ndetail B")
    h.add_log("synthetic giant\n"+"\n".join(f"full line {i}" for i in range(1200)))
    captured=[]
    g=h.export_logs.__func__.__globals__
    g["QFileDialog"]=SimpleNamespace(getSaveFileName=lambda *_args:("synthetic-export.txt",""))
    g["write_text_export"]=lambda path,text,*,history_path:captured.append((path,text,history_path))
    h.history.path="synthetic-unused.sqlite"
    h.export_logs()
    assert captured==[("synthetic-export.txt","\n".join(h.logs)+"\n","synthetic-unused.sqlite")]
    assert "full line 1199" in captured[0][1] and "full line 1199" not in h.log_view.text
    assert "display limit" in h.log_view.text and "display limit" not in captured[0][1]


def test_native_qt_events_subtab_refresh_after_hidden_insert():
    pytest.importorskip("PySide6")
    import os
    os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
    from PySide6.QtWidgets import QApplication,QPlainTextEdit,QLabel,QTabWidget,QWidget
    from mutaui.ui.controllers.logging_controller import LoggingMixin
    app=QApplication.instance() or QApplication([])
    class Host(LoggingMixin):
        def isMinimized(self):return False
    h=Host();h.logs=deque(maxlen=800);h.log_view=QPlainTextEdit();h.log_view.setMaximumBlockCount(1000)
    h.log_count_label=QLabel();h.recorder=SimpleNamespace(add_event=lambda *_args:None)
    tabs=QTabWidget();tabs.addTab(h.log_view,"Events");tabs.addTab(QWidget(),"File")
    tabs.currentChanged.connect(h.refresh_log_view_if_needed)
    tabs.show();app.processEvents()
    try:
        h.render_log_view()
        tabs.setCurrentIndex(1);app.processEvents()
        h.add_log("synthetic event in hidden tab")
        assert "hidden tab" not in h.log_view.toPlainText()
        tabs.setCurrentIndex(0);app.processEvents()
        assert "hidden tab" in h.log_view.toPlainText()
    finally:
        tabs.close();app.processEvents()
