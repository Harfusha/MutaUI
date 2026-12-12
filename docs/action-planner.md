# Action planner

`mutaui.services.action_planner` is the shared planning boundary for native
operations. It maps known actions to fixed risk tiers: R0 is read-only, R1 is
low-risk session control, R2 changes or replaces session configuration, and R3
can destroy or overwrite content or run project hooks. Unknown actions are
rejected.

Every mutating plan requires exact target identifiers, an argument preview, a
current preflight fingerprint, stable preconditions, and a bounded target lock.
Broad `--all` targeting is rejected. Consent rechecks the captured fingerprint;
R3 additionally requires the exact `APPLY <target IDs>` phrase. Actions marked
as requiring a backup, such as replica creation and manual conflict resolution,
also require the same backup choice shown in the preview. A changed fingerprint, expiry, cancellation,
or post-check target mismatch closes the plan and releases its locks.

The planner records planned, consented, executing, cancelled, stale, rejected, and finished
decisions in a bounded in-memory audit and never executes a command. Single and
explicitly confirmed bulk sync/forward pause, resume, flush, reset, and terminate
now pass through this boundary. Session creation also uses an exact argument
preview and operation digest; `one-way-replica` requires a confirmed recoverable
destination backup plus the exact typed phrase. The CLI adapter compares a
reviewed existing-session fingerprint with a fresh native listing immediately
before execution, identifies one created session by exact new ID, and checks
targets afterward. Uncertain results close plans as stale. Live status and
transfer counters are excluded from existing-session fingerprints, while
configuration, endpoints, labels, pause state, and unknown fields remain covered.

Before a production mutation, its executor atomically claims the live consented
plan from the shared planner. Every field must match the retained review and the
consent must still be within its deadline. A cancelled, finished, expired, or
already executing plan cannot be replayed, even if a caller retains an older
consented copy. The claim holds the exact-target locks until its owning invocation
finishes verification; another caller cannot cancel that execution or release its
locks when the original preview deadline passes. An execution token binds failure
cleanup and completion to that invocation. Replacement completion belongs to its
service, so a late UI callback cannot complete a different planner's operation.

Daemon start/stop/register/unregister use the same boundary with a stable
per-user target derived from the selected executable. The adapter probes with
`sync list` while autostart is disabled, fingerprints registration state,
rechecks immediately before execution, and verifies the daemon or registration
afterward. Stop remains R3 and requires the exact typed confirmation. A failed
native daemon probe is treated as unavailable for start/stop; registration is
offered only where the platform reports support.

The GUI runs creation-capability checks and daemon preflight reads in background
workers. A returned request holds no target lock. Before showing consent, the GUI
checks the selected client, command options, and creation configuration again,
then prepares the exact plan. Cancelling a combined registration/create flow or
failing before submission releases every unused plan. Once the execution worker
owns a consented plan, the native execution and verification path completes it.

Project pause/resume/flush/reset/start/terminate and named `project run` actions
also share the planner. Their target is the exact native project file identity;
start, terminate, and shell commands require typed R3 confirmation. Termination
post-checks that the exact IDs previously owned by the native project are absent.
The project YAML
dialog still shows native hooks and requires separate shell-consent for them.

The GUI action confirmation is the operator consent. The planner's argument
preview is retained in its in-memory audit. Project actions use this shared planner; project-file editing separately
validates the proposed YAML and checks for intervening source changes. It saves
without an extra approval dialog, backup, or local audit. Controlled
sync and forwarding replacement uses a consented R2 plan through the same
planner and a dedicated execution/recovery coordinator. The planner audit itself
is in memory; durable project, replacement, and conflict records are written by
their respective callers.
