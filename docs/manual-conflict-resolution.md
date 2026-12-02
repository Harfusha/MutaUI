# Manual single-file conflict resolution

Manual file writes are currently disabled on every platform. The service and preview path remain as an unexposed prototype; tests that force-enable the gate do not establish production safety.

The Windows writer pins and hashes a destination handle, then renames a temporary file over the destination by path. Win32 documents the rename target and replace flags, but no condition on the destination file identity ([`FILE_RENAME_INFO`](https://learn.microsoft.com/en-us/windows/win32/api/winbase/ns-winbase-file_rename_info), [rename information class](https://learn.microsoft.com/en-us/openspecs/windows_protocols/ms-fscc/4217551b-d2c0-42cb-9dc1-69a716cf6d0c)). Another process can replace the path after the hash and have its file overwritten by the resolver. POSIX directory descriptors pin the parent directory, but POSIX rename also lacks a conditional destination identity check. A non-atomic in-place write would expose partial contents to the active sync session and is not a safe substitute. Therefore the public API rejects writes and the Conflict Inspector shows this reason; there is no caller-controlled override.

On Windows, `test_windows_prototype_overwrites_competing_posix_rename`
reproduces this failure against the gated prototype. A competing POSIX rename
replaces the destination immediately after its hash is checked, and the
prototype overwrites that competing version. This is a failure demonstration,
not an acceptance test for enabling writes.

Do not treat an accepted native flush as proof of healthy convergence. Remote endpoints, directory conflicts, deletion, mass resolution, and replica mode also remain unsupported. Re-enable writes only after a platform-specific design and concurrent-replacement acceptance test prove that a concurrent destination is preserved or the operation fails without changing it.

## Historical outcomes

The prototype's receipt format distinguishes preview-only, verified resolution, verified rollback, and uncertain state. Those labels are not evidence that production manual writes are enabled or accepted.

### Manual recovery

For an existing receipt, inspect `manifest.json` and restore only from the verified backup named in that receipt. Then inspect native Mutagen status and logs; a flush alone does not establish convergence.

The Conflict Inspector can review experimental recovery journals independently
of the disabled writer. It preserves the visibility of valid records alongside
corruption diagnostics, and distinguishes unpublished `.pending` files from
committed records. These diagnostics do not grant permission to modify a file:
the recovery services still reject an untrusted journal, verify exact file and
directory identities, and restore only into a vacant destination. See the
[journal review](conflict-inspector.md) for directory and platform requirements.
