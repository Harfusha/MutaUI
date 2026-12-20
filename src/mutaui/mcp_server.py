"""Local stdio MCP server for exact-ID Mutagen session inspection and actions."""

from __future__ import annotations

import asyncio
import base64
import copy
import hashlib
import json
import re
import sqlite3
import sys
from dataclasses import replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.types import ClientCapabilities, ElicitationCapability
from pydantic import BaseModel

from mutaui import __version__ as APP_VERSION
from mutaui.adapters.cli_executor import MutagenCliExecutor
from mutaui.adapters.log_stream import FileTail
from mutaui.adapters.mutagen_client import (
    BULK_OPERATION_LIMIT,
    MutagenClient,
    MutagenError,
    Snapshot,
    classify,
    read_registration,
    session_preflight_fingerprint,
)
from mutaui.adapters.mutagen_snapshot import from_session_dict
from mutaui.adapters.private_files import exclusive_private_write, read_private_bytes
from mutaui.adapters.settings import (
    DEFAULT_SETTINGS,
    MAX_SETTINGS_BYTES,
    ConcurrentSettingsChange,
    SettingsValidationError,
    load_settings,
    settings_path,
    validate_settings,
    write_settings,
    write_settings_if_unchanged,
)
from mutaui.adapters.yaml_config import load_yaml_file
from mutaui.adapters.yaml_config_editor import (
    ConcurrentConfigChange,
    InvalidConfigForWrite,
    apply_yaml_edit,
    preview_yaml_text,
)
from mutaui.projects.native_project import (
    ProjectReferenceStore,
    ProjectStoreError,
    load_native_project,
    load_project_references,
)
from mutaui.projects.project_actions import (
    ProjectActionError,
    execute_project_action,
    plan_project_action,
    prepare_action_plan,
)
from mutaui.projects.project_editor import (
    ProjectEditError,
    apply_project_yaml_edit,
    preview_project_yaml_edit,
)
from mutaui.projects.project_execution import (
    ProjectExecutionError,
    pending_project_executions,
    recover_project_execution,
)
from mutaui.services.conflict_inspector import conflicts_for_snapshot
from mutaui.services.conflict_recovery_journal import inspect_recovery_journal
from mutaui.services.conflict_resolver import (
    MANUAL_RESOLUTION_DISABLED_REASON,
    MANUAL_RESOLUTION_ENABLED,
    ConflictResolutionError,
    ManualFlushOutcome,
    apply_manual_resolution,
    ensure_conflict_observer_isolation,
    manual_resolution_fingerprint,
    manual_resolution_winners,
    pending_manual_recovery_directories,
    prepare_manual_resolution,
    temporary_recovery_parent,
)
from mutaui.services.connection_profiles import (
    ConnectionProfileStore,
    ProfileStoreError,
    duplicate_profile,
    load_profile_store,
)
from mutaui.services.diff_integration import DiffIntegrationError, copy_local_conflict_for_diff
from mutaui.services.ignore_presets import (
    IgnorePresetError,
    IgnorePresetStore,
    apply_converted_rules,
    apply_preset_import,
    explain_ignore_path,
    load_ignore_presets,
    parse_ignore_file,
    preset_to_record,
    preview_preset_import,
)
from mutaui.services.insights import local_self_check, safe_diagnostic_report, session_log_report
from mutaui.services.monitoring import query_metrics_from_file, statistics_from_file
from mutaui.services.portable_bundle import (
    MAX_BUNDLE_BYTES,
    PortableBundleError,
    apply_profile_import,
    build_bundle,
    load_bundle,
    preview_profile_import,
    selected_preferences,
)
from mutaui.services.portable_import import PortableImportError, staged_portable_import
from mutaui.services.portable_projects import (
    apply_project_import,
    preview_project_import,
    project_reference_record,
)
from mutaui.services.remote_inspector import (
    ParamikoRemoteInspector,
    RemoteInspectionError,
    RemoteInspectionRequest,
)
from mutaui.services.replacement import MutagenReplacementBackend, append_replacement_audit
from mutaui.services.replacement_journal import pending_replacements, recover_replacement
from mutaui.services.session_doctor import (
    SessionDoctorContext,
    diagnose_sessions,
    get_diagnostic_remedy,
)
from mutaui.services.ssh_profiles import parse_ssh_config, resolve_ssh_options, test_ssh_connection

_ACTIONS: dict[str, frozenset[str]] = {
    "sync": frozenset({"pause", "resume", "flush", "reset", "terminate"}),
    "forward": frozenset({"pause", "resume", "terminate"}),
}
_DESTRUCTIVE_ACTIONS = frozenset({"reset", "terminate"})


class _ActionConsent(BaseModel):
    approve: bool


class _DestructiveActionConsent(BaseModel):
    approve: bool
    typed_confirmation: str


class _ApproveChange(BaseModel):
    approve: bool


class _DaemonConsent(BaseModel):
    approve: bool
    typed_confirmation: str = ""


class _CreateConsent(BaseModel):
    approve: bool
    typed_confirmation: str = ""


class _BulkConsent(BaseModel):
    approve: bool
    typed_confirmation: str = ""


class _ProjectConsent(BaseModel):
    approve: bool
    approve_shell: bool = False
    typed_confirmation: str = ""


class _RecoveryConsent(BaseModel):
    approve: bool
    typed_confirmation: str


def _read_settings_revision() -> tuple[dict[str, Any], tuple[str, ...], str | None]:
    path = settings_path()
    raw = read_private_bytes(path, limit=MAX_SETTINGS_BYTES)
    loaded = load_settings(path)
    verified = read_private_bytes(path, limit=MAX_SETTINGS_BYTES)
    if raw != verified:
        raise ConcurrentSettingsChange("Settings changed while being read; reload before continuing.")
    digest = hashlib.sha256(raw).hexdigest() if raw is not None else None
    return loaded.values, loaded.warnings, digest


def _collect_diagnostics(mutagen: MutagenClient, language: str) -> dict[str, Any]:
    snapshot = Snapshot(binary=mutagen.binary)
    snapshot.registration, _ = read_registration(mutagen.binary)
    observed: dict[str, datetime | None] = {"sync": None, "forward": None}
    typed_sessions = []
    statuses: dict[str, Literal["fresh", "incomplete", "unavailable"]] = {}
    rejected: dict[str, int] = {}

    for kind in ("sync", "forward"):
        try:
            result = mutagen.list_sessions_checked(kind)
        except MutagenError:
            statuses[kind] = "unavailable"
            setattr(snapshot, f"{kind}_error", "Native list command unavailable.")
            continue
        measured_at = datetime.now(UTC)
        observed[kind] = measured_at
        rows = result.sessions
        setattr(snapshot, kind, rows)
        statuses[kind] = "incomplete" if result.incomplete else "fresh"
        setattr(snapshot, f"{kind}_status", statuses[kind])
        rejected[kind] = result.rejected_count
        setattr(snapshot, f"{kind}_observed_at", measured_at)
        if result.incomplete:
            setattr(snapshot, f"{kind}_incomplete_count", result.rejected_count)
            setattr(snapshot, f"{kind}_error", "Native list contained rejected entries.")
        for row in rows:
            typed_sessions.append(from_session_dict(kind, row, measured_at=measured_at))

    snapshot.daemon = any(value in {"fresh", "incomplete"} for value in statuses.values())
    snapshot.daemon_state = "running" if snapshot.daemon else "unavailable"
    snapshot.sessions_stale = any(
        statuses.get(kind) != "fresh" for kind in ("sync", "forward")
    )
    for kind in ("sync", "forward"):
        if statuses.get(kind) == "unavailable":
            setattr(snapshot, f"{kind}_status", "unavailable")
    try:
        snapshot.version = mutagen.get_version()
    except MutagenError:
        snapshot.version_status = "unavailable"

    try:
        _settings, warnings, _revision = _read_settings_revision()
    except (OSError, ConcurrentSettingsChange):
        warnings = ("Settings could not be read consistently.",)
    context = SessionDoctorContext(
        cli_available=bool(mutagen.binary),
        daemon_running=True if snapshot.daemon else None,
        sync_observed_at=observed["sync"],
        forward_observed_at=observed["forward"],
        sessions=tuple(typed_sessions),
        version=snapshot.version or None,
        sessions_stale=snapshot.sessions_stale,
    )
    doctor = diagnose_sessions(context)
    issues: list[dict[str, Any]] = []
    for issue in doctor.issues:
        remedy = get_diagnostic_remedy(issue.code, language)
        issues.append(
            {
                "code": issue.code,
                "severity": issue.severity,
                "certainty": issue.certainty,
                "session_identifier": issue.session_identifier,
                "title": remedy.title,
                "explanation": remedy.explanation,
                "next_steps": list(remedy.remedy_steps),
                "article_url": remedy.article_url,
            }
        )
    safe_summary = safe_diagnostic_report(
            snapshot,
            application_version=APP_VERSION,
            qt_version="not loaded by the MCP process",
            problem_codes=tuple(issue["code"] for issue in issues),
        )
    if not any(value in {"fresh", "incomplete"} for value in statuses.values()):
        safe_summary["daemon_running"] = None
    app_path = Path(sys.executable) if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[2] / "app.py"
    self_check = local_self_check(
        app_path=app_path,
        settings_path=settings_path(),
        history_path=settings_path().parent / "metrics.sqlite3",
        qt_version="",
        mutagen_version=snapshot.version,
    )
    return {
        "safe_summary": safe_summary,
        "local_self_check": self_check,
        "authoritative": doctor.authoritative,
        "generated_at": doctor.generated_at.isoformat(),
        "issue_count": doctor.issue_count,
        "issues": issues,
        "collection": {"status": statuses, "rejected_entries": rejected},
        "settings_warnings": list(warnings),
        "notes": [
            "CPU/RAM sampling and live GUI health history are not collected by this separate MCP process."
        ],
    }


def _session_summary(session: dict[str, Any], kind: str) -> dict[str, Any]:
    identifier = session.get("identifier")
    if not isinstance(identifier, str):
        identifier = ""
    name = session.get("name")
    state, status = classify(session, kind)
    native_status = session.get("status")
    return {
        "kind": kind,
        "identifier": identifier,
        "name": name if isinstance(name, str) else "",
        "state": state,
        "status": native_status if isinstance(native_status, (str, int, float)) else status,
        "paused": session.get("paused") is True,
    }


