"""Snapshot polling, worker dispatch, and lifecycle mixin for MainWindow."""

from __future__ import annotations

import math
import sys
import time
from collections.abc import Callable
from datetime import datetime
from html import escape
from typing import Any, Literal

from mutaui.adapters.mutagen_client import (
    MutagenClient,
    MutagenCommandTimeout,
    MutagenError,
    MutagenLaunchError,
    Snapshot,
    classify,
    classify_daemon_error,
    conflict_count,
    endpoint_text,
    problem_count,
    read_registration,
)
from mutaui.services.quiet_hours import quiet_hours_active
from mutaui.services.server_groups import session_servers
from mutaui.services.session_doctor import FRESHNESS_SECONDS
from mutaui.services.snapshot_status import (
    compute_daemon_controls,
    compute_overview_scope,
    daemon_connection_failed,
    format_daemon_status,
    format_footer_status,
    format_hero_status,
    format_registration_status,
    format_session_list_summaries,
    format_side_status,
    parse_mutagen_version_output,
)
from mutaui.ui.formatters import _czech_plural
from mutaui.ui.localization import set_localized_text, set_localized_tooltip
from mutaui.ui.preferences import active_language
from mutaui.ui.session_alerts import check_alerts as check_session_alerts
from mutaui.ui.styles.main_stylesheet import AMBER, RED, TEAL
from mutaui.ui.widgets.basic import set_themed_style
from mutaui.ui.worker import cleanup_worker_dispatcher, submit_background_task


def _reset_forward_traffic(window: Any) -> None:
    window.traffic_meter.reset()
    window._traffic_observation_binary = None
    window.traffic_rates = (None, None)
    window._traffic_sample_pending = False


def _apply_forward_traffic(window: Any, snapshot: Snapshot) -> None:
    if window.demo:
        return
    observed = getattr(snapshot, "forward_observed_monotonic", None)
    if (
        not snapshot.daemon
        or snapshot.forward_status != "fresh"
        or not snapshot.binary
        or snapshot.binary != getattr(getattr(window, "client", None), "binary", None)
        or not isinstance(observed, (int, float))
        or isinstance(observed, bool)
        or not math.isfinite(observed)
    ):
        _reset_forward_traffic(window)
        return
    if getattr(window, "_traffic_observation_binary", None) != snapshot.binary:
        window.traffic_meter.reset()
    window._traffic_observation_binary = snapshot.binary
    window.traffic_rates = window.traffic_meter.update(snapshot.forward, now=observed)
    window._traffic_sample_pending = True


