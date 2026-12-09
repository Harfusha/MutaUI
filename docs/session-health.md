# Session health tracking

Health tracking consumes fresh per-session snapshots and confirmed Doctor
findings. It keeps monotonic state transitions, consecutive confirmed error
streaks, reconnect counts, incident IDs, last healthy observation and native
list-command durations in memory for the current app run. Duplicate snapshot
timestamps are idempotent. Stale snapshots never count as recovery or failure.

An endpoint that is still connecting preserves the last healthy observation and
any confirmed incident. The retry adds neither a failure nor a reconnect on
its own. Assisted recommendations and Auto-safe refresh wait while it connects.

The default mode is **Monitor only**. **Assisted** can recommend a manual next
step after three confirmed consecutive failures and at least 120 seconds. A
long scan, an external pause, or a recent sleep/wake/network change resets the
streak; MutaUI never resumes an intentionally paused session. The application
uses Qt's optional network reachability backend when available and treats a
snapshot gap over three minutes as a possible wake, then applies the configured
grace period. Network reachability is an OS signal, not a preflight or proof
that a Mutagen endpoint is reachable.

Auto-safe records eligibility only for the allowlisted `refresh_status` action
on one exact session. Mutagen-changing actions such as pause, resume, flush,
reset, terminate, and daemon stop are rejected. Every decision records the
target, action, incident, result, and reason in a bounded in-memory audit. Stable preconditions,
three confirmed failures, the elapsed threshold, a 60 second cooldown, at most
two attempts in the configured window (30 minutes by default), and a circuit
breaker that has not tripped are required. On an eligible session, Diagnostics
can request a read-only refresh of the sync and forwarding lists. It coalesces
with an active poll and defers while a user action is pending. The refresh
never resumes a session or changes synchronization files.
Defaults and thresholds are configurable on **Alerts → Session Health and
Recovery Policy**: failure count, elapsed duration, cooldown, attempt limit and
window, and sleep/network grace. Switch to Advanced or use **Ctrl+9** to open
Alerts, then choose **Save Health Policy** to persist changes.

Health-policy tests use injected monotonic times and no sleeps. They do not
replace physical sleep/resume or OS network-backend checks; see the current
[acceptance evidence](acceptance-traceability.md).
