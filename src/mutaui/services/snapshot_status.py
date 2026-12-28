"""Pure presentation and truth-model helpers for Mutagen snapshots (M04, M06, M70, M84, M85)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from mutaui.services.session_doctor import FRESHNESS_SECONDS


@dataclass(frozen=True, slots=True)
class LocalizedPair:
    """Paired English/Czech text preserved together for dynamic UI switching."""

    en: str
    cs: str


@dataclass(frozen=True, slots=True)
class DaemonControlPolicy:
    """Explicit Start/Stop enablement and operator guidance derived from daemon state."""

    enable_start: bool
    enable_stop: bool
    hint: LocalizedPair
    suggest_diagnostics: bool = False


@dataclass(frozen=True, slots=True)
class OverviewScope:
    """Per-kind freshness, HealthRing scope, and metric summaries for Overview."""

    ring_total: int
    ring_problem: int
    ring_scope: Literal["current", "partial", "stale", "unavailable"]
    ring_detail: LocalizedPair
    metric_values: dict[str, str]
    scope_banner: LocalizedPair
    scope_severity: Literal["fresh", "stale", "unavailable"]
    sync_state_tag: LocalizedPair
    forward_state_tag: LocalizedPair
    updated_banner: LocalizedPair


def format_observed_time(observed_at: datetime | None) -> str:
    if observed_at is None:
        return ""
    try:
        return observed_at.astimezone().strftime("%H:%M:%S")
    except (OSError, ValueError):
        return observed_at.strftime("%H:%M:%S")


def parse_mutagen_version_output(
    raw: str,
) -> tuple[str, Literal["fresh", "unavailable", "invalid"], str]:
    """Safely parse `mutagen version` without crashing on empty/multiline/corrupt output."""
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    if not lines:
        return "", "unavailable", "CLI returned empty version output."
    first = lines[0]
    has_control_chars = any(ord(ch) < 32 and ch != "\t" for ch in first)
    if len(first) > 160 or has_control_chars or not any(ch.isalnum() for ch in first):
        return "", "invalid", "CLI returned unreadable version output."
    detail = "Version parsed from multi-line output." if len(lines) > 1 else ""
    return first, "fresh", detail


def daemon_connection_failed(snap: Any) -> bool:
    """Mutagen 0.18 reports this for a missing daemon and an unresponsive one."""
    return (
        getattr(snap, "daemon_state", "") == "unavailable"
        and not getattr(snap, "daemon", False)
        and all(
            getattr(snap, key, "").strip().casefold().removeprefix("error: ")
            == "unable to connect to daemon: connection timed out (is the daemon running?)"
            for key in ("sync_error", "forward_error")
        )
    )


def compute_daemon_controls(snap: Any, *, demo: bool, pending_action: bool) -> DaemonControlPolicy:
    """Separate Start/Stop availability and explain disabled states clearly."""
    if demo:
        return DaemonControlPolicy(
            enable_start=False,
            enable_stop=False,
            hint=LocalizedPair(
                "Actions are disabled in demo mode.",
                "V demo režimu jsou akce vypnuté.",
            ),
        )
    if pending_action:
        return DaemonControlPolicy(
            enable_start=False,
            enable_stop=False,
            hint=LocalizedPair(
                "Waiting for the active Mutagen command to finish.",
                "Čeká se na dokončení probíhajícího příkazu Mutagenu.",
            ),
        )
    state = getattr(
        snap, "daemon_state", "running" if getattr(snap, "daemon", False) else "stopped"
    )
    if not getattr(snap, "binary", "") or state == "unconfigured":
        return DaemonControlPolicy(
            enable_start=False,
            enable_stop=False,
            hint=LocalizedPair(
                "Start and Stop are unavailable until a Mutagen CLI path is selected in Settings.",
                "Spuštění i zastavení není dostupné, dokud v Nastavení nevyberete cestu k Mutagen CLI.",
            ),
            suggest_diagnostics=True,
        )
    if state == "checking":
        return DaemonControlPolicy(
            enable_start=False,
            enable_stop=False,
            hint=LocalizedPair(
                "Checking Mutagen daemon status before enabling controls.",
                "Před zpřístupněním ovládání se kontroluje stav služby Mutagen.",
            ),
        )
    if state == "running":
        return DaemonControlPolicy(
            enable_start=False,
            enable_stop=True,
            hint=LocalizedPair(
                "Start is disabled because the daemon is already running.",
                "Spuštění je vypnuté, protože služba Mutagen již běží.",
            ),
        )
    if state == "stopped":
        return DaemonControlPolicy(
            enable_start=True,
            enable_stop=False,
            hint=LocalizedPair(
                "Stop is disabled because the daemon is already stopped.",
                "Zastavení je vypnuté, protože služba Mutagen je již zastavena.",
            ),
        )
    if daemon_connection_failed(snap):
        return DaemonControlPolicy(
            enable_start=True,
            enable_stop=False,
            hint=LocalizedPair(
                "The daemon may be stopped or unresponsive. Try starting it or open Diagnostics.",
                "Služba může být zastavená nebo neodpovídá. Zkuste ji spustit nebo otevřete Diagnostiku.",
            ),
            suggest_diagnostics=True,
        )
    detail = (getattr(snap, "error", "") or "status unverified")[:120]
    return DaemonControlPolicy(
        enable_start=False,
        enable_stop=False,
        hint=LocalizedPair(
            f"Start and Stop are disabled while daemon availability is unverified ({detail}). Open Diagnostics.",
            f"Spuštění i zastavení je vypnuté, dokud je stav služby neověřený ({detail}). Otevřete Diagnostiku.",
        ),
        suggest_diagnostics=True,
    )


def format_registration_status(
    registration: str, *, platform_name: str
) -> tuple[LocalizedPair, str]:
    """Format Mutagen daemon registration separately from MutaUI login startup."""
    if platform_name != "win32":
        if platform_name == "darwin":
            state = {
                "registered": "Mutagen daemon: registered for this CLI",
                "unregistered": "Mutagen daemon: not registered",
                "other": "Mutagen daemon: LaunchAgent targets another CLI",
                "unknown": "Mutagen daemon registration: status unknown",
                "unsupported": "Mutagen daemon registration: unsupported",
            }.get(registration, "Mutagen daemon registration: status unknown")
            czech = {
                "registered": "Démon Mutagenu: registrován pro toto CLI",
                "unregistered": "Démon Mutagenu: není registrován",
                "other": "Démon Mutagenu: LaunchAgent odkazuje na jiné CLI",
                "unknown": "Registrace démona Mutagenu: stav není známý",
                "unsupported": "Registrace démona Mutagenu: nepodporována",
            }.get(registration, "Registrace démona Mutagenu: stav není známý")
            return (
                LocalizedPair(
                    state + "; separate from MutaUI login startup",
                    czech + "; na macOS oddělené od automatického spuštění MutaUI při přihlášení",
                ),
                "Mutagen daemon launchd user agent in ~/Library/LaunchAgents; MutaUI login startup is separate",
            )
        state = {
            "unsupported": "Mutagen daemon registration: unsupported by upstream CLI",
            "unknown": "Mutagen daemon registration: status unknown",
        }.get(registration, "Mutagen daemon registration: status unknown")
        czech = {
            "unsupported": "Registrace démona Mutagenu: upstream CLI ji nepodporuje",
            "unknown": "Registrace démona Mutagenu: stav není známý",
        }.get(registration, "Registrace démona Mutagenu: stav není známý")
        return (
            LocalizedPair(
                state + "; MutaUI login startup is separate",
                czech + "; automatické spuštění MutaUI je samostatné",
            ),
            "MutaUI login startup may use systemd --user or XDG autostart; Mutagen daemon registration is separate",
        )
    en_map = {
        "registered": "Mutagen daemon: registered for this CLI",
        "unregistered": "Mutagen daemon: not registered",
        "other": "Mutagen daemon: entry points to another CLI",
        "unknown": "Mutagen daemon registration: status unknown",
        "unsupported": "Mutagen daemon registration: detection unsupported",
    }
    cs_map = {
        "registered": "Démon Mutagenu: registrován pro toto CLI",
        "unregistered": "Démon Mutagenu: není registrován",
        "other": "Démon Mutagenu: položka odkazuje na jiné CLI",
        "unknown": "Registrace démona Mutagenu: stav není známý",
        "unsupported": "Registrace démona Mutagenu: zjištění není podporováno",
    }
    return (
        LocalizedPair(
            en_map.get(registration, "Registration: unknown"),
            cs_map.get(registration, "Registrace: stav není známý"),
        ),
        "Registry entry in HKCU\\...\\Run\\Mutagen",
    )


def format_footer_status(snap: Any, *, demo: bool) -> LocalizedPair:
    """Report selected CLI path separately from confirmed daemon connection state."""
    if demo:
        return LocalizedPair(
            "DEMO • Session actions are disabled",
            "DEMO • Akce relací jsou vypnuté",
        )
    binary = getattr(snap, "binary", "")
    state = getattr(
        snap, "daemon_state", "running" if getattr(snap, "daemon", False) else "stopped"
    )
    if not binary or state == "unconfigured":
        return LocalizedPair(
            "Selected CLI: none · Select a Mutagen installation",
            "Vybrané CLI: žádné · Vyberte instalaci Mutagenu",
        )
    if state == "checking":
        return LocalizedPair(
            f"Selected CLI: {binary} · Checking daemon status…",
            f"Vybrané CLI: {binary} · Kontroluje se stav služby…",
        )
    if state == "running":
        if getattr(snap, "sessions_stale", False):
            return LocalizedPair(
                f"Selected CLI: {binary} · Daemon running (partial / stale session list)",
                f"Vybrané CLI: {binary} · Služba běží (neúplný nebo zastaralý seznam relací)",
            )
        return LocalizedPair(
            f"Selected CLI: {binary} · Daemon running",
            f"Vybrané CLI: {binary} · Služba běží",
        )
    last_ts = format_observed_time(getattr(snap, "last_contact_at", None))
    if state == "stopped":
        if last_ts:
            return LocalizedPair(
                f"Selected CLI: {binary} · Daemon stopped (last contact {last_ts})",
                f"Vybrané CLI: {binary} · Služba zastavena (poslední kontakt {last_ts})",
            )
        return LocalizedPair(
            f"Selected CLI: {binary} · Daemon stopped",
            f"Vybrané CLI: {binary} · Služba zastavena",
        )
    if daemon_connection_failed(snap):
        return LocalizedPair(
            "Daemon connection timed out. Start the service from Overview.",
            "Připojení ke službě vypršelo. Službu můžete spustit z Přehledu.",
        )
    detail = (getattr(snap, "error", "") or "status unverified")[:80]
    if last_ts:
        return LocalizedPair(
            f"Selected CLI: {binary} · Connection unverified (last contact {last_ts} · {detail})",
            f"Vybrané CLI: {binary} · Připojení neověřeno (poslední kontakt {last_ts} · {detail})",
        )
    return LocalizedPair(
        f"Selected CLI: {binary} · Connection unverified ({detail})",
        f"Vybrané CLI: {binary} · Připojení neověřeno ({detail})",
    )


def format_daemon_status(snap: Any) -> tuple[LocalizedPair, LocalizedPair, str]:
    """Return consistent (title, description, accent) for the Daemon page."""
    state = getattr(
        snap, "daemon_state", "running" if getattr(snap, "daemon", False) else "stopped"
    )
    if not getattr(snap, "binary", "") or state == "unconfigured":
        return (
            LocalizedPair("●  Mutagen CLI not found", "●  Mutagen CLI nebylo nalezeno"),
            LocalizedPair(
                "Select the Mutagen CLI executable in Settings.",
                "Vyberte spustitelný soubor Mutagen CLI v Nastavení.",
            ),
            "red",
        )
    if state == "checking":
        return (
            LocalizedPair("●  Checking daemon status…", "●  Kontroluje se stav služby Mutagen…"),
            LocalizedPair(
                "Status is checked through the CLI without starting the daemon automatically.",
                "Stav se kontroluje přes CLI bez automatického spuštění služby.",
            ),
            "amber",
        )
    if state == "running":
        err = getattr(snap, "error", "")
        if err:
            desc = LocalizedPair(
                f"Daemon responded; {err}",
                f"Služba Mutagen odpověděla; {err}",
            )
        elif getattr(snap, "version_status", "") in ("unavailable", "invalid"):
            v_err = getattr(snap, "version_error", "") or "version output unavailable"
            desc = LocalizedPair(
                f"Daemon is responding (version note: {v_err}).",
                f"Služba Mutagen odpovídá (poznámka k verzi: {v_err}).",
            )
        else:
            desc = LocalizedPair("Daemon is responding.", "Služba Mutagen odpovídá.")
        return LocalizedPair("●  Running", "●  Spuštěno"), desc, "teal"
    last_ts = format_observed_time(getattr(snap, "last_contact_at", None))
    err = getattr(snap, "error", "")
    if state == "stopped":
        base_en = err or "Daemon is not running."
        base_cs = err or "Služba Mutagen není spuštěna."
        if last_ts:
            base_en += f" Last contact: {last_ts}."
            base_cs += f" Poslední kontakt: {last_ts}."
        return (
            LocalizedPair("●  Stopped", "●  Zastavena"),
            LocalizedPair(base_en, base_cs),
            "amber",
        )
    base_en = err or "Daemon availability could not be verified."
    base_cs = err or "Dostupnost služby Mutagen se nepodařilo ověřit."
    if last_ts:
        base_en += f" Last contact: {last_ts}."
        base_cs += f" Poslední kontakt: {last_ts}."
    return (
        LocalizedPair("●  Unavailable / unverified", "●  Nedostupná / stav neověřen"),
        LocalizedPair(base_en, base_cs),
        "red",
    )


def format_hero_status(snap: Any) -> tuple[LocalizedPair, LocalizedPair]:
    """Return consistent (title, subtitle) for Overview hero card."""
    state = getattr(
        snap, "daemon_state", "running" if getattr(snap, "daemon", False) else "stopped"
    )
    if not getattr(snap, "binary", "") or state == "unconfigured":
        return (
            LocalizedPair("Mutagen CLI is not configured", "Mutagen CLI není nakonfigurováno"),
            LocalizedPair(
                "Open Settings to select the Mutagen executable.",
                "Otevřete Nastavení a vyberte spustitelný soubor Mutagenu.",
            ),
        )
    if state == "checking":
        return (
            LocalizedPair("Checking connection…", "Kontroluje se připojení…"),
            LocalizedPair(
                "Checking daemon and active session status",
                "Kontroluje se služba Mutagen a stav aktivních relací",
            ),
        )
    if state == "running":
        if getattr(snap, "sessions_stale", False):
            return (
                LocalizedPair(
                    "Daemon is running (partial session status)",
                    "Služba běží (částečný nebo zastaralý stav relací)",
                ),
                LocalizedPair(
                    "Check per-group freshness badges below before acting on session counts.",
                    "Před dalším zásahem zkontrolujte štítky aktuálnosti jednotlivých skupin níže.",
                ),
            )
        return (
            LocalizedPair("Daemon is running", "Služba Mutagen běží"),
            LocalizedPair(
                "Sync runs in the background. The application monitors its status.",
                "Synchronizace běží na pozadí. Aplikace sleduje její stav.",
            ),
        )
    last_ts = format_observed_time(getattr(snap, "last_contact_at", None))
    if state == "stopped":
        suffix_en = f" Last contact at {last_ts}." if last_ts else ""
        suffix_cs = f" Poslední kontakt v {last_ts}." if last_ts else ""
        return (
            LocalizedPair("Daemon is stopped", "Služba Mutagen je zastavena"),
            LocalizedPair(
                f"Start the service to reconnect to your sessions.{suffix_en}",
                f"Spuštěním služby obnovíte spojení s relacemi.{suffix_cs}",
            ),
        )
    suffix_en = f" Last contact at {last_ts}." if last_ts else ""
    suffix_cs = f" Poslední kontakt v {last_ts}." if last_ts else ""
    if daemon_connection_failed(snap):
        return (
            LocalizedPair("Daemon is not responding", "Služba Mutagen neodpovídá"),
            LocalizedPair(
                f"The service may be stopped. Try starting it or open Diagnostics.{suffix_en}",
                f"Služba může být zastavená. Zkuste ji spustit nebo otevřete Diagnostiku.{suffix_cs}",
            ),
        )
    return (
        LocalizedPair("Daemon status is unverified", "Stav služby Mutagen je neověřený"),
        LocalizedPair(
            f"CLI probe did not confirm daemon availability. Open Diagnostics or Daemon.{suffix_en}",
            f"Kontrola CLI nepotvrdila dostupnost služby. Otevřete Diagnostiku nebo Službu Mutagen.{suffix_cs}",
        ),
    )


def format_side_status(
    snap: Any, *, czech_plural: Callable[[int, tuple[str, str, str]], str]
) -> tuple[LocalizedPair, LocalizedPair, str]:
    """Return consistent (title, subtitle, accent) for the navigation sidebar badge."""
    state = getattr(
        snap, "daemon_state", "running" if getattr(snap, "daemon", False) else "stopped"
    )
    if not getattr(snap, "binary", "") or state == "unconfigured":
        return (
            LocalizedPair("●  Mutagen CLI not found", "●  Mutagen CLI nebylo nalezeno"),
            LocalizedPair("Select mutagen.exe in Settings", "Vyberte mutagen.exe v Nastavení"),
            "red",
        )
    if state == "checking":
        return (
            LocalizedPair("●  Checking daemon…", "●  Kontroluje se služba…"),
            LocalizedPair("Probing Mutagen CLI", "Probíhá kontrola Mutagen CLI"),
            "amber",
        )
    if state == "running":
        sync_part = _sidebar_list_part(snap, "sync", czech_plural=czech_plural)
        forward_part = _sidebar_list_part(snap, "forward", czech_plural=czech_plural)
        summary_en = f"{sync_part.en} · {forward_part.en}"
        summary_cs = f"{sync_part.cs} · {forward_part.cs}"
        if getattr(snap, "sessions_stale", False):
            summary_en += " (partial)"
            summary_cs += " (částečné)"
        return (
            LocalizedPair("●  Daemon online", "●  Služba Mutagen je spuštěna"),
            LocalizedPair(summary_en, summary_cs),
            "teal",
        )
    if state == "stopped":
        last_ts = format_observed_time(getattr(snap, "last_contact_at", None))
        if last_ts:
            return (
                LocalizedPair("●  Daemon offline", "●  Služba Mutagen je zastavena"),
                LocalizedPair(
                    f"Stopped · last contact {last_ts}", f"Zastavena · kontakt {last_ts}"
                ),
                "amber",
            )
        return (
            LocalizedPair("●  Daemon offline", "●  Služba Mutagen je zastavena"),
            LocalizedPair(
                (getattr(snap, "error", "") or "Not running yet")[:120],
                (getattr(snap, "error", "") or "Zatím není spuštěna")[:120],
            ),
            "amber",
        )
    if daemon_connection_failed(snap):
        return (
            LocalizedPair("●  No response", "●  Služba neodpovídá"),
            LocalizedPair("Try Start on Overview", "Zkuste spuštění z Přehledu"),
            "amber",
        )
    return (
        LocalizedPair("●  Daemon unavailable", "●  Služba Mutagen je nedostupná"),
        LocalizedPair(
            (getattr(snap, "error", "") or "Connection unverified")[:120],
            (getattr(snap, "error", "") or "Připojení neověřeno")[:120],
        ),
        "red",
    )


def _kind_freshness_tag(
    kind_label_en: str,
    kind_label_cs: str,
    status: str,
    observed_at: datetime | None,
    incomplete_count: int,
) -> LocalizedPair:
    ts = format_observed_time(observed_at)
    time_suffix = f" {ts}" if ts else ""
    if status == "fresh":
        return LocalizedPair(
            f"{kind_label_en}: Current{time_suffix}",
            f"{kind_label_cs}: Aktuální{time_suffix}",
        )
    if status == "incomplete":
        return LocalizedPair(
            f"{kind_label_en}: Incomplete{time_suffix} (-{incomplete_count} invalid)",
            f"{kind_label_cs}: Neúplný{time_suffix} (vyřazeno {incomplete_count} vadných)",
        )
    if status == "stale":
        return LocalizedPair(
            f"{kind_label_en}: Last known{time_suffix}",
            f"{kind_label_cs}: Poslední známý{time_suffix}",
        )
    if status == "unavailable":
        return LocalizedPair(
            f"{kind_label_en}: Unavailable",
            f"{kind_label_cs}: Nedostupný",
        )
    return LocalizedPair(
        f"{kind_label_en}: Unverified",
        f"{kind_label_cs}: Neověřený",
    )


def _short_kind_state(status: str, observed_at: datetime | None) -> LocalizedPair:
    ts = format_observed_time(observed_at)
    suffix = f" ({ts})" if ts else ""
    if status == "fresh":
        return LocalizedPair(f"Current{suffix}", f"Aktuální{suffix}")
    if status == "incomplete":
        return LocalizedPair(f"Incomplete{suffix}", f"Neúplný{suffix}")
    if status == "stale":
        return LocalizedPair(f"Last known{suffix}", f"Poslední známý{suffix}")
    if status == "unavailable":
        return LocalizedPair("Unavailable", "Nedostupný")
    return LocalizedPair("Unverified", "Neověřený")



@dataclass(frozen=True, slots=True)
class SessionDetailObservation:
    label: LocalizedPair
    current: bool
    status: str
    recent: bool


@dataclass(frozen=True, slots=True)
class StagingProgressProjection:
    received_size: int | None
    expected_size: int | None
    percentage: int | None
    estimate_exceeded: bool


def session_detail_observation(
    snap: Any, kind: str, *, demo: bool, now: datetime | None = None,
) -> SessionDetailObservation:
    """Describe this kind's own receipt, including time elapsed since the read."""
    status = getattr(snap, f"{kind}_status", "unknown")
    if status not in ("fresh", "incomplete", "stale", "unavailable"):
        status = "unknown"
    observed_at = getattr(snap, f"{kind}_observed_at", None)
    observed_at = observed_at if isinstance(observed_at, datetime) else None
    recent = observed_at is not None
    if not demo:
        age = None
        if observed_at is not None and observed_at.tzinfo is not None:
            try:
                if observed_at.utcoffset() is not None:
                    age = ((datetime.now(UTC) if now is None else now) - observed_at).total_seconds()
            except (TypeError, ValueError, OverflowError):
                pass
        if age is None or age < 0:
            observed_at = None
            if status in ("fresh", "incomplete", "stale"):
                status = "unknown"
        recent = age is not None and 0 <= age <= FRESHNESS_SECONDS
    current = getattr(snap, "daemon", False) is True and status == "fresh" and recent
    if status == "fresh" and not current:
        status = "stale" if observed_at is not None else "unknown"
    label = _short_kind_state(status, observed_at)
    if not demo and status == "incomplete" and not recent:
        label = LocalizedPair(
            f"{label.en} · Last known", f"{label.cs} · Poslední známý"
        )
    if demo:
        label = LocalizedPair(f"Simulated data · {label.en}", f"Simulovaná data · {label.cs}")
    return SessionDetailObservation(label, current, status, recent)


