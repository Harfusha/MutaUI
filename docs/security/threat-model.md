# Threat model / Model hrozeb

## Assets and trust boundaries

- Mutagen owns session state and transfers. MutaUI can explicitly edit global/project YAML; it does not silently rewrite files or running sessions. Manual conflict resolution is an explicit local/local operation on macOS/Windows/Linux: exact-file checks, atomic replacement, temporary recovery, then convergence verification. Independent Mutagen clients are not globally locked; remote endpoints remain read-only.
- SSH private keys, `known_hosts`, passwords, tokens, private paths, and diagnostic data are sensitive local assets.
- The local Mutagen CLI/daemon, configured SSH host, native project files, imported bundles, and filesystem endpoints are separate trust boundaries.

## Main threats and controls

- **Wrong-target or broad command:** use exact native IDs, reject `--all`, preview argv, validate preconditions, and verify the post-action target.
- **Destructive sync/replacement:** show the target and direction; use a high-risk confirmation only for changes that can replace or delete synchronized data. Backups are the operator's choice.
- **SSH host spoofing:** OpenSSH connection tests force strict host-key checking; Paramiko SFTP inspection requires a selected key and existing matching host key. Neither feature adds unknown keys or bypasses changed-key rejection.
- **Project command execution:** display hook/custom-command content without running it in previews; require explicit high-risk user consent to execute.
- **Path traversal or stale files:** constrain remote inspection paths and recheck files against the preview before resolving conflicts.
- **Sensitive export leakage:** allowlist preferences, redact local paths and URL passwords by default, exclude key material and Mutagen history/state, and validate the bundle before import. Remote endpoint metadata can remain. Full diagnostics require separate confirmation.

## Limits

Mutagen may propagate modifications and deletions. Check the target and direction
when working with data you want to keep. Local settings can be reset by starting
with a clean profile; see [privacy and local data](../privacy.md) for what the app
stores.
