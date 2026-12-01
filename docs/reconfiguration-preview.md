# Reconfiguration preview

A preview compares the current native configuration with a saved local proposal
for one exact sync or forwarding session. It shows the changed fields and the
command that would recreate that session. Sync replacement clears the old sync
history and triggers a new scan; forwarding replacement briefly interrupts its
listener.

The preview builder in `mutaui.services.reconfiguration` is read-only and never
executes Mutagen commands. Its `execution_enabled` flag remains false. The GUI
passes eligible, explicitly reviewed proposals to the separate
[controlled replacement](controlled-replacement.md) coordinator.

## What binds a preview to a session

The native JSON snapshot must survive a finite JSON round-trip, preserve its
configuration, and have verified create arguments associated with the same exact
session ID. A SHA-256 fingerprint covers configuration and identity. Volatile
status, transfer counters, scan progress, and similar runtime fields are excluded
so ordinary activity does not invalidate a configuration preview; endpoints,
labels, pause state, and unknown configuration fields remain significant.

Missing provenance, unrepresented configuration fields, malformed values, broad
`--all` selectors, stale snapshots, or a target mismatch block replacement.
Create arguments are not guessed from a session name. The GUI checks supported
flags against the installed `sync create --help` or `forward create --help`
before offering execution.

`snapshot_inputs_complete` means that the snapshot and command inputs passed
validation. Execution still requires current preflight, non-project ownership,
explicit consent, and post-create verification. Saving a proposal in
**Session Settings** alone does not change a running session.