def staging_progress_projection(progress: Mapping[str, Any]) -> StagingProgressProjection:
    """Admit native byte counters without inventing a missing/zero total."""
    def counter(key: str) -> int | None:
        value = progress.get(key)
        return value if type(value) is int and 0 <= value <= 2**64 - 1 else None

    received = counter("receivedSize")
    expected = counter("expectedSize")
    percentage = None
    exceeded = bool(received is not None and expected is not None and expected > 0 and received > expected)
    if received is not None and expected is not None and expected > 0 and not exceeded:
        whole, remainder = divmod(100 * received, expected)
        # Match normal nearest-even percent rounding without a float overflow
        # or rounding a native uint64 counter before computing the fraction.
        percentage = whole + int(2 * remainder > expected or (2 * remainder == expected and whole % 2 == 1))
    return StagingProgressProjection(received, expected, percentage, exceeded)


def _session_list_status(snap: Any, kind: str) -> str:
    return getattr(
        snap, f"{kind}_status", "fresh" if getattr(snap, "daemon", False) else "unavailable"
    )


def _sidebar_list_part(
    snap: Any, kind: str, *, czech_plural: Callable[[int, tuple[str, str, str]], str]
) -> LocalizedPair:
    status = _session_list_status(snap, kind)
    sync = kind == "sync"
    if status not in ("fresh", "incomplete", "stale"):
        state = _short_kind_state(status, None)
        return LocalizedPair(
            f"{'Sync' if sync else 'Forwarding'}: {state.en.lower()}",
            f"{'Synchronizace' if sync else 'Přesměrování'}: "
            f"{'nedostupné' if status == 'unavailable' else 'neověřené'}",
        )
    count = len(getattr(snap, kind))
    noun = ("sync" if count == 1 else "syncs") if sync else (
        "port forward" if count == 1 else "port forwards"
    )
    forms = ("relace", "relace", "relací") if sync else (
        "přesměrování", "přesměrování", "přesměrování"
    )
    en, cs = f"{count} {noun}", f"{count} {czech_plural(count, forms)}"
    if status == "incomplete":
        return LocalizedPair(f"Observed: {en}", f"Zjištěno: {cs}")
    if status == "stale":
        return LocalizedPair(f"Last known: {en}", f"Poslední stav: {cs}")
    return LocalizedPair(en, cs)


