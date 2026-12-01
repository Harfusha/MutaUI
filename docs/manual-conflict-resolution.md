# Manual single-file conflict resolution

On Windows, **Diagnostics → Conflict Inspector → Resolve selected conflict…**
supports one regular local file of at most 16 MiB on each side of a local/local
sync. Project-managed sessions are refused by the GUI. It requires a current digest of the exact native conflict
record (uses Mutagen's digest when supplied, otherwise hashes the full record),
exact conflict path,
content hashes, one selected winner, a consented R3 `ActionPlan`, exact typed
session confirmation, a backup directory outside both sync roots, and an audit
file. Before replacement it rechecks both file hashes and native conflict
freshness, backs up both copies, records a manifest, and atomically replaces only
the losing file. It then asks the caller to flush and verify native convergence.
If verification fails, it makes a best-effort restore and reports native state
as uncertain.

`MANUAL_RESOLUTION_ENABLED` is true only on Windows. The resolver opens the
destination without write sharing, hashes it while holding that handle, then
uses `FileRenameInfoEx` with replace and POSIX-semantics flags while the handle
remains open. This blocks writers that started later; if a writer already holds
the target, opening the guarded handle fails and no replacement occurs. A file
system that does not support this rename mode fails closed. POSIX directory
descriptors pin the parent, but do not prevent another writer from changing the
target between the final hash and rename, so POSIX writes remain gated. The
public resolver API has no caller-controlled override for the safety gate. The
UI reports that native flush acceptance is not proof of healthy convergence.
The UI route requires a fresh complete native list, one exact local/local
session and conflict digest, a selected winner, an external backup folder, a
review prompt, and typed exact-session confirmation. It performs an exact-ID
flush and checks that the same conflict disappeared. The injected tests cover
backups, freshness, single-file scope, rollback and the UI route. A separate live
Mutagen test verifies native convergence where the CLI is installed.
Remote endpoints, directory conflicts, deletion, and mass resolution remain
unsupported. The resolver does not change the session sync mode or apply advice
rules automatically. See [acceptance evidence](acceptance-traceability.md) for
platform verification; enabling the Windows code path is not a guarantee for
every filesystem.

## Resolution Outcomes and Manual Recovery

Every resolution attempt classifies its final state into one of four distinct outcomes:

1. **Preview Only / Stopped Before Replacement**: Backups may be prepared, but no file modifications occurred on either endpoint.
2. **Verified Resolution**: File replacement succeeded, native flush executed, and convergence was confirmed by a fresh read.
3. **File Restore Verified, Native State Uncertain**: Replacement or flush failed; the original losing file was restored and verified against its pre-replacement SHA-256. The receipt still marks recovery as uncertain because native convergence after rollback was not verified.
4. **Uncertain State**: Replacement occurred but convergence failed, and automatic rollback could not verify restored content.

### Manual Recovery Procedure

When automated recovery fails or leaves native state uncertain:

1. Locate the backup folder referenced in the receipt: `mutaui-conflict-<hex>/` outside the sync roots.
2. Inspect `manifest.json` for the session identifier and recorded SHA-256 digests. The relative path is stored only as a hash; use the exact path from the reviewed conflict/session, since the original path cannot be recovered from that hash.
3. If necessary, restore the desired version by copying `alpha.backup` or `beta.backup` back to the respective endpoint.
4. Run `mutagen sync flush <exact-session-id>` and check status with `mutagen sync list <exact-session-id>`.
