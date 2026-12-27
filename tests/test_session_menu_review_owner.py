"""Session context menu actions must belong to the row and scope the user reviewed."""

from types import SimpleNamespace

from mutaui.ui.controllers import session_actions_controller as controller


class FakeHost(controller.SessionActionsMixin):
    def __init__(self, *, paused=False, registration="registered", demo=False):
        self.client = SimpleNamespace(binary="synthetic-cli")
        self.action_planner = object()
        self.snapshot = SimpleNamespace(binary=self.client.binary, registration=registration)
        self.demo = demo
        self.pending_action = False
        self.favorites = {"sync": set(), "forward": set()}
        self.session = {"identifier": "A", "paused": paused}
        self.visible = True
        self.selected = True
        self.calls = []
        self.errors = []
        index = SimpleNamespace(isValid=lambda: self.session is not None, row=lambda: 0)
        self.sync_table = self.forward_table = SimpleNamespace(
            indexAt=lambda _point: index,
            currentIndex=lambda: index,
            selectRow=lambda _row: None,
            selectionModel=lambda: SimpleNamespace(hasSelection=lambda: self.selected),
            isRowHidden=lambda _row: not self.visible,
            viewport=lambda: SimpleNamespace(mapToGlobal=lambda point: point),
        )

    def selected_session(self, _kind):
        return self.session

    def report_error(self, message):
        self.errors.append(message)

    def toggle_favorite(self, kind):
        self.calls.append(("favorite", kind, self.session["identifier"]))

    def copy_session_id(self, kind):
        self.calls.append(("copy", kind, self.session["identifier"]))

    def statusBar(self):
        return None

    def copy_session_paths(self, kind):
        self.calls.append(("paths", kind, self.session["identifier"]))

    def export_session_json(self, kind):
        self.calls.append(("json", kind, self.session["identifier"]))

    def open_troubleshooter(self, identifier):
        self.calls.append(("troubleshoot", identifier))

    def session_action(self, kind, action):
        self.calls.append(("action", kind, action, self.session["identifier"]))

    def run_command(self, kind, action, **kwargs):
        self.calls.append(("command", kind, action, kwargs, self.client.binary))


def open_menu(monkeypatch, host, action, change=lambda _host: None):
    class Menu:
        def __init__(self, _table):
            self.callbacks = {}

        def addAction(self, text, callback):
            self.callbacks[text] = callback

        def addSeparator(self):
            pass

        def exec(self, _point):
            change(host)
            self.callbacks[action]()

    monkeypatch.setattr(controller, "QMenu", Menu)
    monkeypatch.setattr(controller, "active_language", lambda: "en")
    monkeypatch.setattr(controller, "translate_text", lambda text, _language: text)
    # The separate startup confirmation path is tested below.
    host.toggle_sync_startup = lambda: host.calls.append(("startup", host.session["identifier"]))
    host.session_context_menu("sync", None)


def test_stale_pause_does_not_dispatch_on_replacement_session(monkeypatch):
    host = FakeHost()
    open_menu(
        monkeypatch, host, "Pause",
        lambda owner: setattr(owner, "session", {"identifier": "B", "paused": False}),
    )
    assert host.calls == []
    assert len(host.errors) == 1


def test_open_menu_cannot_act_on_replacement_selection(monkeypatch):
    labels = (
        "☆ Add to Favorites", "Copy ID", "Copy Path / Endpoints", "Export JSON…",
        "Troubleshoot…", "Pause", "Sync Now", "Disable Start at Sign-In (Pause)",
    )
    for label in labels:
        host = FakeHost()
        open_menu(
            monkeypatch, host, label,
            lambda owner: setattr(owner, "session", {"identifier": "B", "paused": False}),
        )
        assert host.calls == [], label
        assert len(host.errors) == 1, label


def test_open_menu_accepts_same_owner_new_observation(monkeypatch):
    for label, expected in (
        ("☆ Add to Favorites", ("favorite", "sync", "A")),
        ("Copy ID", ("copy", "sync", "A")),
        ("Copy Path / Endpoints", ("paths", "sync", "A")),
        ("Export JSON…", ("json", "sync", "A")),
        ("Troubleshoot…", ("troubleshoot", "A")),
        ("Pause", ("action", "sync", "pause", "A")),
        ("Sync Now", ("action", "sync", "flush", "A")),
        ("Disable Start at Sign-In (Pause)", ("startup", "A")),
    ):
        host = FakeHost()

        def refresh(owner):
            owner.session = {"identifier": "A", "paused": False, "name": "New observation"}
            owner.snapshot = SimpleNamespace(binary=owner.client.binary, registration="registered")

        open_menu(monkeypatch, host, label, refresh)
        assert host.calls == [expected], label
        assert not host.errors, label


