# Advisory conflict rules

**Conflict Inspector → Manage advice rules…** provides operator-authored
recommendations through a bounded policy model. Rules
name one exact conflict-relative path, one preferred side, and a reason. Duplicate
paths, globs, traversal, absolute paths, malformed IDs and more than 20 rules are
rejected.

Rules persist in versioned `conflict-recommendations.json` beside app settings.
The default policy is disabled. Corrupt, unknown-version, or invalid documents
fail closed and are never silently rewritten. The Conflict Inspector exposes a
rule manager and displays an advisory only for an exact path match. Each advisory
shows rule ID, exact session ID and path, preferred side, and operator reason.
It never calls a resolver, writes a file, changes session mode, or chooses a side
automatically. Choosing and applying a winning copy remains a separate explicit operator
action; see the platform limits in [manual resolution](manual-conflict-resolution.md).

Acceptance: round-trip storage; missing file defaults disabled; malformed or
unknown documents are rejected without changing bytes; editor enforces the pure
policy limits; matching advisory is visible only after explicit opt-in; no
mutation/resolver method is reachable from the feature. Platform acceptance is tracked in the current
[acceptance evidence](acceptance-traceability.md).
