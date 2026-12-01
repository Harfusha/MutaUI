# Threat model / Model hrozeb

## Assets and trust boundaries

- Mutagen owns session state and transfers. MutaUI can explicitly edit reviewed global/project YAML and resolve eligible local conflicts with backups; it must not silently rewrite files or running sessions.
- SSH private keys, `known_hosts`, passwords, tokens, private paths, and diagnostic data are sensitive local assets.
- The local Mutagen CLI/daemon, configured SSH host, native project files, imported bundles, and filesystem endpoints are separate trust boundaries.

## Main threats and controls

- **Wrong-target or broad command:** use exact native IDs, reject `--all`, preview argv, validate preconditions, and verify the post-action target.
- **Destructive sync/replacement:** make direction and impact visible, require applicable R2/R3 confirmation, preserve backups, and stop on stale or ambiguous state.
- **SSH host spoofing:** OpenSSH connection tests force strict host-key checking; Paramiko SFTP inspection requires a selected key and existing matching host key. Neither feature adds unknown keys or bypasses changed-key rejection.
- **Project command execution:** display hook/custom-command content without running it in previews; require explicit high-risk user consent to execute.
- **Path traversal or stale files:** constrain remote inspection paths and recheck files against the preview before resolving conflicts.
- **Sensitive export leakage:** allowlist preferences, redact local paths and URL passwords by default, exclude key material and Mutagen history/state, and validate the bundle before import. Remote endpoint metadata can remain; a checksum checks content integrity, not the author's identity. Full diagnostics require separate confirmation.

## Limits

These controls reduce risk but do not make sync operations harmless. Mutagen may propagate modifications and deletions. Automated checks do not replace review of exact paths, backups, endpoint identities, and operation previews. Platform and live-service evidence remains listed in [acceptance traceability](../acceptance-traceability.md). Audit rotation and recovery-backup retention differ by store; see [privacy and local data](../privacy.md).
