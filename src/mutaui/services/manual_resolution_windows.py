"""Gated Windows conflict installation with exact pause, backups and recovery."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from mutaui.adapters.mutagen_snapshot import from_session_dict
from mutaui.services import conflict_resolver as resolver
from mutaui.services.conflict_inspector import conflicts_for_snapshot
from mutaui.services.conflict_recovery_windows import (
    _create_private_journal_directory,
    _flush_windows_directory,
    _open_windows_record,
    _require_fixed_ntfs,
    _require_private_journal_object,
    create_windows_recovery_record,
    hold_windows_conflict_source,
    install_windows_conflict,
    require_private_journal_directory,
)
from mutaui.services.conflict_session_guard import PausedConflictError, with_paused_conflict_session


@dataclass(frozen=True, slots=True)
class PendingWindowsResolution:
    """A journaled installation that still requires explicit session review."""

    backup_directory: Path
    quarantine: Path
    journal_name: str


def _create_windows_backup_directory(path: Path) -> None:
    """Require a newly created, exact-user-owned directory before any backup write."""
    if not _create_private_journal_directory(path):
        raise resolver.ConflictResolutionError("The conflict backup directory already exists.")
    _flush_windows_directory(path.parent)


def install_paused_windows_plan(
    plan: resolver.ManualResolutionPlan,
    client: Any,
    journal_root: Path,
    *,
    consent: bool,
    typed_confirmation: str,
    expected_session_fingerprint: str,
) -> PendingWindowsResolution:
    """Install a consented plan while leaving its exact session paused for review."""
    if not resolver.MANUAL_RESOLUTION_ENABLED:
        raise resolver.ConflictResolutionError(resolver.MANUAL_RESOLUTION_DISABLED_REASON)
    if (
        sys.platform != "win32"
        or consent is not True
        or plan.action_plan.state != "consented"
        or typed_confirmation != plan.typed_confirmation
        or typed_confirmation != f"APPLY {plan.session_identifier}"
        or not journal_root.is_absolute()
    ):
        raise resolver.ConflictResolutionError(
            "A consented exact Windows conflict plan is required."
        )

    alpha_root, beta_root = Path(plan.alpha_root), Path(plan.beta_root)
    journal_parent = journal_root.parent.resolve(strict=True)
    for root in (alpha_root.resolve(strict=True), beta_root.resolve(strict=True)):
        try:
            common = os.path.commonpath((str(root), str(journal_parent)))
        except ValueError:
            continue
        if os.path.normcase(common) == os.path.normcase(str(root)):
            raise resolver.ConflictResolutionError(
                "The recovery journal must stay outside sync roots."
            )
    state: dict[str, Any] = {
        "checks": 0,
        "started": False,
        "moving": False,
        "backup": None,
        "proposal": None,
    }

    def ensure_scope(listing: Any) -> None:
        snapshots = [
            from_session_dict("sync", row, measured_at=datetime.now(UTC))
            for row in listing.sessions
        ]
        for location in (plan.backup_parent, journal_parent):
            resolver.ensure_conflict_observer_isolation(
                snapshots,
                plan.session_identifier,
                plan.alpha.path,
                plan.beta.path,
                location,
                alpha_root,
                beta_root,
                allow_missing_files=state["moving"],
            )
        selected = next(
            item for item in snapshots if item.identity.identifier == plan.session_identifier
        )
        row = next(
            item for item in listing.sessions if item.get("identifier") == plan.session_identifier
        )
        if state["checks"] == 0:
            if row.get("paused") is not False:
                raise PausedConflictError("The native conflict must be checked before pause.")
            matches = [
                item
                for item in conflicts_for_snapshot(selected)
                if item.relative_path == plan.relative_path
            ]
            if len(matches) != 1 or matches[0].native_digest != plan.native_digest:
                raise PausedConflictError("The native conflict changed after preview.")
        if not state["started"] and (
            resolver._file_evidence(plan.alpha_root, plan.relative_path) != plan.alpha
            or resolver._file_evidence(plan.beta_root, plan.relative_path) != plan.beta
        ):
            raise PausedConflictError("Conflict files changed after preview.")
        state["checks"] += 1

    def write_file(path: Path, payload: bytes, *, private: bool) -> os.stat_result:
        descriptor = _open_windows_record(path, write=True)
        try:
            with os.fdopen(descriptor, "wb", closefd=False) as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(descriptor)
            result = os.fstat(descriptor)
        finally:
            os.close(descriptor)
        if private:
            with _require_private_journal_object(path, is_file=True):
                pass
        return result

    def install(require_paused: Callable[[], None]) -> PendingWindowsResolution:
        state["started"] = True
        winner = plan.alpha if plan.winner == "alpha" else plan.beta
        loser = plan.beta if plan.winner == "alpha" else plan.alpha
        loser_root = plan.beta_root if plan.winner == "alpha" else plan.alpha_root
        backup_dir = plan.backup_parent / f"mutaui-conflict-{uuid4().hex}"
        proposal = backup_dir / f".mutaui-{uuid4().hex}.tmp"
        quarantine = backup_dir / "original"
        state.update(backup=backup_dir, proposal=proposal)
        _require_fixed_ntfs(plan.backup_parent)
        _require_fixed_ntfs(loser.path.parent)
        if plan.backup_parent.stat().st_dev != loser.path.parent.stat().st_dev:
            raise resolver.ConflictResolutionError("Backup and target must be on the same volume.")
        parent_handles, _ = resolver._open_windows_directory_chain(
            plan.backup_parent, expected_identities=plan.backup_parent_chain, add_file=True
        )
        target_handles: list[int] = []
        try:
            target_handles, _ = resolver._open_windows_directory_chain(
                loser.path.parent, expected_identities=loser.parent_chain_identities, add_file=True
            )
            with hold_windows_conflict_source(winner) as winner_content:
                captured: list[bytes] = []
                if (
                    resolver._file_evidence(loser_root, plan.relative_path, capture=captured)
                    != loser
                ):
                    raise resolver.ConflictResolutionError("The losing file changed after preview.")
                _create_windows_backup_directory(backup_dir)
                with require_private_journal_directory(backup_dir):
                    alpha_bytes, beta_bytes = (
                        (winner_content, captured[0])
                        if plan.winner == "alpha"
                        else (captured[0], winner_content)
                    )
                    write_file(backup_dir / "alpha.backup", alpha_bytes, private=True)
                    write_file(backup_dir / "beta.backup", beta_bytes, private=True)
                    manifest = {
                        "session_identifier": plan.session_identifier,
                        "relative_path": plan.relative_path,
                        "alpha_sha256": plan.alpha.sha256,
                        "beta_sha256": plan.beta.sha256,
                        "native_digest": plan.native_digest,
                        "target": str(loser.path),
                        "proposal": str(proposal),
                        "quarantine": str(quarantine),
                    }
                    write_file(
                        backup_dir / "manifest.json",
                        json.dumps(manifest, sort_keys=True).encode("utf-8"),
                        private=True,
                    )
                    _flush_windows_directory(backup_dir)
                    target_dir, held_dir = loser.path.parent.stat(), backup_dir.stat()
                    record = {
                        "session": plan.session_identifier,
                        "target": str(loser.path),
                        "proposal": str(proposal),
                        "quarantine": str(quarantine),
                        "backup": str(backup_dir),
                        "original_device": str(loser.device),
                        "original_inode": str(loser.inode),
                        "original_sha256": loser.sha256,
                        "proposal_device": "0",
                        "proposal_inode": "0",
                        "proposal_sha256": winner.sha256,
                        "native_digest": plan.native_digest,
                        "target_directory_device": str(target_dir.st_dev),
                        "target_directory_inode": str(target_dir.st_ino),
                        "quarantine_directory_device": str(held_dir.st_dev),
                        "quarantine_directory_inode": str(held_dir.st_ino),
                    }
                    create_windows_recovery_record(journal_root, record)
                    require_paused()
                    proposal_info = write_file(proposal, winner_content, private=True)
                    _flush_windows_directory(backup_dir)
                    record["proposal_device"] = str(proposal_info.st_dev)
                    record["proposal_inode"] = str(proposal_info.st_ino)
                    require_paused()
                    state["moving"] = True
                    journal_name = install_windows_conflict(
                        journal_root,
                        record,
                        winner,
                        check_before_install=require_paused,
                    )
                    return PendingWindowsResolution(backup_dir, quarantine, journal_name)
        finally:
            resolver._close_windows_directory_handles(target_handles)
            resolver._close_windows_directory_handles(parent_handles)

    try:
        return with_paused_conflict_session(
            client,
            plan.session_identifier,
            typed_confirmation,
            consent,
            ensure_scope,
            install,
            expected_fingerprint=expected_session_fingerprint,
        )
    except Exception as exc:
        raise PausedConflictError(
            f"Conflict installation stopped; inspect the session, backup {state['backup']} and proposal {state['proposal']}."
        ) from exc
