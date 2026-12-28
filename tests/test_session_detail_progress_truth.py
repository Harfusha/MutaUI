"""Portable execution of the actual session detail method with synthetic native rows."""
import ast
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from mutaui.adapters.session_validation import known_session_fields_problem
from mutaui.services import endpoint_inspector, snapshot_status

SOURCE = Path(__file__).resolve().parents[1] / "src/mutaui/ui/controllers/session_actions_controller.py"
OBSERVED = datetime(2026, 1, 1, 12, 34, 56, tzinfo=timezone.utc)


class Widget:
    def __init__(self):
        self.text = ""
        self.visible = False
        self.enabled = False
        self.value = None
        self.format = ""

    def setVisible(self, value): self.visible = bool(value)
    def setEnabled(self, value): self.enabled = bool(value)
    def setFocusPolicy(self, _value): pass
    def setText(self, text): self.text = text
    def setValue(self, value): self.value = value
    def setFormat(self, value): self.format = value
    def hide(self): self.visible = False
    def show(self): self.visible = True
    def window(self): return SimpleNamespace(property=lambda _key: "dark")
    def model(self): return SimpleNamespace(rowCount=lambda: 1)
    def isHidden(self): return False


def render(progress=None, *, status="fresh", observed=OBSERVED, daemon=True, demo=False, kind="sync", language="en", now=OBSERVED, runtime_fields=None):
    """Run the actual method body without importing its PySide modules."""
    node = next(n for n in ast.walk(ast.parse(SOURCE.read_text(encoding="utf-8")))
                if isinstance(n, ast.FunctionDef) and n.name == "refresh_detail")
    ns = {
        "Any": Any,
        "Qt": SimpleNamespace(FocusPolicy=SimpleNamespace(StrongFocus=1, NoFocus=0)),
        "_REGISTRATION_CAN_BE_CONFIGURED": {"registered", "unregistered", "other"},
        "set_localized_text": lambda target, text, czech=None: target.setText(
            czech if czech is not None and language == "cs" else text),
        "set_themed_style": lambda *_args: None,
        "active_language": lambda: language,
        "translate_text": lambda text, lang: {"Transfer to {target}": "Přenos do {target}", "Syncing": "Synchronizuji"}.get(text,text) if lang=="cs" else text,
        "classify": lambda *_args: ("active","Syncing"),
        "RED": "red", "TEAL": "teal", "AMBER": "amber", "BLUE": "blue",
        "endpoint_text": lambda endpoint, _kind: str((endpoint or {}).get("path","")),
        "human_bytes": lambda value: f"{value} B",
        "conflict_count": lambda _sess: 0,
        "session_counter_text": endpoint_inspector.session_counter_text,
        "session_runtime_counters": endpoint_inspector.session_runtime_counters,
        "problem_count": lambda _sess: 0,
        "readable_record_lines": lambda *_args, **_kwargs: [],
        "session_detail_html": lambda lines, *_args, **_kwargs: "\n".join(lines),
    }
    ns["session_detail_observation"] = lambda snap, kind, *, demo: (
        snapshot_status.session_detail_observation(snap, kind, demo=demo, now=now)
    )
    ns["staging_progress_projection"] = snapshot_status.staging_progress_projection
    exec(compile(ast.Module(body=[node],type_ignores=[]),str(SOURCE),"exec"), ns)
    endpoint={"path":"synthetic"}
    if progress is not None: endpoint["stagingProgress"]=progress
    session={"identifier":"synthetic-only","name":"Synthetic","alpha":endpoint,"beta":{"path":"other"},
             "source":{"path":"synthetic"},"destination":{"path":"other"}}
    session.update(runtime_fields or {})
    assert known_session_fields_problem(session) is None
    window=SimpleNamespace(selected_session=lambda _kind: session, demo=demo, pending_action=False,
        snapshot=SimpleNamespace(daemon=daemon, registration="registered",
            sync_status=status if kind=="sync" else "fresh",
            forward_status=status if kind=="forward" else "stale",
            sync_observed_at=observed,forward_observed_at=observed),
        favorites={"sync":set(),"forward":set()},conf={})
    for key in ("table","detail_card","selection_hint","selection_actions","details","title","tag",
                "progress","favorite_button","troubleshoot_button"):
        setattr(window,f"{kind}_{key}",Widget())
    setattr(window,f"{kind}_controls",{"flush":Widget(),"pause":Widget(),"resume":Widget()})
    window.sync_autostart_button=Widget();window.sync_autostart_note=Widget()
    ns["refresh_detail"](window,kind)
    return (getattr(window,f"{kind}_details").text,getattr(window,f"{kind}_tag").text,
            getattr(window,f"{kind}_progress"),getattr(window,f"{kind}_controls"))