def format_session_list_summaries(
    snap: Any,
    scope: OverviewScope,
    classify_fn: Callable[[dict[str, Any], str], tuple[str, str]],
    *,
    czech_plural: Callable[[int, tuple[str, str, str]], str],
    demo: bool = False,
) -> tuple[LocalizedPair, LocalizedPair, LocalizedPair]:
    """Per-list counts only for a readable observation; incomplete counts are a subset."""
    sync_status = "fresh" if demo else _session_list_status(snap, "sync")
    forward_status = "fresh" if demo else _session_list_status(snap, "forward")
    sync_state, forward_state = scope.sync_state_tag, scope.forward_state_tag
    if demo:
        sync_state = forward_state = LocalizedPair("Simulated data", "Simulovaná data")

    if sync_status not in ("fresh", "incomplete", "stale"):
        sync = LocalizedPair(
            f"Sync sessions · {sync_state.en}",
            f"Seznam synchronizací · {sync_state.cs}",
        )
    else:
        count = len(snap.sync)
        paused = sum(bool(row.get("paused")) for row in snap.sync)
        form = czech_plural(count, ("synchronizace", "synchronizace", "synchronizací"))
        prefix_en = "Observed: " if sync_status == "incomplete" else ""
        prefix_cs = "Zjištěno: " if sync_status == "incomplete" else ""
        sync = LocalizedPair(
            f"{prefix_en}{count} sync {'session' if count == 1 else 'sessions'} "
            f"• {paused} paused · {sync_state.en}",
            f"{prefix_cs}{count} {form} · {paused} pozastaveno · {sync_state.cs}",
        )

    if forward_status not in ("fresh", "incomplete", "stale"):
        forward = LocalizedPair(
            f"Forwarding sessions · {forward_state.en}",
            f"Seznam přesměrování · {forward_state.cs}",
        )
        return sync, forward, forward

    count = len(snap.forward)
    form = czech_plural(count, ("přesměrování", "přesměrování", "přesměrování"))
    prefix_en = "Observed: " if forward_status == "incomplete" else ""
    prefix_cs = "Zjištěno: " if forward_status == "incomplete" else ""
    forward = LocalizedPair(
        f"{prefix_en}{count} forwarding {'session' if count == 1 else 'sessions'} "
        f"· {forward_state.en}",
        f"{prefix_cs}{count} {form} · {forward_state.cs}",
    )
    if count == 0 and forward_status == "fresh":
        dashboard = LocalizedPair(
            f"No forwarding sessions · {forward_state.en}",
            f"Žádná přesměrování · {forward_state.cs}",
        )
    elif count == 0:
        # Zero accepted rows in an incomplete or historical list is not proof
        # that there are no current forwarding sessions.
        dashboard = forward
    else:
        active = sum(
            1 for row in snap.forward if classify_fn(row, "forward")[0] in ("active", "busy")
        )
        opened = sum(1 for row in snap.forward if row.get("openConnections", 0) > 0)
        total_en = f"Observed: {count}" if forward_status == "incomplete" else f"{count} total"
        total_cs = f"Zjištěno: {count}" if forward_status == "incomplete" else f"{count} celkem"
        dashboard = LocalizedPair(
            f"{total_en} · {active} active · {opened} with open connections"
            f" · {forward_state.en}",
            f"{total_cs} · {active} aktivní · {opened} s otevřeným spojením"
            f" · {forward_state.cs}",
        )
    return sync, forward, dashboard