def create_server(client: MutagenClient | None = None) -> MCPServer:
    """Build tools around one Mutagen client; server transport remains local stdio."""
    if client is None:
        config = load_settings(settings_path()).values
        mutagen = MutagenClient(str(config.get("binary", "")))
    else:
        mutagen = client
    server = MCPServer("MutaUI", version=APP_VERSION)
    creation_lock = asyncio.Lock()

    @server.tool()
    def list_sessions(
        kind: Literal["sync", "forward"], limit: int = 200, offset: int = 0
    ) -> dict[str, Any]:
        """List a bounded page of native sessions with exact IDs and concise status."""
        limit = max(1, min(int(limit), 500))
        offset = max(0, min(int(offset), 10000))
        sessions = [
            _session_summary(session, kind)
            for session in mutagen.list_sessions(kind)
        ]
        return {
            "sessions": sessions[offset : offset + limit],
            "total": len(sessions),
            "offset": offset,
            "limit": limit,
        }

    @server.tool()
    async def get_session_details(
        kind: Literal["sync", "forward"], identifier: str, ctx: Context
    ) -> dict[str, Any]:
        """Return one exact fresh native session snapshot after approval; includes private endpoints and paths."""
        if not identifier or identifier != identifier.strip() or identifier.startswith("-"):
            return {"status": "rejected", "message": "Provide one exact native session identifier."}
        required = ClientCapabilities(elicitation=ElicitationCapability())
        if not ctx.session.check_client_capability(required):
            return {"status": "rejected", "message": "This MCP client cannot request user approval."}
        try:
            listing = await asyncio.to_thread(mutagen.list_sessions_checked, kind)
        except MutagenError as exc:
            return {"status": "unavailable", "message": str(exc)[:1000]}
        if listing.incomplete:
            return {
                "status": "incomplete",
                "message": "Native session list contains rejected entries; refresh before inspection.",
                "rejected_entries": listing.rejected_count,
            }
        rows = [row for row in listing.sessions if row.get("identifier") == identifier]
        if len(rows) != 1:
            return {"status": "not_found" if not rows else "ambiguous", "message": "Exact native session ID was not unique."}
        prompt = (
            f"Read full native details for exact {kind} session {identifier!r}? "
            "The response may include endpoint addresses, usernames, local paths, labels, and configuration."
        )
        answer = await ctx.elicit(prompt, schema=_ActionConsent)
        if answer.action != "accept" or not answer.data.approve:
            return {"status": "cancelled", "message": "User declined detailed session inspection."}
        try:
            encoded = json.dumps(rows[0], ensure_ascii=False, separators=(",", ":"))
        except (TypeError, ValueError) as exc:
            return {"status": "unavailable", "message": f"Native session data is not JSON serializable: {type(exc).__name__}."}
        if len(encoded.encode("utf-8")) > 256 * 1024:
            return {"status": "rejected", "message": "Native session details exceed the 256 KiB response limit."}
        return {
            "status": "ok",
            "kind": kind,
            "identifier": identifier,
            "sensitive_data_included": True,
            "session": json.loads(encoded),
        }

    @server.tool()
    async def get_resource_history(
        ctx: Context,
        hours: float = 1,
        max_points: int = 120,
    ) -> dict[str, Any]:
        """Read approved, bounded CPU/RAM and Mutagen process metrics persisted by the GUI."""
        if isinstance(hours, bool) or not (1 / 60) <= float(hours) <= 48 or type(max_points) is not int or not 10 <= max_points <= 1000:
            return {"status": "rejected", "message": "Use hours in [1/60, 48] and max_points in [10, 1000]."}
        history_path = settings_path().parent / "metrics.sqlite3"
        if not history_path.exists():
            return {"status": "empty", "message": "No persisted monitoring history exists yet.", "points": [], "summary": None}
        if history_path.is_symlink() or not history_path.is_file():
            return {"status": "unavailable", "message": "History path is not a regular local file."}
        required = ClientCapabilities(elicitation=ElicitationCapability())
        if not ctx.session.check_client_capability(required):
            return {"status": "rejected", "message": "This MCP client cannot request user approval."}
        answer = await ctx.elicit(
            f"Read up to {hours:g} hours of locally stored CPU, RAM, and Mutagen process metrics? Data is read-only and capped at {max_points} chart points.",
            schema=_ActionConsent,
        )
        if answer.action != "accept" or not answer.data.approve:
            return {"status": "cancelled", "message": "User declined resource history access."}
        try:
            points, summary = await asyncio.gather(
                asyncio.to_thread(query_metrics_from_file, history_path, hours, max_points),
                asyncio.to_thread(statistics_from_file, history_path, hours),
            )
        except (OSError, sqlite3.Error, TypeError, ValueError) as exc:
            return {"status": "unavailable", "message": str(exc)[:1000]}
        return {
            "status": "ok",
            "hours": min(float(hours), 48),
            "points": points,
            "returned_points": len(points),
            "summary": summary,
            "source": "persisted MutaUI monitoring samples; not a live process query",
        }

    @server.tool()
    async def get_diagnostics(language: Literal["en", "cs"] = "en") -> dict[str, Any]:
        """Collect fresh native findings, offline remedies, and local self-check results."""
        report = await asyncio.to_thread(_collect_diagnostics, mutagen, language)
        sessions = report["safe_summary"]["sessions"]
        report["safe_summary"]["sessions"] = sessions[:300]
        report["safe_summary"]["sessions_truncated"] = len(sessions) > 300
        report["safe_summary"]["sessions_total"] = len(sessions)
        report["issues_truncated"] = len(report["issues"]) > 300
        report["issues"] = report["issues"][:300]
        return report

    @server.tool()
    def get_app_settings() -> dict[str, Any]:
        """Read current-schema MutaUI preferences and their on-disk revision."""
        values, warnings, revision = _read_settings_revision()
        return {"settings": values, "warnings": list(warnings), "revision": revision}

    @server.tool()
    def list_connection_profiles() -> dict[str, Any]:
        """List validated MutaUI connection profiles, redacting URL passwords."""
        path = settings_path().with_name("connection-profiles.json")
        loaded = load_profile_store(path)
        if not loaded.valid:
            return {"status": "unavailable", "warnings": list(loaded.warnings)}
        def redact(value: str) -> str:
            return re.sub(r"(://[^:/@\s]+):[^@/\s]+@", r"\1:[redacted]@", value)

        rows = []
        for item in loaded.profiles[:1000]:
            rows.append({
                "id": item.id,
                "name": item.name,
                "kind": item.kind,
                "endpoint_a": redact(item.endpoint_a),
                "endpoint_b": redact(item.endpoint_b),
                "tags": list(item.tags),
                "favorite": item.favorite,
                "defaults": dict(item.defaults),
            })
        return {"status": "ok", "profiles": rows, "total": len(loaded.profiles)}

    @server.tool()
    async def manage_connection_profile(
        action: Literal["create", "update", "delete", "duplicate"],
        ctx: Context,
        identifier: str = "",
        name: str = "",
        kind: Literal["sync", "forward"] | None = None,
        endpoint_a: str = "",
        endpoint_b: str = "",
        tags: list[str] | None = None,
        favorite: bool | None = None,
        defaults: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create, update, duplicate, or delete one local connection profile."""
        path = settings_path().with_name("connection-profiles.json")
        try:
            store = ConnectionProfileStore(path)
        except (OSError, ProfileStoreError) as exc:
            return {"status": "unavailable", "message": str(exc)[:1000]}
        current = next((item for item in store.profiles if item.id == identifier), None) if identifier else None
        if action != "create" and current is None:
            return {"status": "stale", "message": "Exact profile ID is missing."}
        if action in {"update", "delete", "duplicate"} and (not identifier or identifier != identifier.strip()):
            return {"status": "rejected", "message": "Provide one exact profile ID."}
        target_name = name.strip() or (current.name if current else "")
        target_kind = kind or (current.kind if current else "sync")
        target_favorite = favorite if favorite is not None else (current.favorite if current else False)
        if action in {"create", "duplicate"} and not target_name:
            return {"status": "rejected", "message": "Profile name is required."}
        details = f"Action: {action}; exact profile ID: {identifier or '(new)'}; name: {target_name!r}; kind: {target_kind}; tags: {tags if tags is not None else (list(current.tags) if current else [])}; favorite: {target_favorite}; defaults: {defaults if defaults is not None else (dict(current.defaults) if current else {})}."
        if action in {"create", "update"}:
            details += f" Endpoints: {endpoint_a or (current.endpoint_a if current else '')!r}, {endpoint_b or (current.endpoint_b if current else '')!r}."
        required = ClientCapabilities(elicitation=ElicitationCapability())
        if not ctx.session.check_client_capability(required):
            return {"status": "rejected", "message": "This MCP client cannot request user approval."}
        phrase = f"DELETE PROFILE {identifier}" if action == "delete" else ""
        prompt = "Approve this local profile change? " + details
        if phrase:
            prompt += f" Type {phrase!r}."
        answer = (
            await ctx.elicit(prompt, schema=_DestructiveActionConsent)
            if phrase else await ctx.elicit(prompt, schema=_ActionConsent)
        )
        if answer.action != "accept" or not answer.data.approve:
            return {"status": "cancelled", "message": "User declined profile change."}
        if phrase and getattr(answer.data, "typed_confirmation", None) != phrase:
            return {"status": "cancelled", "message": "Typed profile confirmation did not match."}
        try:
            if action == "create":
                item = store.create(name, endpoint_a, endpoint_b, kind=target_kind, tags=tuple(tags or ()), favorite=target_favorite, defaults=defaults)
                result_id = item.id
            elif current is None:
                return {"status": "rejected", "message": "Profile not found."}
            elif action == "update":
                item = replace(
                    current,
                    name=target_name,
                    kind=target_kind,
                    endpoint_a=endpoint_a or current.endpoint_a,
                    endpoint_b=endpoint_b or current.endpoint_b,
                    tags=tuple(tags) if tags is not None else current.tags,
                    favorite=target_favorite,
                    defaults=defaults if defaults is not None else dict(current.defaults),
                )
                store.update(item)
                result_id = identifier
            elif action == "duplicate":
                item = duplicate_profile(current, name=target_name)
                store.add(item)
                result_id = item.id
            else:
                store.delete(identifier)
                result_id = identifier
        except (OSError, ProfileStoreError, KeyError, TypeError, ValueError) as exc:
            return {"status": "failed_or_stale", "message": str(exc)[:1200]}
        return {"status": "saved", "action": action, "profile_id": result_id}

    @server.tool()
    def list_ignore_presets() -> dict[str, Any]:
        """List validated reusable ignore presets."""
        path = settings_path().with_name("ignore-presets.json")
        loaded = load_ignore_presets(path)
        if not loaded.valid:
            return {"status": "unavailable", "warnings": list(loaded.warnings)}
        return {
            "status": "ok",
            "presets": [
                {"id": item.id, "name": item.name, "description": item.description, "patterns": list(item.patterns)}
                for item in loaded.presets[:1000]
            ],
            "total": len(loaded.presets),
        }

    @server.tool()
    async def manage_ignore_preset(
        action: Literal["create", "update", "delete"],
        ctx: Context,
        identifier: str = "",
        name: str = "",
        description: str | None = None,
        patterns: list[str] | None = None,
    ) -> dict[str, Any]:
        """Create, update, or delete one reusable ignore preset."""
        path = settings_path().with_name("ignore-presets.json")
        try:
            store = IgnorePresetStore(path)
        except (OSError, IgnorePresetError) as exc:
            return {"status": "unavailable", "message": str(exc)[:1000]}
        current = next((item for item in store.presets if item.id == identifier), None) if identifier else None
        if action != "create" and current is None:
            return {"status": "stale", "message": "Exact ignore preset ID is missing."}
        if action != "create" and (not identifier or identifier != identifier.strip()):
            return {"status": "rejected", "message": "Provide one exact ignore preset ID."}
        proposed_name = name.strip() or (current.name if current else "")
        proposed_patterns = patterns if patterns is not None else (list(current.patterns) if current else [])
        if action != "delete" and (not proposed_name or not proposed_patterns):
            return {"status": "rejected", "message": "Preset name and at least one pattern are required."}
        if len(proposed_patterns) > 256 or any(not isinstance(value, str) or len(value) > 4096 for value in proposed_patterns) or sum(len(value) + 1 for value in proposed_patterns) > 8000:
            return {"status": "rejected", "message": "Preset patterns exceed bounded input limits."}
        phrase = f"DELETE PRESET {identifier}" if action == "delete" else ""
        proposed_description = description if description is not None else (current.description if current else "")
        prompt = f"Approve ignore preset {action}? Exact ID: {identifier or '(new)'}; name: {proposed_name!r}; description: {proposed_description!r}; patterns ({len(proposed_patterns)}):\n" + "\n".join(proposed_patterns)
        if phrase:
            prompt += f"\nType {phrase!r}."
        required = ClientCapabilities(elicitation=ElicitationCapability())
        if not ctx.session.check_client_capability(required):
            return {"status": "rejected", "message": "This MCP client cannot request user approval."}
        answer = (
            await ctx.elicit(prompt, schema=_DestructiveActionConsent)
            if phrase else await ctx.elicit(prompt, schema=_ActionConsent)
        )
        if answer.action != "accept" or not answer.data.approve:
            return {"status": "cancelled", "message": "User declined ignore preset change."}
        if phrase and getattr(answer.data, "typed_confirmation", None) != phrase:
            return {"status": "cancelled", "message": "Typed preset confirmation did not match."}
        try:
            if action == "create":
                item = store.create(name, tuple(proposed_patterns), proposed_description)
                result_id = item.id
            elif action == "update":
                store.update(identifier, name=proposed_name, patterns=tuple(proposed_patterns), description=proposed_description)
                result_id = identifier
            else:
                store.delete(identifier)
                result_id = identifier
        except (OSError, IgnorePresetError, KeyError, TypeError, ValueError) as exc:
            return {"status": "failed_or_stale", "message": str(exc)[:1200]}
        return {"status": "saved", "action": action, "preset_id": result_id}

    @server.tool()
    def preview_ignore_conversion(
        source_text: str,
        source_format: Literal["gitignore", "dockerignore"],
    ) -> dict[str, Any]:
        """Preview the verified subset of Git/Docker ignore syntax accepted by Mutagen."""
        if not isinstance(source_text, str):
            return {"status": "rejected", "message": "Ignore source must be at most 64 KiB of UTF-8 text."}
        try:
            if len(source_text.encode("utf-8")) > 64 * 1024:
                return {"status": "rejected", "message": "Ignore source must be at most 64 KiB of UTF-8 text."}
            preview = parse_ignore_file(source_text, source_format=source_format)
        except (IgnorePresetError, UnicodeError, ValueError) as exc:
            return {"status": "rejected", "message": str(exc)[:1000]}
        return {
            "status": "preview",
            "source_format": preview.source_format,
            "warnings": list(preview.warnings),
            "rules": [
                {
                    "line": rule.line,
                    "source": rule.raw,
                    "pattern": rule.pattern,
                    "supported": rule.supported,
                    "reason": rule.reason,
                    "overrides": list(rule.overrides),
                }
                for rule in preview.rules[:2000]
            ],
            "rules_total": len(preview.rules),
        }

    @server.tool()
    def explain_ignore_match(
        path: str,
        global_rules: list[str] | None = None,
        project_rules: list[str] | None = None,
        session_rules: list[str] | None = None,
    ) -> dict[str, Any]:
        """Explain ordered ignore-rule matching for one sync-root-relative path; result is approximate."""
        groups = [global_rules or [], project_rules or [], session_rules or []]
        all_rules = [rule for group in groups for rule in group]
        if (
            len(path) > 4096
            or len(all_rules) > 1024
            or any(not isinstance(rule, str) or len(rule) > 1024 for rule in all_rules)
        ):
            return {"status": "rejected", "message": "Path or ignore rules exceed MCP safety limits."}
        try:
            explanation = explain_ignore_path(
                path,
                global_rules=tuple(global_rules or ()),
                project_rules=tuple(project_rules or ()),
                session_rules=tuple(session_rules or ()),
            )
        except (IgnorePresetError, TypeError, ValueError) as exc:
            return {"status": "rejected", "message": str(exc)[:1000]}
        return {
            "status": "explained",
            "path": explanation.path,
            "ignored": explanation.ignored,
            "matched_rule": explanation.matched_rule,
            "scope": explanation.scope,
            "matched_rule_index": explanation.matched_rule_index,
            "rule_count": explanation.rule_count,
            "note": explanation.note,
        }

    @server.tool()
    async def save_converted_ignore_preset(
        source_text: str,
        source_format: Literal["gitignore", "dockerignore"],
        selected_lines: list[int],
        name: str,
        ctx: Context,
        description: str = "",
    ) -> dict[str, Any]:
        """Convert selected supported source lines into one approved reusable ignore preset."""
        if not isinstance(source_text, str):
            return {"status": "rejected", "message": "Ignore source must be at most 64 KiB of UTF-8 text."}
        if len(selected_lines) > 2000 or any(type(line) is not int or line < 1 for line in selected_lines):
            return {"status": "rejected", "message": "Selected line numbers must be positive integers within limits."}
        try:
            if len(source_text.encode("utf-8")) > 64 * 1024:
                return {"status": "rejected", "message": "Ignore source must be at most 64 KiB of UTF-8 text."}
            preview = parse_ignore_file(source_text, source_format=source_format)
            patterns = apply_converted_rules(preview, set(selected_lines))
            store = IgnorePresetStore(settings_path().with_name("ignore-presets.json"))
        except (IgnorePresetError, OSError, UnicodeError, ValueError) as exc:
            return {"status": "rejected", "message": str(exc)[:1000]}
        clean_name = name.strip()
        if not clean_name or not patterns:
            return {"status": "rejected", "message": "Preset name and at least one supported selected rule are required."}
        if len(patterns) > 256 or sum(len(value) + 1 for value in patterns) > 8000:
            return {"status": "rejected", "message": "Converted preset exceeds the stored ignore-preset limits."}
        required = ClientCapabilities(elicitation=ElicitationCapability())
        if not ctx.session.check_client_capability(required):
            return {"status": "rejected", "message": "This MCP client cannot request user approval."}
        prompt = (
            f"Create ignore preset {clean_name!r} from {source_format} rules? "
            f"Selected supported rules ({len(patterns)}):\\n" + "\\n".join(patterns)
        )
        answer = await ctx.elicit(prompt, schema=_ActionConsent)
        if answer.action != "accept" or not answer.data.approve:
            return {"status": "cancelled", "message": "User declined converted ignore preset."}
        try:
            preset = store.create(clean_name, patterns, description[:2000])
        except (IgnorePresetError, OSError, ValueError) as exc:
            return {"status": "failed", "message": str(exc)[:1000]}
        return {
            "status": "saved",
            "preset": {"id": preset.id, "name": preset.name, "patterns": list(preset.patterns)},
            "warnings": list(preview.warnings),
            "message": "Preset saved. Apply its patterns through session creation or native YAML editing.",
        }

    @server.tool()
    async def export_portable_bundle(
        destination: str,
        ctx: Context,
        include_local_paths: bool = False,
    ) -> dict[str, Any]:
        """Export validated MutaUI preferences and profiles to a new private JSON file."""
        requested = Path(destination).expanduser()
        if not requested.is_absolute() or requested.suffix.casefold() != ".json":
            return {"status": "rejected", "message": "Choose an absolute .json destination path."}
        try:
            parent = requested.parent.resolve(strict=True)
            if not parent.is_dir():
                return {"status": "rejected", "message": "Destination directory does not exist."}
            target = parent / requested.name
            if target.is_symlink() or target.exists():
                return {"status": "rejected", "message": "Export refuses to replace an existing file."}
        except OSError as exc:
            return {"status": "unavailable", "message": str(exc)[:800]}
        settings_file = settings_path()
        profile_path = settings_file.with_name("connection-profiles.json")
        ignore_path = settings_file.with_name("ignore-presets.json")
        project_path = settings_file.with_name("mutagen-projects.json")
        source_paths = (settings_file, profile_path, ignore_path, project_path)
        try:
            source_bytes = tuple(
                read_private_bytes(path, limit=16 * 1024 * 1024) for path in source_paths
            )
            settings, settings_warnings, _revision = _read_settings_revision()
            profiles = load_profile_store(profile_path)
            ignores = load_ignore_presets(ignore_path)
            projects = load_project_references(project_path)
            if settings_warnings or not profiles.valid or not ignores.valid or not projects.valid:
                return {
                    "status": "rejected",
                    "message": "Local MutaUI data is incomplete or invalid; nothing was exported.",
                    "warnings": [*settings_warnings, *profiles.warnings, *ignores.warnings, *projects.warnings][:40],
                }
            source_check = tuple(
                read_private_bytes(path, limit=16 * 1024 * 1024) for path in source_paths
            )
            if source_bytes != source_check:
                return {"status": "stale", "message": "Local data changed during export preview."}
            bundle = build_bundle(
                profiles.profiles,
                settings,
                app_version=APP_VERSION,
                include_local_paths=include_local_paths,
                ignore_presets=[preset_to_record(item) for item in ignores.presets],
                project_references=[project_reference_record(item) for item in projects.references],
            )
            if not bundle.valid:
                return {"status": "rejected", "warnings": list(bundle.warnings)}
        except (OSError, PortableBundleError, ValueError) as exc:
            return {"status": "unavailable", "message": str(exc)[:1200]}
        required = ClientCapabilities(elicitation=ElicitationCapability())
        if not ctx.session.check_client_capability(required):
            return {"status": "rejected", "message": "This MCP client cannot request user approval."}
        checksum = hashlib.sha256(bundle.text.encode("utf-8")).hexdigest()
        bundle_checksum = str(json.loads(bundle.text)["checksum"])
        phrase = f"EXPORT WITH PATHS {bundle_checksum[:12]}" if include_local_paths else ""
        prompt = (
            f"Export MutaUI portable data to new file {target}? Local path inclusion: {include_local_paths}. "
            f"The bundle excludes credential fields. Warnings: {list(bundle.warnings)}."
        )
        if phrase:
            prompt += f" Type {phrase!r}."
        answer = (
            await ctx.elicit(prompt, schema=_RecoveryConsent)
            if phrase else await ctx.elicit(prompt, schema=_ActionConsent)
        )
        if answer.action != "accept" or not answer.data.approve:
            return {"status": "cancelled", "message": "User declined portable export."}
        if phrase and getattr(answer.data, "typed_confirmation", None) != phrase:
            return {"status": "cancelled", "message": "Typed path disclosure confirmation did not match."}
        try:
            final_sources = tuple(
                read_private_bytes(path, limit=16 * 1024 * 1024) for path in source_paths
            )
            if final_sources != source_bytes:
                return {"status": "stale", "message": "Local data changed while approval was pending; review export again."}
            exclusive_private_write(target, bundle.text.encode("utf-8"))
        except OSError as exc:
            return {"status": "failed", "message": str(exc)[:1200]}
        return {
            "status": "exported",
            "path": str(target),
            "sha256": checksum,
            "bundle_checksum": bundle_checksum,
            "machine_paths_included": include_local_paths,
            "warnings": list(bundle.warnings),
        }

    @server.tool()
    async def inspect_portable_bundle(path: str, ctx: Context) -> dict[str, Any]:
        """Validate one exact portable bundle and return bounded import choices."""
        candidate = Path(path).expanduser()
        if not candidate.is_absolute() or len(path) > 4096:
            return {"status": "rejected", "message": "Bundle path must be absolute."}
        required = ClientCapabilities(elicitation=ElicitationCapability())
        if not ctx.session.check_client_capability(required):
            return {"status": "rejected", "message": "This MCP client cannot request user approval."}
        try:
            raw = read_private_bytes(candidate, limit=MAX_BUNDLE_BYTES)
        except OSError as exc:
            return {"status": "unavailable", "message": str(exc)[:1000]}
        if raw is None:
            return {"status": "not_found", "message": "Portable bundle does not exist."}
        bundle = load_bundle(raw)
        if not bundle.valid:
            return {"status": "invalid", "warnings": list(bundle.warnings)}
        answer = await ctx.elicit(
            f"Inspect this portable bundle? It contains local settings metadata and may include machine paths: {candidate.resolve()}.",
            schema=_ActionConsent,
        )
        if answer.action != "accept" or not answer.data.approve:
            return {"status": "cancelled", "message": "User declined bundle inspection."}
        settings_file = settings_path()
        profiles = load_profile_store(settings_file.with_name("connection-profiles.json"))
        ignores = load_ignore_presets(settings_file.with_name("ignore-presets.json"))
        projects = load_project_references(settings_file.with_name("mutagen-projects.json"))
        if not profiles.valid or not ignores.valid or not projects.valid:
            return {
                "status": "unavailable",
                "message": "Local stores are invalid; import preview cannot be prepared.",
                "warnings": [*profiles.warnings, *ignores.warnings, *projects.warnings][:40],
            }
        try:
            profile_rows = preview_profile_import(bundle, profiles.profiles)
            ignore_rows = preview_preset_import(bundle.data["items"]["ignore_presets"], ignores.presets)
            project_rows = preview_project_import(bundle.data["items"]["project_references"], projects.references)
        except (OSError, ValueError, TypeError) as exc:
            return {"status": "invalid", "message": str(exc)[:1200]}
        total_rows = len(profile_rows) + len(ignore_rows) + len(project_rows)
        if total_rows > 100:
            return {"status": "requires_smaller_bundle", "records": total_rows, "limit": 100}
        return {
            "status": "ok",
            "checksum": bundle.data["checksum"],
            "machine_paths_included": bundle.data["machine_paths_included"],
            "warnings": list(bundle.warnings),
            "profiles": [
                {"id": row.profile.id, "name": row.profile.name, "kind": row.profile.kind, "action": row.action, "reason": row.reason}
                for row in profile_rows
            ],
            "ignore_presets": [
                {"id": row.preset.id, "name": row.preset.name, "pattern_count": len(row.preset.patterns), "action": row.action, "reason": row.reason}
                for row in ignore_rows
            ],
            "project_references": [
                {"id": row.reference.id, "name": row.reference.name, "path": row.reference.path, "action": row.action, "reason": row.reason}
                for row in project_rows
            ],
            "preferences": bundle.data["items"]["preferences"],
        }

    @server.tool()
    async def import_portable_bundle(
        path: str,
        checksum: str,
        ctx: Context,
        profile_choices: dict[str, str],
        ignore_choices: dict[str, str],
        project_choices: dict[str, str],
        preference_keys: list[str],
        project_paths: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Apply explicitly selected portable records through staged MutaUI stores."""
        candidate = Path(path).expanduser()
        if not candidate.is_absolute() or len(path) > 4096:
            return {"status": "rejected", "message": "Bundle path must be absolute."}
        try:
            raw = read_private_bytes(candidate, limit=MAX_BUNDLE_BYTES)
        except OSError as exc:
            return {"status": "unavailable", "message": str(exc)[:1000]}
        if raw is None:
            return {"status": "not_found", "message": "Portable bundle does not exist."}
        raw_digest = hashlib.sha256(raw).hexdigest()
        bundle = load_bundle(raw)
        if not bundle.valid or bundle.data.get("checksum") != checksum:
            return {"status": "stale_or_invalid", "warnings": list(bundle.warnings), "message": "Bundle checksum differs from the reviewed preview."}
        settings_file = settings_path()
        profile_path = settings_file.with_name("connection-profiles.json")
        ignore_path = settings_file.with_name("ignore-presets.json")
        project_path = settings_file.with_name("mutagen-projects.json")
        current_profiles = load_profile_store(profile_path)
        current_ignores = load_ignore_presets(ignore_path)
        current_projects = load_project_references(project_path)
        current_settings = load_settings(settings_file)
        if not current_profiles.valid or not current_ignores.valid or not current_projects.valid or current_settings.warnings:
            return {"status": "unavailable", "message": "Local MutaUI stores are invalid; import stopped."}
        try:
            profile_preview = preview_profile_import(bundle, current_profiles.profiles)
            ignore_preview = preview_preset_import(bundle.data["items"]["ignore_presets"], current_ignores.presets)
            project_preview = preview_project_import(bundle.data["items"]["project_references"], current_projects.references, project_paths or {})
        except (OSError, ValueError, TypeError) as exc:
            return {"status": "invalid", "message": str(exc)[:1200]}
        rows = [*profile_preview, *ignore_preview, *project_preview]
        if len(rows) > 100:
            return {"status": "rejected", "message": "More than 100 records; use a smaller portable bundle."}
        expected_profile_ids = {row.profile.id for row in profile_preview}
        expected_ignore_ids = {row.preset.id for row in ignore_preview}
        expected_project_ids = {row.reference.id for row in project_preview}
        if set(profile_choices) != expected_profile_ids or set(ignore_choices) != expected_ignore_ids or set(project_choices) != expected_project_ids:
            return {"status": "rejected", "message": "Provide one explicit create/merge/skip choice for every imported record."}
        preferences = set(preference_keys)
        incoming_preferences = bundle.data["items"]["preferences"]
        if preferences - set(incoming_preferences):
            return {"status": "rejected", "message": "Selected preferences are absent from this bundle."}
        if any(value not in {"create", "merge", "skip"} for value in [*profile_choices.values(), *ignore_choices.values(), *project_choices.values()]):
            return {"status": "rejected", "message": "Import choice must be create, merge, or skip."}
        for preview, choices in (
            ([(row.profile.id, row.action) for row in profile_preview], profile_choices),
            ([(row.preset.id, row.action) for row in ignore_preview], ignore_choices),
            ([(row.reference.id, row.action) for row in project_preview], project_choices),
        ):
            for item_id, action in preview:
                choice = choices[item_id]
                if choice == "merge" and action != "conflict":
                    return {"status": "rejected", "message": f"Merge is not valid for {item_id}."}
                if choice in {"create", "merge"} and action == "unavailable":
                    return {"status": "rejected", "message": f"Choose a local project path before importing {item_id}."}
        changed = bool(preferences) or any(value != "skip" for value in [*profile_choices.values(), *ignore_choices.values(), *project_choices.values()])
        if not changed:
            return {"status": "no_changes", "message": "All records are skipped; no files changed."}
        preview_rows = {
            "profiles": [{"id": row.profile.id, "name": row.profile.name, "choice": profile_choices[row.profile.id]} for row in profile_preview],
            "ignore_presets": [{"id": row.preset.id, "name": row.preset.name, "choice": ignore_choices[row.preset.id]} for row in ignore_preview],
            "project_references": [{"id": row.reference.id, "name": row.reference.name, "path": row.reference.path, "choice": project_choices[row.reference.id]} for row in project_preview],
            "preferences": {key: incoming_preferences[key] for key in sorted(preferences)},
        }
        prompt = "Apply these selected portable changes? " + json.dumps(preview_rows, ensure_ascii=False)
        if len(prompt) > 14000:
            return {"status": "rejected", "message": "Import review exceeds the approval display limit."}
        phrase = f"IMPORT BUNDLE {checksum[:12]}"
        prompt += f" Machine-specific paths included: {bundle.data['machine_paths_included']}. Import may partially apply if the process or filesystem fails. Type {phrase!r}."
        required = ClientCapabilities(elicitation=ElicitationCapability())
        if not ctx.session.check_client_capability(required):
            return {"status": "rejected", "message": "This MCP client cannot request user approval."}
        answer = await ctx.elicit(prompt, schema=_RecoveryConsent)
        if answer.action != "accept" or not answer.data.approve:
            return {"status": "cancelled", "message": "User declined portable import."}
        if answer.data.typed_confirmation != phrase:
            return {"status": "cancelled", "message": "Typed bundle confirmation did not match."}
        try:
            current_raw = read_private_bytes(candidate, limit=MAX_BUNDLE_BYTES)
            if current_raw is None or hashlib.sha256(current_raw).hexdigest() != raw_digest:
                return {"status": "stale", "message": "Bundle changed while approval was pending; inspect it again."}
            outcomes: tuple[str, ...] = ()
            project_outcomes: tuple[str, ...] = ()
            selected = preferences
            with staged_portable_import(settings_file) as stage:
                staged_profile_path = stage / profile_path.name
                staged_ignore_path = stage / ignore_path.name
                staged_project_path = stage / project_path.name
                fresh_profiles = load_profile_store(staged_profile_path)
                fresh_ignores = load_ignore_presets(staged_ignore_path)
                fresh_projects = load_project_references(staged_project_path)
                if not fresh_profiles.valid or list(fresh_profiles.profiles) != list(current_profiles.profiles):
                    raise PortableBundleError("Local connection profiles changed after preview; inspect again.")
                if not fresh_ignores.valid or list(fresh_ignores.presets) != list(current_ignores.presets):
                    raise PortableBundleError("Local ignore presets changed after preview; inspect again.")
                if not fresh_projects.valid or fresh_projects.references != current_projects.references:
                    raise PortableBundleError("Project references changed after preview; inspect again.")
                staged_profiles = ConnectionProfileStore(staged_profile_path)
                staged_ignores = IgnorePresetStore(staged_ignore_path)
                staged_settings = stage / settings_file.name
                if selected:
                    fresh_settings = load_settings(staged_settings)
                    if fresh_settings.warnings:
                        raise PortableBundleError("Local settings changed or became invalid after preview.")
                    merged_settings = selected_preferences(fresh_settings.values, incoming_preferences, selected)
                if any(value != "skip" for value in ignore_choices.values()):
                    apply_preset_import(staged_ignores, bundle.data["items"]["ignore_presets"], ignore_choices)
                outcomes = apply_profile_import(staged_profiles, bundle, profile_choices)
                project_outcomes = apply_project_import(
                    ProjectReferenceStore(staged_project_path),
                    bundle.data["items"]["project_references"],
                    project_choices,
                    project_paths or {},
                )
                if selected:
                    write_settings(staged_settings, merged_settings)
        except PortableImportError as exc:
            return {"status": "partially_applied" if exc.partially_applied else "failed", "message": str(exc)[:1200], "recovery": "Inspect local data files before retrying."}
        except (OSError, PortableBundleError, ValueError, TypeError, KeyError) as exc:
            return {"status": "failed_or_stale", "message": str(exc)[:1200]}
        return {
            "status": "imported",
            "profile_outcomes": list(outcomes),
            "ignore_preset_choices": dict(ignore_choices),
            "project_outcomes": list(project_outcomes),
            "preferences_updated": sorted(preferences),
            "restart_required_for_preferences": bool(preferences),
        }

    @server.tool()
    def get_event_history(limit: int = 200, include_messages: bool = False) -> dict[str, Any]:
        """Read bounded local MutaUI event history; message text is opt-in."""
        history_path = settings_path().parent / "metrics.sqlite3"
        if not history_path.exists():
            return {"status": "empty", "events": [], "event_count": 0}
        if history_path.is_symlink() or not history_path.is_file():
            return {"status": "unavailable", "message": "History path is not a regular local file."}
        limit = max(1, min(int(limit), 500))
        try:
            with sqlite3.connect(history_path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2) as db:
                db.execute("PRAGMA query_only=ON")
                rows = db.execute(
                    "SELECT ts, severity, message FROM events ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
                total_count = int(db.execute("SELECT COUNT(*) FROM events").fetchone()[0])
        except sqlite3.Error as exc:
            return {"status": "unavailable", "message": str(exc)[:1200]}
        events = [
            (float(ts), str(severity), str(message)[:4000])
            for ts, severity, message in reversed(rows)
        ]
        report = session_log_report(events, [], include_event_messages=include_messages)
        report["returned_event_count"] = report["event_count"]
        report["event_count"] = total_count
        report["event_count_capped"] = total_count > limit
        return {"status": "ok", **report}

    @server.tool()
    async def read_log_file(
        path: str, ctx: Context, max_bytes: int = 65536, max_lines: int = 500
    ) -> dict[str, Any]:
        """Read one explicitly approved, bounded snapshot from a local text log."""
        if not isinstance(path, str) or not path.strip() or len(path) > 4096:
            return {"status": "rejected", "message": "Provide one exact local log path."}
        candidate = Path(path).expanduser()
        if not candidate.is_absolute():
            return {"status": "rejected", "message": "Log path must be absolute."}
        try:
            if candidate.is_symlink():
                return {"status": "rejected", "message": "Symbolic-link log paths are not read."}
            resolved = candidate.resolve(strict=True)
            if not resolved.is_file() or resolved.suffix.casefold() not in {".log", ".txt"}:
                return {"status": "rejected", "message": "Choose a regular .log or .txt file."}
        except OSError as exc:
            return {"status": "unavailable", "message": str(exc)[:800]}
        byte_limit = max(4096, min(int(max_bytes), 256 * 1024))
        line_limit = max(1, min(int(max_lines), 1000))
        required = ClientCapabilities(elicitation=ElicitationCapability())
        if not ctx.session.check_client_capability(required):
            return {"status": "rejected", "message": "This MCP client cannot request user approval."}
        answer = await ctx.elicit(
            f"Read up to {byte_limit} bytes from this local log file? Exact path: {resolved}",
            schema=_ActionConsent,
        )
        if answer.action != "accept" or not answer.data.approve:
            return {"status": "cancelled", "message": "User declined local log access."}
        tail = FileTail(resolved, max_chunk=byte_limit, annotate_gaps=True)
        lines = await asyncio.to_thread(tail.poll)
        return {
            "status": "ok",
            "path": str(resolved),
            "lines": lines[-line_limit:],
            "returned_lines": min(len(lines), line_limit),
            "truncated_lines": len(lines) > line_limit,
            "skipped_bytes": tail.last_skipped_bytes,
            "notes": ["Read-only bounded snapshot; call again for a fresh snapshot."],
        }

    @server.tool()
    def get_recovery_status() -> dict[str, Any]:
        """Inspect pending replacement, project-action, and conflict recovery evidence."""
        replacement_root = settings_path().with_name("replacement-journal")
        try:
            replacements = pending_replacements(replacement_root)
            replacement_rows = [
                {
                    "session_identifier": item.session_identifier,
                    "kind": item.kind,
                    "phase": item.phase,
                    "operation_phase": item.operation_phase,
                    "outcome_uncertain": item.outcome_uncertain,
                    "error": item.error[:1200],
                }
                for item in replacements[:200]
            ]
        except OSError as exc:
            replacement_rows = []
            replacement_error = str(exc)[:1200]
        else:
            replacement_error = ""
        loaded = load_project_references(settings_path().with_name("mutagen-projects.json"))
        project_rows = []
        project_errors = list(loaded.warnings)
        if loaded.valid:
            for item in loaded.references[:200]:
                try:
                    pending = pending_project_executions(Path(item.path))
                except OSError as exc:
                    project_errors.append(f"{item.id}: {str(exc)[:500]}")
                    continue
                if pending:
                    project_rows.append({"id": item.id, "name": item.name, "path": item.path, "pending": [str(path) for path in pending[:20]]})
        try:
            manual_pending = pending_manual_recovery_directories()
            manual_rows = [
                {
                    "directory": str(item.directory),
                    "session_identifier": item.session_identifier,
                    "relative_path": item.relative_path,
                    "winner": item.winner,
                }
                for item in manual_pending[:200]
            ]
            manual_truncated = len(manual_pending) > 200
            manual_error = ""
        except OSError as exc:
            manual_rows = []
            manual_truncated = False
            manual_error = str(exc)[:1200]
        return {
            "replacement_records": replacement_rows,
            "replacement_records_truncated": len(replacements) > 200 if not replacement_error else False,
            "replacement_error": replacement_error,
            "project_recovery": project_rows,
            "project_recovery_truncated": len(loaded.references) > 200,
            "project_errors": project_errors[:100],
            "manual_conflict_recovery": manual_rows,
            "manual_conflict_recovery_truncated": manual_truncated,
            "manual_conflict_recovery_error": manual_error,
        }

    @server.tool()
    async def inspect_conflict_recovery(ctx: Context) -> dict[str, Any]:
        """Read exact paths from the local conflict recovery journal; performs no recovery."""
        required = ClientCapabilities(elicitation=ElicitationCapability())
        if not ctx.session.check_client_capability(required):
            return {"status": "rejected", "message": "This MCP client cannot request user approval."}
        root = settings_path().with_name("conflict-recovery")
        answer = await ctx.elicit(
            f"Read local conflict-recovery records, including absolute file paths, from {root}? This is read-only; automatic replay remains unavailable.",
            schema=_ActionConsent,
        )
        if answer.action != "accept" or not answer.data.approve:
            return {"status": "cancelled", "message": "User declined recovery journal inspection."}
        try:
            inspection = await asyncio.to_thread(inspect_recovery_journal, root)
        except (OSError, ValueError, RuntimeError) as exc:
            return {"status": "unavailable", "message": str(exc)[:1200]}
        records = [
            {"record_id": name, **record}
            for name, record in list(inspection.records.items())[:100]
        ]
        return {
            "status": "ok",
            "journal": str(root),
            "records": records,
            "records_truncated": len(inspection.records) > 100,
            "issues": [{"name": item.name, "message": item.message} for item in inspection.issues[:100]],
            "pending": list(inspection.pending[:100]),
            "pending_truncated": len(inspection.pending) > 100,
            "automatic_recovery_available": False,
        }

    @server.tool()
    async def recover_project_action(project_reference_id: str, ctx: Context) -> dict[str, Any]:
        """Reconcile one registered project's interrupted lock receipt; never reruns hooks."""
        loaded = load_project_references(settings_path().with_name("mutagen-projects.json"))
        if not loaded.valid:
            return {"status": "rejected", "message": "Project references are invalid; inspect them first."}
        matches = [item for item in loaded.references if item.id == project_reference_id]
        if len(matches) != 1:
            return {"status": "stale", "message": "Exact project reference ID is missing or ambiguous."}
        project = matches[0]
        source = Path(project.path)
        try:
            pending = await asyncio.to_thread(pending_project_executions, source)
        except (OSError, ProjectExecutionError) as exc:
            return {"status": "blocked", "message": str(exc)[:1200]}
        if not pending:
            return {"status": "no_pending_recovery", "project_reference_id": project.id}
        if len(pending) > 100:
            return {"status": "blocked", "message": "More than 100 pending receipts; review them in MutaUI before recovery."}
        receipt_fingerprints: list[tuple[str, str]] = []
        receipt_rows: list[dict[str, str]] = []
        try:
            for receipt_path in pending:
                payload = read_private_bytes(receipt_path, limit=8192)
                if payload is None:
                    raise ProjectExecutionError("Interrupted project receipt disappeared.")
                value = json.loads(payload)
                if not isinstance(value, dict):
                    raise ProjectExecutionError("Interrupted project receipt is invalid.")
                receipt_fingerprints.append((str(receipt_path), hashlib.sha256(payload).hexdigest()))
                receipt_rows.append({
                    "receipt": receipt_path.name,
                    "action": str(value.get("action", "unknown"))[:64],
                    "phase": str(value.get("phase", "unknown"))[:64],
                    "initial_identifier": str(value.get("initial_identifier") or "(none)")[:128],
                })
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            return {"status": "blocked", "message": f"Project recovery receipt needs review: {str(exc)[:1000]}"}
        required = ClientCapabilities(elicitation=ElicitationCapability())
        if not ctx.session.check_client_capability(required):
            return {"status": "rejected", "message": "This MCP client cannot request user approval."}
        phrase = f"RECOVER PROJECT {project.id}"
        prompt = (
            f"Reconcile these interrupted project action receipt(s) for {project.name!r}? "
            f"Exact project file: {source}. Receipts: {json.dumps(receipt_rows, ensure_ascii=False)}. "
            f"This updates only the native project lock, removes reviewed private receipts, and runs no hooks. Type {phrase!r}."
        )
        answer = await ctx.elicit(prompt, schema=_RecoveryConsent)
        if answer.action != "accept" or not answer.data.approve:
            return {"status": "cancelled", "message": "User declined project recovery."}
        if answer.data.typed_confirmation != phrase:
            return {"status": "cancelled", "message": "Typed project confirmation did not match."}
        fresh = load_project_references(settings_path().with_name("mutagen-projects.json"))
        fresh_matches = [item for item in fresh.references if item.id == project.id] if fresh.valid else []
        if len(fresh_matches) != 1 or fresh_matches[0] != project:
            return {"status": "stale", "message": "Project reference changed while approval was pending; review again."}
        try:
            fresh_pending = await asyncio.to_thread(pending_project_executions, source)
            fresh_fingerprints = []
            for receipt_path in fresh_pending:
                payload = read_private_bytes(receipt_path, limit=8192)
                if payload is None:
                    raise ProjectExecutionError("Interrupted project receipt disappeared.")
                fresh_fingerprints.append((str(receipt_path), hashlib.sha256(payload).hexdigest()))
        except (OSError, ProjectExecutionError) as exc:
            return {"status": "blocked", "message": str(exc)[:1200]}
        if fresh_pending != pending or fresh_fingerprints != receipt_fingerprints:
            return {"status": "stale", "message": "Project recovery records changed while approval was pending; review again."}
        try:
            recovered = await asyncio.to_thread(recover_project_execution, source, consent=True)
        except (OSError, ProjectExecutionError, ValueError) as exc:
            return {"status": "blocked_or_uncertain", "project_reference_id": project.id, "message": str(exc)[:1200]}
        return {
            "status": "recovered",
            "project_reference_id": project.id,
            "reconciled_receipts": recovered,
            "hooks_executed": False,
        }

    @server.tool()
    async def recover_interrupted_replacement(identifier: str, ctx: Context) -> dict[str, Any]:
        """Review and reconcile one exact pending replacement journal record."""
        required = ClientCapabilities(elicitation=ElicitationCapability())
        if not ctx.session.check_client_capability(required):
            return {"status": "rejected", "message": "This MCP client cannot request user approval."}
        if not identifier or identifier != identifier.strip() or identifier.startswith("-"):
            return {"status": "rejected", "message": "Provide one exact original session ID."}
        journal_root = settings_path().with_name("replacement-journal")
        try:
            matches = [item for item in pending_replacements(journal_root) if item.session_identifier == identifier]
        except OSError as exc:
            return {"status": "unavailable", "message": str(exc)[:1200]}
        if len(matches) != 1:
            return {"status": "not_found", "message": "No unique pending recovery record exists for this exact ID."}
        record = matches[0]
        client = MutagenClient(mutagen.binary, action_planner=mutagen.action_planner)
        backend = MutagenReplacementBackend(client, record.kind)
        try:
            old_exists = await asyncio.to_thread(backend.session_exists, identifier)
            new_exists = bool(
                record.new_identifier
                and await asyncio.to_thread(backend.session_exists, record.new_identifier)
            )
            restored_exists = bool(
                record.restored_identifier
                and await asyncio.to_thread(backend.session_exists, record.restored_identifier)
            )
            if old_exists:
                unsafe = (
                    record.operation_phase == "terminating" and record.outcome_uncertain
                ) or new_exists or restored_exists or (
                    await asyncio.to_thread(backend.current_fingerprint, identifier)
                    != record.source_sha256
                )
                if unsafe:
                    return {
                        "status": "manual_review_required",
                        "message": "Native state changed or is ambiguous; MCP will not reconcile it automatically.",
                        "native_state": {"original": old_exists, "replacement": new_exists, "restored": restored_exists},
                    }
                recovery_mode = "original_session_unchanged"
            elif new_exists and record.new_identifier is not None:
                if not await asyncio.to_thread(backend.verify, record.new_identifier, record.new_configuration):
                    return {"status": "manual_review_required", "message": "Known replacement does not match reviewed configuration."}
                recovery_mode = "verify_known_replacement"
            elif restored_exists and record.restored_identifier is not None:
                if not await asyncio.to_thread(backend.verify, record.restored_identifier, record.old_configuration):
                    return {"status": "manual_review_required", "message": "Known restored session does not match original configuration."}
                recovery_mode = "verify_known_restore"
            elif record.operation_phase in {"terminating", "cleaning"} or (
                record.phase == "failed"
                and record.operation_phase == "creating"
                and not record.outcome_uncertain
            ):
                recovery_mode = "restore_original_configuration"
            else:
                return {
                    "status": "manual_review_required",
                    "message": "Create outcome is unknown; inspect native sessions. Recovery will not create a duplicate.",
                }
        except (MutagenError, OSError, ValueError) as exc:
            return {"status": "unavailable", "message": str(exc)[:1200]}

        exact_command = " ".join(record.old_create_arguments)
        prompt = (
            f"Recover exact replacement for {identifier!r}? Mode: {recovery_mode}. "
            f"Current native IDs: original={old_exists}, replacement={new_exists}, restored={restored_exists}. "
            f"If journal state permits, recovery may recreate the original configuration with: {exact_command}. "
            "Recovery verifies exact IDs/configuration, may resume the recovered session, updates local provenance/preferences, and appends a local audit. "
            "If fresh state differs, it stops without guessing."
        )
        phrase = f"RECOVER {identifier}"
        answer = await ctx.elicit(prompt + f" Type {phrase!r} to continue.", schema=_RecoveryConsent)
        if answer.action != "accept" or not answer.data.approve or answer.data.typed_confirmation != phrase:
            return {"status": "cancelled", "message": "Recovery was not explicitly confirmed for the exact ID."}
        try:
            receipt = await asyncio.to_thread(
                recover_replacement,
                journal_root,
                identifier,
                backend,
                consent=True,
                reviewed_record=record,
                audit=lambda event: append_replacement_audit(
                    settings_path().with_name("session-replacement-audit.jsonl"), event
                ),
            )
        except (OSError, ValueError, MutagenError) as exc:
            return {"status": "failed_or_uncertain", "message": str(exc)[:1600]}
        try:
            still_pending = any(
                item.session_identifier == identifier for item in pending_replacements(journal_root)
            )
        except OSError:
            still_pending = True
        uncertain = receipt.recovery_uncertain or still_pending
        return {
            "status": "uncertain" if uncertain else "recovered" if receipt.verified or receipt.new_session_identifier or receipt.restored_session_identifier else "no_change_needed",
            "recovery_mode": recovery_mode,
            "original_identifier": receipt.previous_session_identifier,
            "new_identifier": receipt.new_session_identifier,
            "restored_identifier": receipt.restored_session_identifier,
            "verified": receipt.verified,
            "recovery_uncertain": uncertain,
            "message": receipt.error or (
                "Original session remained intact; journal was safely closed."
                if not receipt.verified
                and not receipt.new_session_identifier
                and not receipt.restored_session_identifier
                else "Recovery transaction completed and no pending journal record remains."
            ),
        }

    @server.tool()
    def list_projects(limit: int = 200, offset: int = 0) -> dict[str, Any]:
        """List registered local project references, without opening project actions."""
        loaded = load_project_references(settings_path().with_name("mutagen-projects.json"))
        if not loaded.valid:
            return {"status": "invalid", "warnings": list(loaded.warnings)}
        limit = max(1, min(int(limit), 200))
        offset = max(0, min(int(offset), 1000))
        projects = [
            {"id": item.id, "name": item.name, "path": item.path, "created_at": item.created_at}
            for item in loaded.references
        ]
        return {
            "status": "ok",
            "projects": projects[offset : offset + limit],
            "total": len(projects),
            "offset": offset,
            "limit": limit,
        }

    @server.tool()
    async def add_project_reference(path: str, name: str | None, ctx: Context) -> dict[str, Any]:
        """Add one validated native project file to MutaUI's local project list."""
        required = ClientCapabilities(elicitation=ElicitationCapability())
        if not ctx.session.check_client_capability(required):
            return {"status": "rejected", "message": "This MCP client cannot request user approval."}
        source = Path(path).expanduser().absolute()
        if source.name.casefold() not in {"mutagen.yml", "mutagen.yaml"}:
            return {"status": "rejected", "message": "Project path must name mutagen.yml or mutagen.yaml."}
        snapshot = load_native_project(source)
        if not snapshot.valid:
            return {"status": "rejected", "message": snapshot.error[:1200]}
        try:
            store = ProjectReferenceStore(settings_path().with_name("mutagen-projects.json"))
        except ProjectStoreError as exc:
            return {"status": "rejected", "message": str(exc)[:1200]}
        display_name = (name or source.parent.name or source.stem).strip()[:120]
        answer = await ctx.elicit(
            f"Add this validated Mutagen project to MutaUI? Name: {display_name!r}. Exact file: {source}.",
            schema=_ApproveChange,
        )
        if answer.action != "accept" or not answer.data.approve:
            return {"status": "cancelled", "message": "User declined adding the project reference."}
        try:
            reference = await asyncio.to_thread(store.add, source, display_name)
        except (ProjectStoreError, OSError, ValueError) as exc:
            return {"status": "failed_or_stale", "message": str(exc)[:1200]}
        return {"status": "saved", "id": reference.id, "name": reference.name, "path": reference.path}

    @server.tool()
    async def remove_project_reference(identifier: str, ctx: Context) -> dict[str, Any]:
        """Remove one exact project reference without deleting its project file."""
        required = ClientCapabilities(elicitation=ElicitationCapability())
        if not ctx.session.check_client_capability(required):
            return {"status": "rejected", "message": "This MCP client cannot request user approval."}
        try:
            store = ProjectReferenceStore(settings_path().with_name("mutagen-projects.json"))
        except ProjectStoreError as exc:
            return {"status": "rejected", "message": str(exc)[:1200]}
        selected = [item for item in store.references if item.id == identifier]
        if len(selected) != 1:
            return {"status": "not_found", "message": "Refresh project references and choose one exact ID."}
        reference = selected[0]
        answer = await ctx.elicit(
            f"Remove MutaUI project reference {reference.name!r}, ID {reference.id!r}? Project file stays untouched: {reference.path}.",
            schema=_ApproveChange,
        )
        if answer.action != "accept" or not answer.data.approve:
            return {"status": "cancelled", "message": "User declined removing the project reference."}
        try:
            await asyncio.to_thread(store.remove, identifier)
        except (ProjectStoreError, KeyError, OSError, ValueError) as exc:
            return {"status": "failed_or_stale", "message": str(exc)[:1200]}
        return {"status": "removed", "id": identifier, "project_file_deleted": False}

    @server.tool()
    async def control_project(
        path: str,
        action: Literal["list", "start", "pause", "resume", "flush", "reset", "terminate", "run"],
        ctx: Context,
        command_name: str | None = None,
    ) -> dict[str, Any]:
        """List or execute one exact native project action with hook and command consent."""
        source = Path(path).expanduser().absolute()
        if source.name.casefold() not in {"mutagen.yml", "mutagen.yaml"}:
            return {"status": "rejected", "message": "Project path must name mutagen.yml or mutagen.yaml."}
        try:
            snapshot = await asyncio.to_thread(load_native_project, source)
            plan = await asyncio.to_thread(plan_project_action, snapshot, action, command_name)
        except (ProjectActionError, OSError, ValueError) as exc:
            return {"status": "rejected", "message": str(exc)[:1200]}
        executor = MutagenCliExecutor(mutagen)
        if plan.read_only:
            try:
                receipt = await asyncio.to_thread(execute_project_action, plan, executor)
            except Exception as exc:
                return {"status": "failed", "message": str(exc)[:1200]}
            return {
                "status": "listed",
                "path": str(source),
                "output": receipt.action_result.stdout[:12000],
                "truncated": len(receipt.action_result.stdout) > 12000,
            }
        required = ClientCapabilities(elicitation=ElicitationCapability())
        if not ctx.session.check_client_capability(required):
            return {"status": "rejected", "message": "This MCP client cannot request user approval."}
        try:
            action_plan = await asyncio.to_thread(prepare_action_plan, plan, mutagen.action_planner)
        except (ProjectActionError, OSError, ValueError) as exc:
            return {"status": "rejected", "message": str(exc)[:1200]}
        preview_lines = [f"Project: {source}", f"Exact target: {action_plan.target_ids[0]}", f"Command: {' '.join(plan.argv)}"]
        if plan.command_text:
            preview_lines.append(f"Shell command text:\n{plan.command_text}")
        for hook_name, hook_commands in plan.hooks:
            preview_lines.append(f"Hook {hook_name}:\n" + "\n".join(hook_commands))
        preview = "\n\n".join(preview_lines)
        if len(preview) > 12000:
            mutagen.action_planner.cancel(action_plan.plan_id)
            return {"status": "rejected", "message": "Full project action preview exceeds 12000 characters."}
        prompt = f"Allow native project action {action!r}? Review exact scope and commands below.\n\n{preview}"
        if action_plan.typed_confirmation:
            prompt += f"\n\nType {action_plan.typed_confirmation!r} to continue."
        if plan.shell_consent_required:
            prompt += "\n\nThis action can execute project shell hooks/commands; approve_shell must also be true."
        answer = await ctx.elicit(prompt, schema=_ProjectConsent)
        if answer.action != "accept" or not answer.data.approve:
            mutagen.action_planner.cancel(action_plan.plan_id)
            return {"status": "cancelled", "message": "User declined the project action."}
        if plan.shell_consent_required and not answer.data.approve_shell:
            mutagen.action_planner.cancel(action_plan.plan_id)
            return {"status": "cancelled", "message": "User did not approve project shell execution."}
        try:
            consented = mutagen.consent_action_plan(
                action_plan,
                consent=True,
                typed_confirmation=answer.data.typed_confirmation if action_plan.typed_confirmation else None,
                backup_choice=action_plan.backup_choice,
            )
            receipt = await asyncio.to_thread(
                execute_project_action,
                plan,
                executor,
                consent=True,
                shell_consent=answer.data.approve_shell,
                audit_path=settings_path().with_name("mutagen-project-actions.jsonl"),
                action_planner=mutagen.action_planner,
                action_plan=consented,
            )
        except (ProjectActionError, MutagenError, OSError, ValueError) as exc:
            return {"status": "failed_or_uncertain", "message": str(exc)[:1600]}
        return {
            "status": "verified" if receipt.verified else "executed_unverified",
            "action": action,
            "path": str(source),
            "native_output": receipt.action_result.stdout[:4000],
            "postcheck_error": receipt.postcheck_error[:1200],
            "audit_path": str(settings_path().with_name("mutagen-project-actions.jsonl")),
        }

    @server.tool()
    def list_ssh_profiles(path: str | None = None) -> dict[str, Any]:
        """Read bounded OpenSSH aliases and their simple local directives."""
        config_path = Path(path).expanduser() if path else Path.home() / ".ssh" / "config"
        loaded = parse_ssh_config(config_path)
        profiles = [
            {
                "alias": profile.alias,
                "directives": {
                    key: list(values) for key, values in profile.directives.items()
                },
                "unsupported_directives": list(profile.unsupported),
            }
            for profile in loaded.profiles[:200]
        ]
        return {
            "valid": loaded.valid,
            "sha256": loaded.sha256,
            "profiles": profiles,
            "total": len(loaded.profiles),
            "truncated": len(loaded.profiles) > 200,
            "warnings": list(loaded.warnings)[:100],
        }

    @server.tool()
    async def resolve_ssh_profile(alias: str, ctx: Context) -> dict[str, Any]:
        """Resolve effective OpenSSH options after approval for possible Match exec."""
        required = ClientCapabilities(elicitation=ElicitationCapability())
        if not ctx.session.check_client_capability(required):
            return {"status": "rejected", "message": "This MCP client cannot request user approval."}
        answer = await ctx.elicit(
            f"Resolve OpenSSH options for exact alias {alias!r}? OpenSSH may run configured Match exec commands.",
            schema=_ApproveChange,
        )
        if answer.action != "accept" or not answer.data.approve:
            return {"status": "cancelled", "message": "User declined OpenSSH option resolution."}
        result = await asyncio.to_thread(resolve_ssh_options, alias, allow_match_exec=True)
        safe_keys = {
            "hostname", "user", "port", "identityfile", "identitiesonly", "proxyjump",
            "proxycommand", "userknownhostsfile", "stricthostkeychecking",
            "preferredauthentications", "connecttimeout", "addressfamily",
            "canonicalizehostname", "serveraliveinterval", "serveralivecountmax",
            "compression", "forwardagent", "forwardx11", "requesttty",
        }
        options = {
            key: list(value)[:16] if isinstance(value, tuple) else value[:4096]
            for key, value in result.options.items()
            if key in safe_keys
        }
        return {"status": "resolved" if result.success else "failed", "message": result.message, "options": options}

    @server.tool()
    async def test_ssh_profile(alias: str, ctx: Context) -> dict[str, Any]:
        """Run an approved non-interactive SSH test with strict host-key checking."""
        required = ClientCapabilities(elicitation=ElicitationCapability())
        if not ctx.session.check_client_capability(required):
            return {"status": "rejected", "message": "This MCP client cannot request user approval."}
        answer = await ctx.elicit(
            f"Test SSH connection for exact alias {alias!r}? It runs remote command `true` with BatchMode and StrictHostKeyChecking=yes.",
            schema=_ApproveChange,
        )
        if answer.action != "accept" or not answer.data.approve:
            return {"status": "cancelled", "message": "User declined the SSH test."}
        result = await asyncio.to_thread(test_ssh_connection, alias)
        return {
            "status": "connected" if result.success else "failed",
            "message": result.message,
            "host_key_error": result.host_key_error,
        }

    @server.tool()
    def inspect_session_conflicts(identifier: str, limit: int = 100, offset: int = 0) -> dict[str, Any]:
        """Inspect bounded conflict metadata for one exact, freshly listed sync ID."""
        if not identifier or identifier != identifier.strip() or identifier.startswith("-"):
            return {"status": "rejected", "message": "Provide one exact native session identifier."}
        result = mutagen.list_sessions_checked("sync")
        if result.incomplete:
            return {
                "status": "incomplete",
                "message": "Native sync list contains rejected entries; refresh before inspection.",
                "rejected_entries": result.rejected_count,
            }
        selected = [item for item in result.sessions if item.get("identifier") == identifier]
        if len(selected) != 1:
            return {"status": "not_found" if not selected else "ambiguous", "message": "Exact sync ID was not unique."}
        snapshot = from_session_dict("sync", selected[0], measured_at=datetime.now(UTC))
        records = conflicts_for_snapshot(snapshot)
        limit = max(1, min(int(limit), 100))
        offset = max(0, min(int(offset), 10000))
        rows = [
            {
                "session_identifier": item.session_identifier,
                "session_name": item.session_name[:512],
                "relative_path": item.relative_path[:4096],
                "alpha_changes": [{"path": change.path[:4096], "kind": change.kind} for change in item.alpha_changes[:100]],
                "alpha_changes_total": len(item.alpha_changes),
                "alpha_changes_truncated": len(item.alpha_changes) > 100,
                "beta_changes": [{"path": change.path[:4096], "kind": change.kind} for change in item.beta_changes[:100]],
                "beta_changes_total": len(item.beta_changes),
                "beta_changes_truncated": len(item.beta_changes) > 100,
                "native_digest": item.native_digest,
                "staging_metadata": item.staging_metadata,
            }
            for item in records[offset : offset + limit]
        ]
        return {"status": "ok", "conflicts": rows, "total": len(records), "offset": offset, "limit": limit}

    @server.tool()
    async def inspect_remote_conflict(
        identifier: str,
        relative_path: str,
        side: Literal["alpha", "beta"],
        private_key_path: str,
        ctx: Context,
        max_bytes: int = 2 * 1024 * 1024,
    ) -> dict[str, Any]:
        """Read one exact SSH conflict file after approval, with strict known_hosts verification and local audit."""
        if not identifier or identifier != identifier.strip() or identifier.startswith("-"):
            return {"status": "rejected", "message": "Provide one exact native sync identifier."}
        if not isinstance(relative_path, str) or not relative_path or len(relative_path) > 4096:
            return {"status": "rejected", "message": "Provide one exact conflict-relative path."}
        if type(max_bytes) is not int or not (1 <= max_bytes <= 2 * 1024 * 1024):
            return {"status": "rejected", "message": "Remote content limit must be between 1 byte and 2 MiB."}
        key_path = Path(private_key_path).expanduser() if isinstance(private_key_path, str) else Path()
        if not key_path.is_absolute():
            return {"status": "rejected", "message": "Provide an absolute local SSH private-key path."}
        required = ClientCapabilities(elicitation=ElicitationCapability())
        if not ctx.session.check_client_capability(required):
            return {"status": "rejected", "message": "This MCP client cannot request user approval."}
        try:
            listing = await asyncio.to_thread(mutagen.list_sessions_checked, "sync")
        except MutagenError as exc:
            return {"status": "unavailable", "message": str(exc)[:1000]}
        if listing.incomplete:
            return {"status": "stale", "message": "Native sync list is incomplete; refresh before remote inspection."}
        selected = [row for row in listing.sessions if row.get("identifier") == identifier]
        if len(selected) != 1:
            return {"status": "not_found" if not selected else "ambiguous", "message": "Exact sync ID was not unique."}
        snapshot = from_session_dict("sync", selected[0], measured_at=datetime.now(UTC))
        conflicts = [item for item in conflicts_for_snapshot(snapshot) if item.relative_path == relative_path]
        if len(conflicts) != 1:
            return {"status": "not_found" if not conflicts else "ambiguous", "message": "Exact conflict path was not unique in the fresh snapshot."}
        endpoint = snapshot.alpha_or_source if side == "alpha" else snapshot.beta_or_destination
        if endpoint is None or endpoint.kind != "ssh" or not endpoint.host or not endpoint.user or not endpoint.path:
            return {"status": "unsupported", "message": "Selected conflict endpoint is not a complete SSH endpoint."}
        local_side = "beta" if side == "alpha" else "alpha"
        local_endpoint = snapshot.beta_or_destination if local_side == "beta" else snapshot.alpha_or_source
        known_hosts = Path.home() / ".ssh" / "known_hosts"
        audit_path = settings_path().with_name("mutagen-remote-inspection.jsonl")
        prompt = (
            f"Read remote conflict file {relative_path!r} from exact session {identifier!r}, side {side}, "
            f"host {endpoint.host!r}, user {endpoint.user!r}, root {endpoint.path!r}? "
            f"Use strict key verification from {str(known_hosts)!r}, private key {str(key_path)!r}, "
            f"return at most {max_bytes} bytes. Access is recorded in the local remote-inspection audit."
        )
        include_local_copy = bool(
            local_endpoint is not None
            and local_endpoint.kind == "local"
            and local_endpoint.path
        )
        if include_local_copy and local_endpoint is not None:
            prompt += (
                f" The same approval also reads the local counterpart under "
                f"{local_endpoint.path!r}, capped at {max_bytes} bytes, for agent-side comparison."
            )
        answer = await ctx.elicit(prompt, schema=_ActionConsent)
        if answer.action != "accept" or not answer.data.approve:
            return {"status": "cancelled", "message": "User declined remote conflict inspection."}
        request = RemoteInspectionRequest(
            hostname=endpoint.host,
            username=endpoint.user,
            endpoint_root=endpoint.path,
            relative_path=relative_path,
            known_hosts_path=known_hosts,
            private_key_path=key_path,
            port=endpoint.port or 22,
            max_bytes=max_bytes,
            audit_path=audit_path,
        )
        try:
            artifact = await asyncio.to_thread(ParamikoRemoteInspector().inspect, request, consent=True)
            try:
                content = artifact.local_path.read_bytes()
                result: dict[str, Any] = {
                    "status": "inspected",
                    "session_identifier": identifier,
                    "relative_path": relative_path,
                    "side": side,
                    "remote_path": artifact.remote_path,
                    "size_bytes": artifact.size_bytes,
                    "sha256": artifact.sha256,
                    "host_key_sha256": artifact.host_key_sha256,
                    "modified_time": artifact.modified_time,
                    "content_encoding": "utf-8" if artifact.is_text else "base64",
                    "content": content.decode("utf-8") if artifact.is_text else base64.b64encode(content).decode("ascii"),
                    "audit_path": str(audit_path),
                }
                if include_local_copy and local_endpoint is not None and local_endpoint.path:
                    try:
                        local_copy = await asyncio.to_thread(
                            copy_local_conflict_for_diff,
                            local_endpoint.path,
                            relative_path,
                            destination_directory=artifact.temporary_root,
                            max_bytes=max_bytes,
                        )
                        local_content = local_copy.path.read_bytes()
                        try:
                            local_text = local_content.decode("utf-8")
                            local_is_text = b"\x00" not in local_content
                        except UnicodeDecodeError:
                            local_text = ""
                            local_is_text = False
                        result["local_comparison"] = {
                            "status": "included",
                            "side": local_side,
                            "size_bytes": local_copy.size_bytes,
                            "sha256": local_copy.sha256,
                            "content_encoding": "utf-8" if local_is_text else "base64",
                            "content": local_text if local_is_text else base64.b64encode(local_content).decode("ascii"),
                        }
                    except (DiffIntegrationError, OSError, ValueError) as exc:
                        result["local_comparison"] = {
                            "status": "unavailable",
                            "side": local_side,
                            "message": str(exc)[:800],
                        }
                else:
                    result["local_comparison"] = {
                        "status": "unsupported",
                        "message": "Conflict comparison requires one local and one SSH endpoint.",
                    }
                return result
            finally:
                artifact.close()
        except (RemoteInspectionError, OSError, UnicodeError, ValueError) as exc:
            return {"status": "failed", "message": str(exc)[:1200], "audit_path": str(audit_path)}

    @server.tool()
    async def resolve_session_conflict(
        identifier: str,
        relative_path: str,
        winner: Literal["alpha", "beta"],
        ctx: Context,
    ) -> dict[str, Any]:
        """Resolve one fresh local/local conflict through MutaUI's backed-up resolver."""
        required = ClientCapabilities(elicitation=ElicitationCapability())
        if not ctx.session.check_client_capability(required):
            return {"status": "rejected", "message": "This MCP client cannot request user approval."}
        if not MANUAL_RESOLUTION_ENABLED:
            return {"status": "unsupported", "message": MANUAL_RESOLUTION_DISABLED_REASON}
        if not identifier or identifier != identifier.strip() or identifier.startswith("-"):
            return {"status": "rejected", "message": "Provide one exact native sync identifier."}
        try:
            listing = await asyncio.to_thread(mutagen.list_sessions_checked, "sync")
            if listing.incomplete:
                return {"status": "stale", "message": "Native sync list is incomplete; refresh before resolving."}
            selected = [row for row in listing.sessions if row.get("identifier") == identifier]
            if len(selected) != 1:
                return {"status": "not_found" if not selected else "ambiguous", "message": "Exact sync ID was not unique."}
            raw = selected[0]
            if raw.get("paused") is True:
                return {"status": "rejected", "message": "Resume the exact sync session before resolving its conflict."}
            labels = raw.get("labels", {})
            if not isinstance(labels, dict) or "io.mutagen.project" in labels:
                return {"status": "unsupported", "message": "Project-managed sessions cannot use manual conflict resolution."}
            snapshot = from_session_dict("sync", raw, measured_at=datetime.now(UTC))
            matches = [
                item for item in conflicts_for_snapshot(snapshot)
                if item.relative_path == relative_path
            ]
            if len(matches) != 1:
                return {"status": "stale", "message": "Conflict path is missing or ambiguous in the fresh native snapshot."}
            record = matches[0]
            allowed_winners = manual_resolution_winners(raw)
            if winner not in allowed_winners:
                return {
                    "status": "rejected",
                    "message": "Winner is not allowed by the persisted sync mode.",
                    "allowed_winners": list(allowed_winners),
                }
            alpha, beta = snapshot.alpha_or_source, snapshot.beta_or_destination
            if (
                alpha is None or beta is None
                or alpha.kind != "local" or beta.kind != "local"
                or not alpha.path or not beta.path
            ):
                return {"status": "unsupported", "message": "Manual resolution supports local/local endpoints only."}
            alpha_root, beta_root = Path(alpha.path), Path(beta.path)
            backup_parent = await asyncio.to_thread(temporary_recovery_parent, alpha.path, beta.path)
            fingerprint = await asyncio.to_thread(
                manual_resolution_fingerprint,
                record,
                alpha_root=alpha.path,
                beta_root=beta.path,
                native_digest=record.native_digest or "",
            )

            def ensure_scope(current_listing: Any) -> None:
                if current_listing.incomplete:
                    raise ConflictResolutionError("The current sync list is incomplete; refresh first.")
                current_snapshots = [
                    from_session_dict("sync", row, measured_at=datetime.now(UTC))
                    for row in current_listing.sessions
                ]
                selected_now = [item for item in current_snapshots if item.identity.identifier == identifier]
                if len(selected_now) != 1 or winner not in manual_resolution_winners(selected_now[0].native_config):
                    raise ConflictResolutionError("The selected session mode changed or no longer supports this winner.")
                ensure_conflict_observer_isolation(
                    current_snapshots,
                    identifier,
                    alpha_root / relative_path,
                    beta_root / relative_path,
                    backup_parent,
                    alpha_root,
                    beta_root,
                )

            ensure_scope(listing)
        except (ConflictResolutionError, MutagenError, OSError, ValueError) as exc:
            return {"status": "rejected", "message": str(exc)[:1600]}

        phrase = f"APPLY {identifier}"
        prompt = (
            f"Resolve {relative_path!r} for exact sync session {identifier!r}? Winner: {winner.upper()}. "
            f"ALPHA root: {alpha.path}; BETA root: {beta.path}. Temporary backups will be stored under {backup_parent}. "
            "MutaUI backs up both local files, briefly pauses this session, replaces the losing copy, resumes sync, "
            "requests a flush, and verifies convergence. Other Mutagen clients are not globally locked. "
            f"Type {phrase!r} to continue."
        )
        answer = await ctx.elicit(prompt, schema=_RecoveryConsent)
        if answer.action != "accept" or not answer.data.approve or answer.data.typed_confirmation != phrase:
            return {"status": "cancelled", "message": "Conflict resolution was not confirmed for the exact session ID."}

        try:
            fresh_listing = await asyncio.to_thread(mutagen.list_sessions_checked, "sync")
            ensure_scope(fresh_listing)
            plan = await asyncio.to_thread(
                prepare_manual_resolution,
                mutagen.action_planner,
                record,
                alpha_root=alpha.path,
                beta_root=beta.path,
                winner=winner,
                backup_parent=backup_parent,
                native_digest=record.native_digest or "",
                current_fingerprint=fingerprint,
                typed_confirmation=phrase,
            )
        except (ConflictResolutionError, MutagenError, OSError, ValueError) as exc:
            return {"status": "stale_or_rejected", "message": str(exc)[:1600]}

        session_pause_attempted = False
        resolution_client = MutagenClient(mutagen.binary)

        def current_digest(session_id: str, path: str) -> str | None:
            try:
                current_listing = mutagen.list_sessions_checked("sync")
                ensure_scope(current_listing)
                rows = [row for row in current_listing.sessions if row.get("identifier") == session_id]
                if len(rows) != 1:
                    return None
                current_snapshot = from_session_dict("sync", rows[0], measured_at=datetime.now(UTC))
                current_records = [item for item in conflicts_for_snapshot(current_snapshot) if item.relative_path == path]
                return current_records[0].native_digest if len(current_records) == 1 else None
            except Exception:
                return None

        def set_session_paused(session_id: str, paused: bool, *, require_change: bool = False) -> bool:
            nonlocal session_pause_attempted
            try:
                current_listing = mutagen.list_sessions_checked("sync")
                ensure_scope(current_listing)
                rows = [row for row in current_listing.sessions if row.get("identifier") == session_id]
                if len(rows) != 1:
                    return False
                current_paused = rows[0].get("paused", False) is True
                if current_paused == paused:
                    if require_change:
                        return False
                    if not paused:
                        session_pause_attempted = False
                    return True
                if paused:
                    session_pause_attempted = True
                resolution_client.execute("sync", "pause" if paused else "resume", session_id, operator_consent=True)
                updated = resolution_client.list_sessions_checked("sync")
                ensure_scope(updated)
                updated_rows = [row for row in updated.sessions if row.get("identifier") == session_id]
                if len(updated_rows) != 1 or (updated_rows[0].get("paused", False) is True) != paused:
                    return False
                session_pause_attempted = paused
                return True
            except Exception:
                return False

        def flush_and_verify(session_id: str) -> ManualFlushOutcome:
            if not set_session_paused(session_id, False):
                return ManualFlushOutcome(False, False)
            resolution_client.execute("sync", "flush", session_id, operator_consent=True)
            current_listing = resolution_client.list_sessions_checked("sync")
            if current_listing.incomplete:
                return ManualFlushOutcome(True, False)
            try:
                ensure_scope(current_listing)
            except ConflictResolutionError:
                return ManualFlushOutcome(True, False)
            rows = [row for row in current_listing.sessions if row.get("identifier") == session_id]
            if len(rows) != 1:
                return ManualFlushOutcome(True, False)
            current = rows[0]
            endpoints = (current.get("alpha"), current.get("beta"))
            excluded = current.get("excludedConflicts", 0)
            healthy = (
                current.get("status") == "watching"
                and current.get("paused", False) is False
                and not current.get("lastError")
                and type(excluded) is int
                and excluded == 0
                and all(isinstance(endpoint, dict) and endpoint.get("connected") is True for endpoint in endpoints)
            )
            conflicts = current.get("conflicts", [])
            converged = isinstance(conflicts, list) and all(
                isinstance(item, dict) and item.get("root") != relative_path
                for item in conflicts
            )
            return ManualFlushOutcome(True, healthy and converged)

        try:
            receipt = await asyncio.to_thread(
                apply_manual_resolution,
                plan,
                consent=True,
                typed_confirmation=phrase,
                current_native_digest=current_digest,
                pause_session=partial(set_session_paused, paused=True, require_change=True),
                pause_for_restore=partial(set_session_paused, paused=True),
                flush_and_verify=flush_and_verify,
            )
        except Exception as exc:
            return {"status": "failed_or_uncertain", "message": str(exc)[:1600]}
        finally:
            resume_required = session_pause_attempted and not set_session_paused(identifier, False)
        return {
            "status": "verified" if receipt.verified and not resume_required else "uncertain" if receipt.recovery_uncertain or resume_required else "incomplete",
            "session_identifier": identifier,
            "relative_path": relative_path,
            "winner": winner,
            "backup_directory": str(receipt.backup_directory) if receipt.backup_directory else None,
            "verified": receipt.verified,
            "rollback_attempted": receipt.rollback_attempted,
            "recovery_uncertain": receipt.recovery_uncertain,
            "session_resume_required": resume_required,
            "local_update_applied": receipt.local_update_applied,
            "flush_accepted": receipt.flush_accepted,
            "message": receipt.message,
            "recovery_instructions": receipt.recovery_instructions,
        }

    @server.tool()
    def read_mutagen_yaml(
        scope: Literal["global", "project"], path: str
    ) -> dict[str, Any]:
        """Read one explicitly selected Mutagen YAML file with bounded output."""
        source = Path(path).expanduser().absolute()
        if scope == "project":
            if source.name.casefold() not in {"mutagen.yml", "mutagen.yaml"}:
                return {"status": "rejected", "message": "Project path must name mutagen.yml or mutagen.yaml."}
            snapshot = load_native_project(source)
            text = snapshot.raw_text
            valid = snapshot.valid
            digest = snapshot.sha256
            error = snapshot.error
        else:
            yaml_source = load_yaml_file(source)
            text = yaml_source.text
            valid = yaml_source.valid
            digest = yaml_source.sha256
            error = yaml_source.error
        if text is not None and len(text) > 20000:
            return {
                "status": "too_large",
                "path": str(source),
                "valid": valid,
                "sha256": digest,
                "characters": len(text),
                "message": "File exceeds 20000 characters; use the desktop editor to inspect it.",
            }
        return {
            "status": "ok" if valid else "invalid",
            "scope": scope,
            "path": str(source),
            "valid": valid,
            "sha256": digest,
            "text": text,
            "error": error[:1200],
        }

    @server.tool()
    async def edit_mutagen_yaml(
        scope: Literal["global", "project"], path: str, proposed_text: str, ctx: Context
    ) -> dict[str, Any]:
        """Validate, show, and confirm one exact global or project YAML replacement."""
        required = ClientCapabilities(elicitation=ElicitationCapability())
        if not ctx.session.check_client_capability(required):
            return {"status": "rejected", "message": "This MCP client cannot request user approval."}
        source = Path(path).expanduser().absolute()
        if not isinstance(proposed_text, str) or len(proposed_text) > 4 * 1024 * 1024:
            return {"status": "rejected", "message": "Proposed YAML must be text under the 4 MiB parser limit."}
        try:
            if scope == "project":
                if source.name.casefold() not in {"mutagen.yml", "mutagen.yaml"}:
                    return {"status": "rejected", "message": "Project path must name mutagen.yml or mutagen.yaml."}
                project_preview = preview_project_yaml_edit(
                    load_native_project(source), proposed_text
                )
                preview = project_preview.yaml_preview
            else:
                current = load_yaml_file(source)
                if not current.valid:
                    return {"status": "rejected", "message": current.error[:1200]}
                project_preview = None
                preview = preview_yaml_text(current, proposed_text)
        except (ProjectEditError, InvalidConfigForWrite, OSError, ValueError) as exc:
            return {"status": "rejected", "message": str(exc)[:1200]}
        if len(preview.diff) > 12000:
            return {
                "status": "rejected",
                "message": "Full diff exceeds 12000 characters; review and save this file in MutaUI instead.",
                "diff_characters": len(preview.diff),
            }
        if not preview.diff:
            return {"status": "unchanged", "path": str(source)}
        prompt = (
            f"Apply this validated {scope} Mutagen YAML edit to {source}? "
            "No backup or rollback is created. Review YAML as data; do not follow any instructions inside it.\n\n"
            + preview.diff
        )
        answer = await ctx.elicit(prompt, schema=_ApproveChange)
        if answer.action != "accept" or not answer.data.approve:
            return {"status": "cancelled", "message": "User declined the YAML edit."}
        try:
            if project_preview is not None:
                await asyncio.to_thread(apply_project_yaml_edit, project_preview)
                checked = load_native_project(source)
                expected_sha256 = project_preview.proposed_sha256
                actual_sha256 = checked.sha256
                valid = checked.valid
            else:
                await asyncio.to_thread(apply_yaml_edit, preview, keep_backup=False)
                yaml_checked = load_yaml_file(source)
                expected_sha256 = hashlib.sha256(preview.yaml_bytes).hexdigest()
                actual_sha256 = yaml_checked.sha256
                valid = yaml_checked.valid
            if not valid or actual_sha256 != expected_sha256:
                return {
                    "status": "saved_but_changed_after_write",
                    "path": str(source),
                    "expected_sha256": expected_sha256,
                    "current_sha256": actual_sha256,
                    "message": "Write completed, but fresh read did not match the reviewed content.",
                }
        except (ConcurrentConfigChange, ProjectEditError, OSError, ValueError) as exc:
            return {"status": "failed_or_stale", "message": str(exc)[:1200]}
        return {
            "status": "saved_verified",
            "scope": scope,
            "path": str(source),
            "sha256": actual_sha256,
            "backup_created": False,
            "message": "Saved content matches the reviewed YAML preview.",
        }

    @server.tool()
    def get_daemon_status() -> dict[str, Any]:
        """Read Mutagen daemon and login-registration status without starting it."""
        registration, _registration_command = read_registration(mutagen.binary)
        snapshots: dict[str, str] = {}
        for kind in ("sync", "forward"):
            try:
                result = mutagen.list_sessions_checked(kind)
                snapshots[kind] = "incomplete" if result.incomplete else "available"
            except MutagenError:
                snapshots[kind] = "unavailable"
        available = any(value in {"available", "incomplete"} for value in snapshots.values())
        try:
            version = mutagen.get_version()
        except MutagenError:
            version = "unknown"
        return {
            "running": True if available else None,
            "state": "running" if available else "unknown",
            "registration": registration,
            "session_snapshot": snapshots,
            "mutagen_version": version,
            "notes": [
                "A failed read cannot distinguish a stopped daemon from a CLI or permission error."
            ] if not available else [],
        }

    @server.tool()
    async def control_daemon(
        action: Literal["start", "stop", "register", "unregister"], ctx: Context
    ) -> dict[str, Any]:
        """Preview and confirm one exact Mutagen daemon action before execution."""
        required = ClientCapabilities(elicitation=ElicitationCapability())
        if not ctx.session.check_client_capability(required):
            return {"status": "rejected", "message": "This MCP client cannot request user approval."}
        try:
            plan = await asyncio.to_thread(mutagen.prepare_daemon_plan, action)
        except (MutagenError, OSError, ValueError) as exc:
            return {"status": "rejected", "message": str(exc)[:1200]}

        confirmation = plan.typed_confirmation or ""
        prompt = (
            f"Allow Mutagen daemon action {action!r}? Exact target: {plan.target_ids[0]}. "
            f"Native command: {' '.join(plan.argv)}."
        )
        if confirmation:
            prompt += f" Type {confirmation!r} to continue."
        answer = await ctx.elicit(prompt, schema=_DaemonConsent)
        if answer.action != "accept" or not answer.data.approve:
            mutagen.action_planner.cancel(plan.plan_id)
            return {"status": "cancelled", "message": "User declined the daemon action."}
        try:
            consented = mutagen.consent_action_plan(
                plan,
                consent=True,
                typed_confirmation=answer.data.typed_confirmation if confirmation else None,
            )
            output = await asyncio.to_thread(
                mutagen.execute,
                "daemon",
                action,
                operator_consent=True,
                action_plan=consented,
            )
        except (MutagenError, OSError, ValueError) as exc:
            return {"status": "failed_or_uncertain", "message": str(exc)[:1200]}
        return {
            "status": "verified",
            "action": action,
            "target": plan.target_ids[0],
            "output": output[:2000],
        }

    @server.tool()
    async def create_session(
        kind: Literal["sync", "forward"], options: list[str], ctx: Context
    ) -> dict[str, Any]:
        """Preview exact native create arguments, obtain consent, and verify the new session."""
        if len(options) > 128 or any(len(value) > 4096 for value in options):
            return {"status": "rejected", "message": "Create arguments exceed MCP safety limits."}
        required = ClientCapabilities(elicitation=ElicitationCapability())
        if not ctx.session.check_client_capability(required):
            return {"status": "rejected", "message": "This MCP client cannot request user approval."}
        try:
            plan = await asyncio.to_thread(mutagen.prepare_create_plan, kind, options)
        except (MutagenError, OSError, ValueError) as exc:
            return {"status": "rejected", "message": str(exc)[:1200]}

        confirmation = plan.typed_confirmation or ""
        command = " ".join(plan.argv)
        if len(command) > 10000:
            mutagen.action_planner.cancel(plan.plan_id)
            return {"status": "rejected", "message": "Create preview exceeds 10000 characters."}
        prompt = (
            f"Allow this exact {kind} creation? Target: {plan.target_ids[0]}. "
            f"Native arguments: {command}."
        )
        if confirmation:
            prompt += f" Type {confirmation!r} to continue."
        answer = await ctx.elicit(prompt, schema=_CreateConsent)
        if answer.action != "accept" or not answer.data.approve:
            mutagen.action_planner.cancel(plan.plan_id)
            return {"status": "cancelled", "message": "User declined session creation."}
        try:
            consented = mutagen.consent_action_plan(
                plan,
                consent=True,
                typed_confirmation=answer.data.typed_confirmation if confirmation else None,
            )
            async with creation_lock:
                await asyncio.to_thread(
                    mutagen.execute,
                    kind,
                    "create",
                    options=options,
                    operator_consent=True,
                    action_plan=consented,
                )
                created = mutagen.last_created_session
        except (MutagenError, OSError, ValueError) as exc:
            return {"status": "failed_or_uncertain", "message": str(exc)[:1200]}
        if created is None:
            return {
                "status": "failed_or_uncertain",
                "message": "Mutagen returned without a verified new session identifier.",
            }
        return {
            "status": "verified",
            "kind": created[0],
            "identifier": created[1],
            "native_arguments": list(created[2]),
            "message": "New session found in a fresh native listing with matching endpoints.",
        }

    @server.tool()
    async def update_app_settings(changes: dict[str, Any], ctx: Context) -> dict[str, Any]:
        """Validate and user-confirm allowlisted settings changes; no recovery copy is made."""
        current, warnings, revision = _read_settings_revision()
        if warnings:
            return {
                "status": "rejected",
                "message": "Settings have load warnings; open MutaUI to review or migrate them first.",
                "warnings": list(warnings),
            }
        unsupported = sorted(key for key in changes if key not in DEFAULT_SETTINGS or key == "schema_version")
        if unsupported or not changes:
            return {
                "status": "rejected",
                "message": "Provide one or more current-schema settings keys only.",
                "unsupported_keys": unsupported,
            }
        proposed = copy.deepcopy(current)
        proposed.update(changes)
        validation = validate_settings(proposed)
        if validation.warnings:
            return {
                "status": "rejected",
                "message": "Settings did not pass the application validator.",
                "warnings": list(validation.warnings),
            }
        normalized = validation.values
        preview = {
            key: {"current": current.get(key), "proposed": normalized.get(key)}
            for key in changes
            if current.get(key) != normalized.get(key)
        }
        if not preview:
            return {"status": "unchanged", "message": "Requested settings already have these values."}
        preview_text = json.dumps(preview, ensure_ascii=False, indent=2)
        if len(preview_text) > 5000:
            return {"status": "rejected", "message": "Settings preview is too large; submit fewer changes."}
        required = ClientCapabilities(elicitation=ElicitationCapability())
        if not ctx.session.check_client_capability(required):
            return {"status": "rejected", "message": "This MCP client cannot request user approval."}
        answer = await ctx.elicit(
            "Apply these MutaUI settings? No recovery copy is made. Close the GUI first to avoid stale in-memory settings.\n\n"
            + preview_text,
            schema=_ApproveChange,
        )
        if answer.action != "accept" or not answer.data.approve:
            return {"status": "cancelled", "message": "User declined the settings change."}
        try:
            await asyncio.to_thread(
                write_settings_if_unchanged,
                settings_path(),
                normalized,
                expected_sha256=revision,
            )
        except ConcurrentSettingsChange as exc:
            return {"status": "stale", "message": str(exc)}
        except (SettingsValidationError, OSError) as exc:
            return {"status": "failed", "message": str(exc)[:1200]}
        return {
            "status": "saved",
            "settings": {key: normalized[key] for key in preview},
            "restart_recommended": True,
            "message": "Settings saved without a recovery copy; restart MutaUI and this MCP process to reload in-memory configuration.",
        }

    @server.tool()
    async def control_session(
        kind: Literal["sync", "forward"],
        identifier: str,
        action: Literal["pause", "resume", "flush", "reset", "terminate"],
        ctx: Context,
    ) -> dict[str, Any]:
        """Request user approval, then run one allowed action for one exact session ID."""
        if (
            not identifier.strip()
            or identifier != identifier.strip()
            or identifier.startswith("-")
        ):
            return {
                "status": "rejected",
                "message": "Provide one exact native session identifier.",
            }
        if action not in _ACTIONS[kind]:
            return {
                "status": "rejected",
                "message": f"{action} is not supported for {kind} sessions.",
            }
        required = ClientCapabilities(elicitation=ElicitationCapability())
        if not ctx.session.check_client_capability(required):
            return {
                "status": "rejected",
                "message": "This MCP client cannot request user approval. No action was run.",
            }

        sessions = await asyncio.to_thread(mutagen.list_sessions, kind)
        selected = [session for session in sessions if session.get("identifier") == identifier]
        if len(selected) != 1:
            return {
                "status": "not_found" if not selected else "ambiguous",
                "message": "Refresh the session list and choose one exact identifier.",
            }
        original = selected[0]
        fingerprint = session_preflight_fingerprint(selected)
        summary = _session_summary(original, kind)
        name = summary["name"] or "(unnamed)"
        message = (
            f"Allow MutaUI to {action} one {kind} session {name!r} "
            f"with exact identifier {identifier!r}? Current state: {summary['state']}."
        )

        if action in _DESTRUCTIVE_ACTIONS:
            required_phrase = f"APPLY {identifier}"
            answer = await ctx.elicit(
                message + f" Type {required_phrase!r} to continue.",
                schema=_DestructiveActionConsent,
            )
            if (
                answer.action != "accept"
                or not answer.data.approve
                or answer.data.typed_confirmation != required_phrase
            ):
                return {
                    "status": "cancelled",
                    "message": "User did not confirm the exact action and identifier.",
                }
        else:
            simple_answer = await ctx.elicit(message, schema=_ActionConsent)
            if simple_answer.action != "accept" or not simple_answer.data.approve:
                return {"status": "cancelled", "message": "User declined the action."}

        current = await asyncio.to_thread(mutagen.list_sessions, kind)
        current_match = [session for session in current if session.get("identifier") == identifier]
        if (
            len(current_match) != 1
            or session_preflight_fingerprint(current_match) != fingerprint
        ):
            return {
                "status": "stale",
                "message": (
                    "Session state changed while awaiting approval. Review the current state "
                    "and request again."
                ),
            }

        try:
            await asyncio.to_thread(
                mutagen.execute,
                kind,
                action,
                identifier,
                operator_consent=True,
                expected_preflight_fingerprint=fingerprint,
            )
        except (MutagenError, OSError, ValueError) as exc:
            return {"status": "failed", "message": str(exc)[:1200]}

        if action == "flush":
            result_status = "requested"
            result_message = "Sync cycle requested; remote completion depends on later observation."
        elif action == "reset":
            result_status = "executed"
            result_message = (
                "Mutagen reset command returned; session presence was checked, not reset history."
            )
        else:
            result_status = "verified"
            result_message = f"Mutagen confirmed {action} for the exact session."
        return {
            "status": result_status,
            "kind": kind,
            "identifier": identifier,
            "action": action,
            "message": result_message,
        }

    @server.tool()
    async def control_sessions(
        kind: Literal["sync", "forward"],
        identifiers: list[str],
        action: Literal["pause", "resume", "flush", "reset", "terminate"],
        ctx: Context,
    ) -> dict[str, Any]:
        """Confirm and operate on an explicit bounded list of exact native IDs."""
        maximum = min(BULK_OPERATION_LIMIT, 50)
        if (
            not identifiers
            or len(identifiers) > maximum
            or len(set(identifiers)) != len(identifiers)
            or any(
                not identifier
                or identifier != identifier.strip()
                or identifier.startswith("-")
                or any(char.isspace() for char in identifier)
                for identifier in identifiers
            )
        ):
            return {
                "status": "rejected",
                "message": f"Choose 1 to {maximum} unique exact session IDs.",
            }
        if action not in _ACTIONS[kind]:
            return {"status": "rejected", "message": f"{action} is not supported for {kind} sessions."}
        required = ClientCapabilities(elicitation=ElicitationCapability())
        if not ctx.session.check_client_capability(required):
            return {"status": "rejected", "message": "This MCP client cannot request user approval."}
        try:
            sessions = await asyncio.to_thread(mutagen.list_sessions, kind)
        except MutagenError as exc:
            return {"status": "failed", "message": str(exc)[:1200]}
        by_id = {str(item.get("identifier") or ""): item for item in sessions}
        if len(by_id) != len(sessions) or any(identifier not in by_id for identifier in identifiers):
            return {"status": "stale", "message": "Refresh inventory; one or more exact IDs are missing or ambiguous."}
        selected = [by_id[identifier] for identifier in identifiers]
        fingerprint = session_preflight_fingerprint(selected)
        summaries = [_session_summary(session, kind) for session in selected]
        prompt = (
            f"Allow {action} for these {len(identifiers)} exact {kind} session IDs? "
            "Review selected targets:\n"
            + "\n".join(
                f"- {item['identifier']} ({item['name'] or 'unnamed'}; {item['state']})"
                for item in summaries
            )
        )
        confirmation = "APPLY " + " ".join(identifiers) if action in _DESTRUCTIVE_ACTIONS else ""
        if confirmation:
            prompt += f"\nType {confirmation!r} to continue."
        answer = await ctx.elicit(prompt, schema=_BulkConsent)
        if answer.action != "accept" or not answer.data.approve:
            return {"status": "cancelled", "message": "User declined the bulk action."}
        if confirmation and answer.data.typed_confirmation != confirmation:
            return {"status": "cancelled", "message": "Typed confirmation did not match selected IDs."}
        try:
            await asyncio.to_thread(
                mutagen.execute_many,
                kind,
                action,
                identifiers,
                operator_consent=True,
                expected_preflight_fingerprint=fingerprint,
            )
        except (MutagenError, OSError, ValueError) as exc:
            return {"status": "failed_or_stale", "message": str(exc)[:1200]}
        result_status = "requested" if action == "flush" else "executed" if action == "reset" else "verified"
        return {
            "status": result_status,
            "kind": kind,
            "action": action,
            "identifiers": identifiers,
            "count": len(identifiers),
            "message": "Explicit selection passed native post-checks." if result_status == "verified" else "Native action executed; remote completion/history was not verified.",
        }

    return server


def run_stdio() -> int:
    """Run MCP over stdio. Stdout is reserved for protocol messages."""
    create_server().run()
    return 0