@pytest.mark.parametrize("progress",[
    {"path":"synthetic","expectedSize":0,"receivedSize":1048576},
    {"path":"synthetic","receivedSize":1048576},
    {"path":"synthetic","expectedSize":100,"receivedSize":150},
    {"path":"synthetic","expectedSize":100},
    {"path":"synthetic","expectedSize":0,"receivedSize":0},
])
def test_admitted_unknown_or_exceeded_counter_never_fabricates_percent(progress):
    text,tag,bar,_=render(progress)
    line=next(line for line in text.splitlines() if line.startswith("Transfer to"))
    assert "%" not in line
    assert not bar.visible
    if "receivedSize" in progress:
        assert f"{progress['receivedSize']} B" in line
    else:
        assert "unknown" in line.lower()
    if progress.get("expectedSize",0)>0 and progress.get("receivedSize",0)>progress.get("expectedSize",0):
        assert "exceeded" in line.lower()


def test_positive_known_current_transfer_keeps_actual_percent_and_controls():
    text,tag,bar,controls=render({"path":"synthetic","expectedSize":200,"receivedSize":75})
    assert bar.visible and bar.value==38
    assert "38 %" in text and "75 B / 200 B" in text
    assert controls["flush"].enabled and controls["pause"].enabled


@pytest.mark.parametrize("status,daemon,observed",[
    ("stale",False,OBSERVED),("incomplete",True,OBSERVED),("fresh",True,None),
])
def test_historical_incomplete_or_unverified_detail_is_not_live(status,daemon,observed):
    text,tag,bar,controls=render({"path":"synthetic","expectedSize":200,"receivedSize":75},
        status=status,daemon=daemon,observed=observed)
    labels={"stale":"Last known","incomplete":"Incomplete","fresh":"Unverified"}
    assert labels[status] in tag and labels[status] in text
    assert not bar.visible
    assert "75 B / 200 B" in text
    assert controls["pause"].enabled  # existing native command preflight is unchanged


def test_independent_current_sync_kind_and_demo_czech_scope():
    text,tag,bar,_=render({"expectedSize":200,"receivedSize":75},demo=True,language="cs")
    assert "Simulovaná data" in text and "Simulovaná data" in tag
    assert "Přenos do" in text
    assert bar.visible
    current,tag,bar,_=render({"expectedSize":200,"receivedSize":75})
    assert "Current" in current and "Current" in tag and bar.visible


def test_forward_detail_distinguishes_last_observed_without_a_sync_progress_bar():
    text,tag,bar,_=render(status="stale",daemon=False,kind="forward")
    assert "Last known" in text and "Last known" in tag
    assert not bar.visible


@pytest.mark.parametrize("received,expected,percentage,overrun",[
    (0,100,0,False),(1,8,12,False),(3,8,38,False),(100,100,100,False),
    (2**64-1,2**64-1,100,False),(2**64-1,2**64-2,None,True),
    (False,100,None,False),(0,0,None,False),(None,100,None,False),
    (-1,10,None,False),(1,2**64,None,False),
])
def test_projection_counter_boundary_and_nearest_even_percent(received,expected,percentage,overrun):
    result=snapshot_status.staging_progress_projection({"receivedSize":received,"expectedSize":expected})
    assert result.percentage==percentage and result.estimate_exceeded is overrun