def test_open_menu_rejects_lost_cli_visible_selection_and_label_intent(monkeypatch):
    for action, change in (
        ("Pause", lambda h: setattr(h, "client", SimpleNamespace(binary=h.client.binary))),
        ("Pause", lambda h: setattr(h.client, "binary", "other-cli")),
        ("Pause", lambda h: setattr(h, "action_planner", object())),
        ("Pause", lambda h: setattr(h.snapshot, "binary", "other-cli")),
        ("Pause", lambda h: setattr(h, "session", None)),
        ("Pause", lambda h: setattr(h, "visible", False)),
        ("Pause", lambda h: setattr(h, "selected", False)),
        ("Pause", lambda h: setattr(h, "pending_action", True)),
        ("Pause", lambda h: h.session.update(paused=True)),
        ("☆ Add to Favorites", lambda h: h.favorites["sync"].add("A")),
        ("Disable Start at Sign-In (Pause)",
         lambda h: setattr(h.snapshot, "registration", "other")),
    ):
        host = FakeHost()
        open_menu(monkeypatch, host, action, change)
        assert host.calls == [], action
        assert len(host.errors) == 1, action


def test_menu_resume_and_demo_copy_preserve_valid_behavior(monkeypatch):
    host = FakeHost(paused=True)
    open_menu(monkeypatch, host, "Resume")
    assert host.calls == [("action", "sync", "resume", "A")]
    assert not host.errors
    host = FakeHost(paused=True)
    open_menu(monkeypatch, host, "Resume", lambda h: h.session.update(paused=False))
    assert not host.calls
    assert len(host.errors) == 1
    host = FakeHost(demo=True)
    open_menu(monkeypatch, host, "Copy ID")
    assert host.calls == [("copy", "sync", "A")]
    assert not host.errors


def answer_startup(monkeypatch, host, change=lambda _host: None, *, yes=True):
    buttons = SimpleNamespace(Yes=1, No=2)

    def question(*_args):
        change(host)
        return buttons.Yes if yes else buttons.No

    monkeypatch.setattr(controller, "QMessageBox", SimpleNamespace(
        StandardButton=buttons, question=question,
    ))
    monkeypatch.setattr(controller, "active_language", lambda: "en")
    monkeypatch.setattr(controller, "translate_text", lambda text, _language: text)
    host.toggle_sync_startup()


def test_startup_consent_does_not_dispatch_to_new_cli(monkeypatch):
    host = FakeHost()
    answer_startup(
        monkeypatch, host, lambda h: setattr(h.client, "binary", "other-cli"),
    )
    assert host.calls == []
    assert len(host.errors) == 1


def test_startup_confirmation_never_dispatches_against_changed_owner(monkeypatch):
    for paused, registration in ((False, "registered"), (False, "unregistered"),
                                 (True, "unregistered")):
        for change in (
            lambda h: setattr(h, "client", SimpleNamespace(binary=h.client.binary)),
            lambda h: setattr(h.client, "binary", "other-cli"),
            lambda h, paused=paused: setattr(h, "session", {"identifier": "B", "paused": paused}),
            lambda h: setattr(h, "action_planner", object()),
            lambda h, paused=paused: h.session.update(paused=not paused),
            lambda h: setattr(h.snapshot, "registration", "other"),
            lambda h: setattr(h, "pending_action", True),
        ):
            host = FakeHost(paused=paused, registration=registration)
            answer_startup(monkeypatch, host, change)
            assert not host.calls
            assert len(host.errors) == 1


def test_startup_confirmation_unchanged_and_cancel_keep_exact_commands(monkeypatch):
    for paused, registration, command in (
        (False, "registered", ("command", "sync", "pause", {"target": "A"}, "synthetic-cli")),
        (False, "unregistered", ("command", "daemon", "register", {}, "synthetic-cli")),
        (True, "unregistered", ("command", "sync", "resume",
                                {"target": "A", "register_before": True}, "synthetic-cli")),
        (True, "registered", ("command", "sync", "resume",
                              {"target": "A", "register_before": False}, "synthetic-cli")),
    ):
        host = FakeHost(paused=paused, registration=registration)
        answer_startup(monkeypatch, host)
        assert host.calls == [command]
        assert not host.errors
        if not paused or registration != "registered":
            host = FakeHost(paused=paused, registration=registration)
            answer_startup(monkeypatch, host, yes=False)
            assert not host.calls
            assert not host.errors