class SnapshotLifecycleMixin:
    """Mixin managing worker thread pools, periodic polling, and snapshot application."""

    _last_snapshot_received_monotonic: float | None = None
    _last_snapshot_notice: str = ""

    def _cleanup_worker_dispatcher(self: Any) -> None:
        cleanup_worker_dispatcher(self)

    def submit(
        self: Any,
        work: Callable[[], Any],
        on_result: Callable[[Any], None] | None = None,
        on_error: Callable[[str], None] | None = None,
        on_done: Callable[[], None] | None = None,
    ) -> None:
        submit_background_task(self, work, on_result=on_result, on_error=on_error, on_done=on_done)

    def report_refresh_error(self: Any, message: str) -> None:
        """Keep background polling failures visible without opening a nested modal loop."""
        self.add_log("ERROR: " + message)
        set_localized_text(
            self.footer,
            "Session refresh failed",
            czech="Obnovení relací selhalo",
        )
        troubleshooter = getattr(self, "_active_troubleshooter", None)
        notify_failure = getattr(troubleshooter, "refresh_failed", None)
        if callable(notify_failure):
            notify_failure()

    def refresh(self: Any, *, force: bool = False) -> None:
        # Auto-safe attempts have already consumed their budget. This invocation
        # either owns their one read or leaves them unsuccessful; a later poll
        # must not inherit these tickets after cancellation or a CLI change.
        recovery_tickets = getattr(self, "_pending_autosafe_sessions", ())
        self._pending_autosafe_sessions = ()
        recovery_tracker = getattr(self, "health_tracker", None) if recovery_tickets else None
        recovery_client = self.client if recovery_tickets else None
        cancel_event = getattr(self, "_refresh_cancel_event", None)
        if getattr(self, "_shutdown_pending", False) or (
            cancel_event is not None and cancel_event.is_set()
        ):
            return
        traffic_binary = getattr(self, "_traffic_observation_binary", None)
        if not self.demo and traffic_binary is not None and traffic_binary != self.client.binary:
            # Even a deferred/invalidated poll must not preserve the old CLI's baseline.
            _reset_forward_traffic(self)
        if not self.demo and not self.poll_backoff.can_retry(force):
            return
        if self.demo:
            observed_at = datetime.now().astimezone()
            self.snapshot.sync_observed_at = observed_at
            self.snapshot.forward_observed_at = observed_at
            self.snapshot.sync_status = "fresh"
            self.snapshot.forward_status = "fresh"
            self.snapshot.sessions_stale = False
            self.apply_snapshot(self.snapshot)
            return
        if self.pending_poll:
            if force:
                self._refresh_generation += 1
                self._refresh_again = True
            return
        if self.pending_action:
            return
        owner = object()
        self._snapshot_poll_owner = owner
        self.pending_poll = True
        self._refresh_generation += 1
        generation = self._refresh_generation
        self._poll_started_at = time.monotonic()
        binary = self.client.binary

        def work() -> Snapshot:
            snap = Snapshot(binary=client.binary)
            snap.registration, snap.registration_command = read_registration(client.binary)
            if not client.binary:
                snap.daemon = False
                snap.daemon_state = "unconfigured"
                snap.sync_status = "unavailable"
                snap.forward_status = "unavailable"
                binary_label = "mutagen.exe" if sys.platform == "win32" else "Mutagen CLI"
                snap.error = f"{binary_label} is not configured. Open Settings."
                return snap

            list_results: dict[
                str,
                tuple[
                    list[dict[str, Any]],
                    Literal["fresh", "stale", "unavailable", "incomplete", "unknown"],
                    str,
                    datetime | None,
                    int,
                ],
            ] = {}
            errors: list[tuple[str, MutagenError]] = []
            for kind in ("sync", "forward"):
                command_started = time.monotonic()
                try:
                    parsed = client.list_sessions_checked(kind)
                    observed_monotonic = time.monotonic()
                    snap.command_durations[f"{kind} list"] = max(
                        0.0, observed_monotonic - command_started
                    )
                    if kind == "forward":
                        snap.forward_observed_monotonic = observed_monotonic
                    observed_at = datetime.now().astimezone()
                    kind_status: Literal["fresh", "incomplete"] = (
                        "incomplete" if parsed.incomplete else "fresh"
                    )
                    kind_error = (
                        f"{kind.title()} list incomplete: dropped {parsed.rejected_count} invalid entries."
                        if parsed.incomplete
                        else ""
                    )
                    list_results[kind] = (
                        parsed.sessions,
                        kind_status,
                        kind_error,
                        observed_at,
                        parsed.rejected_count,
                    )
                except MutagenError as exc:
                    snap.command_durations[f"{kind} list"] = max(
                        0.0, time.monotonic() - command_started
                    )
                    errors.append((kind, exc))
                    list_results[kind] = ([], "unavailable", str(exc), None, 0)

            (
                snap.sync,
                snap.sync_status,
                snap.sync_error,
                snap.sync_observed_at,
                snap.sync_incomplete_count,
            ) = list_results["sync"]
            (
                snap.forward,
                snap.forward_status,
                snap.forward_error,
                snap.forward_observed_at,
                snap.forward_incomplete_count,
            ) = list_results["forward"]
            sync_ok = snap.sync_status in ("fresh", "incomplete")
            fwd_ok = snap.forward_status in ("fresh", "incomplete")
            snap.daemon = sync_ok or fwd_ok
            snap.sessions_stale = not (
                snap.sync_status == "fresh" and snap.forward_status == "fresh"
            )
            if snap.daemon:
                snap.daemon_state = "running"
                snap.last_contact_at = snap.sync_observed_at or snap.forward_observed_at
                detail_parts: list[str] = []
                if snap.sync_error:
                    detail_parts.append(
                        snap.sync_error
                        if snap.sync_status == "incomplete"
                        else f"Sync: {snap.sync_error}"
                    )
                if snap.forward_error:
                    detail_parts.append(
                        snap.forward_error
                        if snap.forward_status == "incomplete"
                        else f"Forwarding: {snap.forward_error}"
                    )
                snap.error = "; ".join(detail_parts)
            else:
                if len(errors) == 1:
                    snap.error = str(errors[0][1])
                else:
                    snap.error = "; ".join(
                        f"{'Sync' if kind == 'sync' else 'Forwarding'}: {exc}"
                        for kind, exc in errors
                    )
                if any(
                    isinstance(exc, (MutagenCommandTimeout, MutagenLaunchError))
                    for _, exc in errors
                ):
                    snap.daemon_state = "unavailable"
                else:
                    classified = {classify_daemon_error(str(exc)) for _, exc in errors}
                    snap.daemon_state = "unavailable" if "unavailable" in classified else "stopped"

            if version_valid:
                snap.version = cached_version
                snap.version_status = "cached"
            else:
                try:
                    raw_version = client.get_version()
                    parsed_ver, ver_status, ver_err = parse_mutagen_version_output(raw_version)
                    snap.version_status = ver_status
                    snap.version_error = ver_err
                    if ver_status == "fresh":
                        snap.version = parsed_ver
                    else:
                        snap.version = cached_version if cache_binary == binary else ""
                except MutagenError as exc:
                    snap.version_status = "unavailable"
                    snap.version_error = str(exc)
                    snap.version = cached_version if cache_binary == binary else ""
            return snap

        def owns_poll() -> bool:
            return getattr(self, "_snapshot_poll_owner", None) is owner

        def read_is_current() -> bool:
            return (
                owns_poll()
                and not getattr(self, "_shutdown_pending", False)
                and (cancel_event is None or not cancel_event.is_set())
                and generation == self._refresh_generation
                and binary == self.client.binary
            )

        def mark_unavailable(message: str, *, render: bool = True) -> None:
            nonlocal recovery_tickets
            if not read_is_current():
                return
            recovery_tickets = ()
            # A failed read is not an authoritative empty list. Retain the old
            # same-binary rows through the usual stale-snapshot projection.
            self.snapshot.sessions_stale = True
            failed = Snapshot(
                binary=binary,
                daemon_state="unavailable" if binary else "unconfigured",
                sync_status="unavailable",
                forward_status="unavailable",
                sessions_stale=True,
                error=message,
            )
            if render:
                try:
                    self.apply_snapshot(failed, generation=generation)
                except Exception:
                    render = False
            if not render and read_is_current():
                # Do not recursively re-render after a presentation exception.
                # The previous data is now historical, not current authority.
                current = self.snapshot
                current.sessions_stale = True
                current.daemon = False
                current.daemon_state = failed.daemon_state
                current.error = message
                for kind in ("sync", "forward"):
                    known = (
                        getattr(current, f"{kind}_observed_at", None) is not None
                        or bool(getattr(current, kind, ()))
                    )
                    setattr(current, f"{kind}_status", "stale" if known else "unavailable")
            if read_is_current():
                self.report_refresh_error(message)

        def apply_if_current(snap: Snapshot) -> None:
            nonlocal recovery_tickets
            if read_is_current():
                # Consume the exact dispatch's tickets even if rendering fails.
                tickets, recovery_tickets = recovery_tickets, ()
                complete_native = (
                    snap.daemon is True and not snap.sessions_stale
                    and snap.sync_status == "fresh" and snap.forward_status == "fresh"
                ) if tickets else False
                try:
                    authoritative = self.apply_snapshot(snap, generation=generation)
                except Exception as exc:
                    mark_unavailable(str(exc), render=False)
                    return
                if (
                    tickets and recovery_tracker is not None
                    and read_is_current()
                    and self.health_tracker is recovery_tracker
                    and self.client is recovery_client
                    and snap.binary == binary
                ):
                    complete = (
                        complete_native and authoritative is True
                        and snap.sync_status == "fresh"
                        and snap.forward_status == "fresh"
                    )
                    for ticket in tickets:
                        matching = [
                            (kind, row)
                            for kind, rows in (("sync", snap.sync), ("forward", snap.forward))
                            for row in rows
                            if row.get("identifier") == ticket.session_identifier
                        ] if complete else []
                        succeeded = len(matching) == 1 and (
                            classify(matching[0][1], matching[0][0])[0] in {"active", "busy"}
                        )
                        recovery_tracker.complete_recovery_attempt(ticket, succeeded=succeeded)

        def finish_poll() -> None:
            if not owns_poll():
                return
            current = read_is_current()
            self._snapshot_poll_owner = None
            self.pending_poll = False
            if getattr(self, "_shutdown_pending", False) or (
                cancel_event is not None and cancel_event.is_set()
            ):
                self._refresh_again = False
                return
            if self._refresh_again or binary != self.client.binary:
                self._refresh_again = False
                self.refresh(force=True)
            elif current:
                self._complete_pending_launch_requests()

        try:
            client = MutagenClient(binary, readonly_cancel_event=cancel_event)
            cached_version, cache_at, cache_binary = self._version_cache
            version_valid = cache_binary == binary and time.monotonic() - cache_at < 600
            self.submit(work, apply_if_current, on_error=mark_unavailable, on_done=finish_poll)
        except Exception as exc:
            # Dispatcher construction/start failed before it could deliver a
            # terminal callback. Release the same owner, never a successor.
            try:
                mark_unavailable(str(exc))
            finally:
                finish_poll()

    def apply_snapshot(self: Any, snap: Snapshot, *, generation: int | None = None) -> bool:
        if generation is not None and generation != self._refresh_generation:
            return False
        if self.demo:
            now = datetime.now().astimezone()
            for kind in ("sync", "forward"):
                observed_at = getattr(snap, f"{kind}_observed_at")
                fresh = (
                    observed_at is not None
                    and 0 <= (now - observed_at.astimezone()).total_seconds() <= FRESHNESS_SECONDS
                )
                setattr(snap, f"{kind}_status", "fresh" if fresh else "stale")
            snap.sessions_stale = snap.sync_status != "fresh" or snap.forward_status != "fresh"
        received_at = time.monotonic()
        if (
            self._last_snapshot_received_monotonic is not None
            and received_at - self._last_snapshot_received_monotonic > 180
        ):
            self.health_tracker.note_environment_event("wake", now=received_at)
        self._last_snapshot_received_monotonic = received_at
        if not self.demo:
            # Local process sampling is independent of the selected CLI.
            # Preserve the timestamp with the exact same measured values.
            snap.cpu, snap.memory, snap.processes, snap.resource_observed_at = (
                self.snapshot.cpu,
                self.snapshot.memory,
                self.snapshot.processes,
                self.snapshot.resource_observed_at,
            )
        if not self.demo and snap.binary == self.snapshot.binary:
            prev_sync_known = (
                self.snapshot.sync_status in ("fresh", "stale", "incomplete")
                or self.snapshot.sync_observed_at is not None
                or bool(self.snapshot.daemon and self.snapshot.sync)
            )
            prev_fwd_known = (
                self.snapshot.forward_status in ("fresh", "stale", "incomplete")
                or self.snapshot.forward_observed_at is not None
                or bool(self.snapshot.daemon and self.snapshot.forward)
            )
            if snap.sync_status == "unavailable" and prev_sync_known:
                snap.sync = list(self.snapshot.sync)
                snap.sync_observed_at = self.snapshot.sync_observed_at
                snap.sync_status = "stale"
            if snap.forward_status == "unavailable" and prev_fwd_known:
                snap.forward = list(self.snapshot.forward)
                snap.forward_observed_at = self.snapshot.forward_observed_at
                snap.forward_status = "stale"
            if snap.last_contact_at is None:
                snap.last_contact_at = self.snapshot.last_contact_at
            if snap.daemon:
                snap.sessions_stale = not (
                    snap.sync_status == "fresh" and snap.forward_status == "fresh"
                )
            else:
                snap.sessions_stale = snap.sync_status in (
                    "stale",
                    "incomplete",
                ) or snap.forward_status in ("stale", "incomplete")
            snap.command_durations = dict(snap.command_durations)
        self.snapshot = snap
        authoritative = False
        if hasattr(self, "diagnostics_view"):
            authoritative = self.update_diagnostics(snap, render=self.pages.currentIndex() == 7)
        self.adaptive_policy.observe(snap)
        self.update_polling_mode()
        if snap.version and snap.binary and snap.version_status in ("fresh", "unknown"):
            current_version, cached_at, cached_binary = self._version_cache
            if (
                snap.version != current_version
                or snap.binary != cached_binary
                or time.monotonic() - cached_at >= 600
            ):
                self._version_cache = (snap.version, time.monotonic(), snap.binary)
        _apply_forward_traffic(self, snap)
        if not self.demo:
            self.check_alerts(snap)
        if not self.demo:
            self.poll_backoff.observe(bool(snap.daemon))

        duration_ms = (
            (time.monotonic() - self._poll_started_at) * 1000 if self._poll_started_at else 0
        )
        retry_seconds = self.poll_backoff.remaining()
        refreshed_time = datetime.now().strftime("%H:%M:%S")
        overview = compute_overview_scope(
            snap,
            classify,
            retry_seconds=retry_seconds,
            duration_ms=duration_ms,
            refreshed_time=refreshed_time,
        )

        if not self.demo and hasattr(self, "add_log"):
            notice_parts: list[str] = []
            if snap.sync_status == "incomplete" and snap.sync_error:
                notice_parts.append(snap.sync_error)
            if snap.forward_status == "incomplete" and snap.forward_error:
                notice_parts.append(snap.forward_error)
            if snap.version_status in ("invalid", "unavailable") and snap.version_error:
                notice_parts.append(f"Version check: {snap.version_error}")
            notice = "; ".join(notice_parts)
            if notice and notice != self._last_snapshot_notice:
                self._last_snapshot_notice = notice
                self.add_log(notice)
            elif not notice:
                self._last_snapshot_notice = ""

        if self.demo:
            set_localized_text(self.updated, "DEMO DATA")
        else:
            set_localized_text(
                self.updated,
                overview.updated_banner.en,
                czech=overview.updated_banner.cs,
            )
            self.updated.setToolTip(f"<qt>{escape(self.updated.text())}</qt>")

        self._version_label_text = snap.version or "Version: unavailable"
        if hasattr(self, "version_label"):
            if snap.version:
                set_localized_text(self.version_label, self._version_label_text)
            else:
                set_localized_text(self.version_label, "Version: unavailable")
            if snap.version_error:
                self.version_label.setToolTip(snap.version_error)
            elif snap.version_status == "cached":
                set_localized_tooltip(self.version_label, "Cached CLI version")
            else:
                self.version_label.setToolTip("")

        reg_text, default_autostart_hint = format_registration_status(
            snap.registration, platform_name=sys.platform
        )
        set_localized_text(self.register_message, reg_text.en, czech=reg_text.cs)
        self.register_message.setToolTip(snap.registration_command or default_autostart_hint)

        side_title, side_sub, side_accent = format_side_status(snap, czech_plural=_czech_plural)
        accent_colors = {"teal": TEAL, "amber": AMBER, "red": RED}
        if self.demo:
            set_localized_text(self.side_state, "Demo mode")
            set_localized_text(self.side_sub, "Simulated data")
        else:
            set_localized_text(self.side_state, side_title.en, czech=side_title.cs)
            set_localized_text(self.side_sub, side_sub.en, czech=side_sub.cs)
        set_themed_style(self.side_state, f"color:{accent_colors.get(side_accent, AMBER)}")

        hero_title, hero_sub = format_hero_status(snap)
        if self.demo:
            set_localized_text(self.hero_title, "Demo mode")
            set_localized_text(
                self.hero_sub,
                "No daemon is connected. Mutagen sessions and metrics are simulated.",
            )
        else:
            set_localized_text(self.hero_title, hero_title.en, czech=hero_title.cs)
            set_localized_text(self.hero_sub, hero_sub.en, czech=hero_sub.cs)
        if hasattr(self, "hero_badge"):
            if snap.version:
                set_localized_text(self.hero_badge, snap.version)
                self.hero_badge.setVisible(True)
            else:
                self.hero_badge.setVisible(False)

        daemon_title, daemon_desc, daemon_accent = format_daemon_status(snap)
        if self.demo:
            set_localized_text(self.daemon_title, "Demo mode")
            set_localized_text(
                self.daemon_desc,
                "No daemon is connected. Mutagen sessions and metrics are simulated.",
            )
        else:
            set_localized_text(self.daemon_title, daemon_title.en, czech=daemon_title.cs)
            set_localized_text(self.daemon_desc, daemon_desc.en, czech=daemon_desc.cs)
        set_themed_style(
            self.daemon_title,
            f"color:{accent_colors.get(daemon_accent, AMBER)};font-size:22px;font-weight:750",
        )

        self.update_daemon_action_controls(snap)

        for key, text in overview.metric_values.items():
            self.metric_widgets[key].setText(text)
        if hasattr(self, "overview_scope_label"):
            set_localized_text(
                self.overview_scope_label,
                overview.scope_banner.en,
                czech=overview.scope_banner.cs,
            )
            scope_color = {
                "fresh": TEAL,
                "stale": AMBER,
                "unavailable": RED,
            }.get(overview.scope_severity, AMBER)
            set_themed_style(self.overview_scope_label, f"color:{scope_color}; font-size:11px;")

        lang = active_language()
        ring_tooltip = overview.ring_detail.cs if lang == "cs" else overview.ring_detail.en
        self.health_ring.set_health(
            overview.ring_total,
            overview.ring_problem,
            scope=overview.ring_scope,
            detail=ring_tooltip,
        )
        set_localized_tooltip(self.health_ring, overview.ring_detail.en)
        self.health_ring.setProperty("mutauiCzechTooltip", overview.ring_detail.cs)
        if lang == "cs":
            self.health_ring.setToolTip(overview.ring_detail.cs)

        running_str = overview.metric_values["running"]
        error_str = overview.metric_values["errors"]
        self.session_counts = (
            (
                int(running_str) if running_str.isdigit() else None,
                int(error_str) if error_str.isdigit() else None,
            )
            if snap.daemon and snap.sync_status == "fresh" and snap.forward_status == "fresh"
            else (None, None)
        )

        sync_summary, forward_summary, dashboard_forward_summary = format_session_list_summaries(
            snap, overview, classify, czech_plural=_czech_plural, demo=bool(self.demo)
        )
        set_localized_text(self.sync_summary, sync_summary.en, czech=sync_summary.cs)
        set_localized_text(self.forward_summary, forward_summary.en, czech=forward_summary.cs)
        if hasattr(self, "dashboard_forward_summary"):
            set_localized_text(
                self.dashboard_forward_summary,
                dashboard_forward_summary.en,
                czech=dashboard_forward_summary.cs,
            )

        tables = [
            ("sync", "sync", snap.sync, self.sync_table),
            ("forward", "forward", snap.forward, self.forward_table),
            ("dashboard", "sync", snap.sync[:5], self.dashboard_table),
        ]
        if hasattr(self, "dashboard_forward_table"):
            tables.append(
                ("dashboard-forward", "forward", snap.forward[:5], self.dashboard_forward_table)
            )
        for key, kind, sessions, table in tables:
            dashboard = key != kind
            signature = tuple(
                (
                    s.get("identifier"),
                    s.get("name"),
                    s.get("paused"),
                    s.get("status"),
                    s.get("lastError"),
                    conflict_count(s) if kind == "sync" else s.get("openConnections"),
                    problem_count(s) if kind == "sync" else 0,
                    endpoint_text(s.get("alpha" if kind == "sync" else "source"), kind),
                    endpoint_text(s.get("beta" if kind == "sync" else "destination"), kind),
                    s.get("identifier") in self.favorites[kind],
                    # The Sync filter caches exact server membership, which
                    # can change even when endpoint display strings do not.
                    tuple(sorted(session_servers(s, kind))) if key == "sync" else (),
                )
                for s in sessions
            )
            if signature != self._table_signatures.get(key):
                self.fill_table(table, sessions, kind, dashboard=dashboard)
                self._table_signatures[key] = signature
                if not dashboard:
                    self.filter_table(kind)
            if not dashboard:
                self.refresh_session_empty_state(kind)
        page = self.pages.currentIndex()
        if page in (1, 2):
            self.refresh_detail("sync" if page == 1 else "forward")
        self.update_endpoint_sessions(snap)
        self.update_server_groups()
        footer_text = format_footer_status(snap, demo=bool(self.demo))
        set_localized_text(self.footer, footer_text.en, czech=footer_text.cs)
        return authoritative is True

    def update_daemon_action_controls(self: Any, snap: Snapshot) -> None:
        policy = compute_daemon_controls(
            snap, demo=bool(self.demo), pending_action=bool(self.pending_action)
        )
        self.start_button.setEnabled(policy.enable_start)
        if hasattr(self, "overview_recovery"):
            recovery = self.overview_recovery
            state = snap.daemon_state
            recovery.setVisible(
                not self.demo and state in ("stopped", "unconfigured", "unavailable")
            )
            if state == "unconfigured":
                set_localized_text(recovery, "Open Settings", czech="Otevřít nastavení")
            elif state == "unavailable" and not daemon_connection_failed(snap):
                set_localized_text(recovery, "Open Diagnostics", czech="Otevřít diagnostiku")
            else:
                set_localized_text(recovery, "Start Mutagen daemon")
            recovery.setEnabled(
                not self.demo and (
                    policy.enable_start
                    or state == "unconfigured"
                    or (state == "unavailable" and not daemon_connection_failed(snap))
                )
            )
        self.stop_button.setEnabled(policy.enable_stop)
        if hasattr(self, "daemon_action_hint"):
            set_localized_text(
                self.daemon_action_hint,
                policy.hint.en,
                czech=policy.hint.cs,
            )
        if hasattr(self, "daemon_diagnostics_button"):
            self.daemon_diagnostics_button.setVisible(
                policy.suggest_diagnostics
                or snap.daemon_state in ("stopped", "unavailable", "unconfigured")
            )

    def check_alerts(self: Any, snap: Snapshot) -> None:
        check_session_alerts(
            self,
            snap,
            classify_session=classify,
            quiet_hours=quiet_hours_active,
        )
