# Manual single-file conflict resolution

Manual file writes are currently disabled on every platform. The service and preview path remain as an unexposed prototype; tests that force-enable the gate do not establish production safety.

The Windows writer pins and hashes a destination handle, then renames a temporary file over the destination by path. Win32 documents the rename target and replace flags, but no condition on the destination file identity ([`FILE_RENAME_INFO`](https://learn.microsoft.com/en-us/windows/win32/api/winbase/ns-winbase-file_rename_info), [rename information class](https://learn.microsoft.com/en-us/openspecs/windows_protocols/ms-fscc/4217551b-d2c0-42cb-9dc1-69a716cf6d0c)). Another process can replace the path after the hash and have its file overwritten by the resolver. POSIX directory descriptors pin the parent directory, but POSIX rename also lacks a conditional destination identity check. A non-atomic in-place write would expose partial contents to the active sync session and is not a safe substitute. Therefore the public API rejects writes and the Conflict Inspector shows this reason; there is no caller-controlled override.

On Windows, `test_windows_prototype_overwrites_competing_posix_rename`
reproduces this failure against the gated prototype. A competing POSIX rename
replaces the destination immediately after its hash is checked, and the
prototype overwrites that competing version. This is a failure demonstration,
not an acceptance test for enabling writes.

Do not treat an accepted native flush as proof of healthy convergence. Remote endpoints, directory conflicts, deletion, mass resolution, and replica mode also remain unsupported. Re-enable writes only after a platform-specific design and concurrent-replacement acceptance test prove that a concurrent destination is preserved or the operation fails without changing it.

## Experimental Windows candidate / Experimentální kandidát pro Windows

The separate journaled candidate keeps backups and the proposed file private
during preparation. After verifying the exact file identities and the proposal's
private security snapshot, it applies the target's owner, group and DACL to the
exclusively held proposal. The native setter requires `WRITE_OWNER`, `WRITE_DAC`
and `READ_CONTROL`, preserves the DACL inheritance control, and requires exact
descriptor readback. The no-replace backend still rejects unequal descriptors.
If installation stops while the proposal remains staged, its private descriptor
is restored and flushed before releasing the handle. An installed proposal keeps
the target descriptor even if a later directory barrier fails. This uses the
documented [native security setter](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/ntifs/nf-ntifs-zwsetsecurityobject)
and [descriptor control flags](https://learn.microsoft.com/en-us/windows/win32/secauthz/security-descriptor-control).
Native NTFS acceptance remains necessary; portable policy tests do not establish
ACL, sharing or rename safety, and manual writes remain disabled.

Samostatný experimentální kandidát s žurnálem uchovává zálohy i navržený soubor
během přípravy se soukromými oprávněními. Po ověření totožnosti souborů a původního
soukromého deskriptoru přenese vlastníka, skupinu a DACL cíle na výlučně držený
návrh. Vyžaduje potřebná přístupová práva a přesnou shodu zpětně přečteného
deskriptoru včetně příznaků dědění. Kontrola shody před přesunem zůstává přísná.
Při zastavení před instalací návrhu obnoví jeho soukromá oprávnění; již instalovaný
soubor si ponechá oprávnění cíle i při pozdější chybě zápisu adresáře. Nativní
akceptace na NTFS je stále nutná a ruční zápis zůstává vypnutý.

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