def compute_overview_scope(
    snap: Any,
    classify_fn: Callable[[dict[str, Any], str], tuple[str, str]],
    *,
    retry_seconds: float,
    duration_ms: float,
    refreshed_time: str,
) -> OverviewScope:
    """Compute per-list freshness tags, verified HealthRing scope, metrics, and banner."""
    sync_status = _session_list_status(snap, "sync")
    fwd_status = _session_list_status(snap, "forward")
    sync_obs = getattr(snap, "sync_observed_at", None)
    fwd_obs = getattr(snap, "forward_observed_at", None)
    sync_tag = _kind_freshness_tag(
        "Sync",
        "Synchronizace",
        sync_status,
        sync_obs,
        getattr(snap, "sync_incomplete_count", 0),
    )
    fwd_tag = _kind_freshness_tag(
        "Forwarding",
        "Přesměrování",
        fwd_status,
        fwd_obs,
        getattr(snap, "forward_incomplete_count", 0),
    )
    sync_short = _short_kind_state(sync_status, sync_obs)
    fwd_short = _short_kind_state(fwd_status, fwd_obs)

    sync_confirmed = sync_status in ("fresh", "incomplete")
    fwd_confirmed = fwd_status in ("fresh", "incomplete")
    sync_readable = sync_confirmed or sync_status == "stale"
    fwd_readable = fwd_confirmed or fwd_status == "stale"

    verified_sessions: list[tuple[str, dict[str, Any]]] = []
    if sync_confirmed:
        verified_sessions.extend(("sync", row) for row in snap.sync)
    if fwd_confirmed:
        verified_sessions.extend(("forward", row) for row in snap.forward)

    verified_kinds = [classify_fn(row, kind)[0] for kind, row in verified_sessions]
    if sync_confirmed and fwd_confirmed and sync_status == "fresh" and fwd_status == "fresh":
        ring_scope: Literal["current", "partial", "stale", "unavailable"] = "current"
        ring_total = len(verified_kinds)
        ring_problem = verified_kinds.count("error")
        ring_detail = LocalizedPair(
            "Measured across all current sync and forwarding sessions.",
            "Počítáno ze všech aktuálních synchronizací a přesměrování.",
        )
    elif sync_confirmed or fwd_confirmed:
        ring_scope = "partial"
        ring_total = len(verified_kinds)
        ring_problem = verified_kinds.count("error")
        ring_detail = LocalizedPair(
            f"Partial scope only — {sync_tag.en}; {fwd_tag.en}.",
            f"Pouze částečný rozsah — {sync_tag.cs}; {fwd_tag.cs}.",
        )
    elif sync_readable or fwd_readable:
        ring_scope = "stale"
        ring_total = 0
        ring_problem = 0
        ring_detail = LocalizedPair(
            f"Health score paused: showing last known data only ({sync_tag.en}; {fwd_tag.en}).",
            f"Skóre zdraví pozastaveno: zobrazeny pouze poslední známé údaje ({sync_tag.cs}; {fwd_tag.cs}).",
        )
    else:
        ring_scope = "unavailable"
        ring_total = 0
        ring_problem = 0
        ring_detail = LocalizedPair(
            "Health score unavailable: neither session list could be verified.",
            "Skóre zdraví nedostupné: žádný seznam relací se nepodařilo ověřit.",
        )

    visible_sessions: list[tuple[str, dict[str, Any]]] = []
    if sync_readable:
        visible_sessions.extend(("sync", row) for row in snap.sync)
    if fwd_readable:
        visible_sessions.extend(("forward", row) for row in snap.forward)
    if not sync_readable and not fwd_readable:
        metric_values = {"all": "—", "running": "—", "paused": "—", "errors": "—"}
    else:
        vis_kinds = [classify_fn(row, kind)[0] for kind, row in visible_sessions]
        metric_values = {
            "all": str(len(vis_kinds)),
            "running": str(sum(state in ("active", "busy") for state in vis_kinds)),
            "paused": str(vis_kinds.count("paused")),
            "errors": str(vis_kinds.count("error")),
        }

    scope_banner = LocalizedPair(
        f"Scope · {sync_tag.en}  |  {fwd_tag.en}",
        f"Rozsah dat · {sync_tag.cs}  |  {fwd_tag.cs}",
    )
    if ring_scope == "current":
        scope_severity: Literal["fresh", "stale", "unavailable"] = "fresh"
    elif ring_scope in ("partial", "stale"):
        scope_severity = "stale"
    else:
        scope_severity = "unavailable"

    if getattr(snap, "daemon", False) and not getattr(snap, "sessions_stale", False):
        updated_banner = LocalizedPair(
            f"Refreshed {refreshed_time}  ·  CLI {duration_ms:.0f} ms",
            f"Obnoveno {refreshed_time} · CLI {duration_ms:.0f} ms",
        )
    elif getattr(snap, "daemon", False):
        detail = getattr(snap, "error", "") or "partial or incomplete list"
        updated_banner = LocalizedPair(
            f"{sync_tag.en} · {fwd_tag.en} · showing last successful sessions where needed · {detail}",
            f"{sync_tag.cs} · {fwd_tag.cs} · u nedostupné části poslední známý stav · {detail}",
        )
    elif getattr(snap, "sessions_stale", False):
        updated_banner = LocalizedPair(
            (
                f"Daemon offline · showing last successful sessions ({sync_tag.en}; {fwd_tag.en}) "
                f"· retrying in {retry_seconds:.0f} s"
            ),
            (
                f"Služba je offline · zobrazeny poslední známé relace ({sync_tag.cs}; {fwd_tag.cs}) "
                f"· další pokus za {retry_seconds:.0f} s"
            ),
        )
    else:
        updated_banner = LocalizedPair(
            f"Daemon offline · retrying in {retry_seconds:.0f} s",
            f"Služba je offline · další pokus za {retry_seconds:.0f} s",
        )

    return OverviewScope(
        ring_total=ring_total,
        ring_problem=ring_problem,
        ring_scope=ring_scope,
        ring_detail=ring_detail,
        metric_values=metric_values,
        scope_banner=scope_banner,
        scope_severity=scope_severity,
        sync_state_tag=sync_short,
        forward_state_tag=fwd_short,
        updated_banner=updated_banner,
    )