def test_observation_timestamp_and_invalid_authority_not_fabricated():
    valid=SimpleNamespace(daemon=True,sync_status="fresh",sync_observed_at=OBSERVED,
                          forward_status="stale",forward_observed_at=OBSERVED)
    fresh=snapshot_status.session_detail_observation(valid,"sync",demo=False,now=OBSERVED)
    assert fresh.current and snapshot_status.format_observed_time(OBSERVED) in fresh.label.en
    stale=snapshot_status.session_detail_observation(valid,"forward",demo=False,now=OBSERVED)
    assert not stale.current and snapshot_status.format_observed_time(OBSERVED) in stale.label.cs
    invalid=SimpleNamespace(daemon="true",sync_status="fresh",sync_observed_at="synthetic unverified")
    scope=snapshot_status.session_detail_observation(invalid,"sync",demo=False,now=OBSERVED)
    assert not scope.current and scope.label.en=="Unverified"


@pytest.mark.parametrize("kind", ["sync", "forward"])
@pytest.mark.parametrize("observed, expected, is_current", [
    (OBSERVED, "Current", True),
    (OBSERVED - timedelta(seconds=60), "Current", True),
    (OBSERVED - timedelta(seconds=60, microseconds=1), "Last known", False),
    (OBSERVED - timedelta(hours=5), "Last known", False),
    (OBSERVED + timedelta(microseconds=1), "Unverified", False),
    (OBSERVED.replace(tzinfo=None), "Unverified", False),
    ("bad clock", "Unverified", False),
    (None, "Unverified", False),
])
def test_sticky_fresh_detail_expires_at_own_observation_boundary(kind, observed, expected, is_current):
    text, tag, bar, _ = render({"expectedSize": 200, "receivedSize": 75},
        kind=kind, observed=observed)
    assert expected in tag and expected in text
    assert bar.visible is (is_current and kind == "sync")
    if kind == "sync":
        assert "75 B / 200 B" in text


def test_old_incomplete_detail_preserves_partial_and_historical_truth():
    snap = SimpleNamespace(daemon=True, sync_status="incomplete",
                           sync_observed_at=OBSERVED - timedelta(hours=4))
    receipt = snapshot_status.session_detail_observation(snap, "sync", demo=False, now=OBSERVED)
    assert not receipt.current
    assert "Incomplete" in receipt.label.en and "Last known" in receipt.label.en
    assert "Neúplný" in receipt.label.cs and "Poslední známý" in receipt.label.cs


def test_demo_receipt_stays_explicitly_simulated_without_live_clock_expiry():
    text, tag, bar, _ = render({"expectedSize": 200, "receivedSize": 75},
        demo=True, now=OBSERVED + timedelta(hours=8), language="cs")
    assert "Simulovaná data" in text and "Simulovaná data" in tag and bar.visible


@pytest.mark.parametrize("kind", ["sync", "forward"])
def test_selected_session_detail_does_not_display_paused_unobserved_counters_as_zero(kind):
    text, _, _, _ = render(kind=kind, runtime_fields={"paused": True})
    if kind == "sync":
        assert "Successful cycles: —" in text and "Conflicts: —" in text
    else:
        for label in ("Open connections:", "Total:", "Data out:", "Data in:"):
            assert f"{label} —" in text


def test_selected_forward_detail_distinguishes_reported_zero_from_omission():
    text, _, _, _ = render(kind="forward", runtime_fields={
        "paused": False, "openConnections": 0, "totalOutboundData": 0,
    })
    assert "Open connections: 0" in text
    assert "Total: —" in text
    assert "Data out: 0 B" in text
    assert "Data in: —" in text
