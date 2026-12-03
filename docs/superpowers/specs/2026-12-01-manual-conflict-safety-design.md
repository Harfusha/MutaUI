# Manual conflict resolution safety design

## Objective

Enable manual conflict resolution without silently discarding a concurrent edit,
including when the application or operating system stops between file operations.
The current writer remains disabled until its platform-specific implementation
and recovery have been verified against actual concurrent processes.

## Evidence and candidate

The existing Windows prototype hashes an open file and then replaces its path;
a competing POSIX rename can change that path after the hash. Directory oplocks
are insufficient: Microsoft documents that content changes break them without
waiting for acknowledgment. Windows rename-by-handle can instead move the exact
opened file to a unique, non-replacing quarantine name while denying write and
delete sharing; a subsequent non-replacing rename can install the chosen file.
A local NTFS spike confirmed that the first rename succeeds and that the second
fails with `ERROR_ALREADY_EXISTS` when a competitor creates the target, preserving
both the moved original and the competitor's file. This is feasibility evidence,
not an implementation or proof of the complete protocol.

References: [Windows rename flags](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/ntifs/ns-ntifs-_file_rename_information),
[directory oplock semantics](https://learn.microsoft.com/en-us/windows/win32/api/winioctl/ni-winioctl-fsctl_request_oplock).
Apple exposes a volume capability for exclusive rename, while its FSKit
documentation says flagged renames can be unsupported. A macOS implementation
must treat unsupported capabilities and `ENOTSUP` as refusal, not fall back to
overwriting rename. See [volume capability](https://developer.apple.com/documentation/foundation/urlresourcekey/volumesupportsexclusiverenamingkey?language=objc)
and [FSKit rename behavior](https://developer.apple.com/documentation/fskit/fsvolume/handler/renameitem%28_%3Aindirectory%3Anamed%3Ato%3Aindirectory%3Aoveritem%3Acontext%3Areplyhandler%3A%29).

## Required invariants

- Never replace an entry that appeared after the checked file was opened. Move
  the exact opened object and install only when the destination is absent.
- POSIX rename-by-name does not bind the source to an already opened descriptor.
  Verify the moved object's device and inode against the held descriptor before
  installation, and retain any mismatched object for explicit safe recovery.
- Preserve both original conflict inputs and every concurrently displaced object;
  do not rely on advisory locks or a post-write hash as an atomic comparison.
- Persist recovery information before any namespace change. After interruption,
  retain identifiable originals and provide safe, explicit recovery; never
  overwrite a new occupant during rollback.
- Prevent the sync engine from interpreting the temporary missing-name interval
  as a deletion. A verified pause and resume protocol is required; unrelated
  sessions must not be changed.
- Refuse when another active session can observe the target or quarantine and
  its isolation cannot be established. A quarantine inside a synchronized root
  must not be left available for a later sync to publish.
  The existing folder-navigation lookup skips stale and unresolved sessions, so
  an empty result from it is not evidence that no other session overlaps.
- Reject unsafe file types, path substitutions, unsupported filesystems and
  existing conflicting handles. Prove behavior with open writers, rename races,
  memory mappings, injected failures and process termination at each boundary.
- Preserve access controls and relevant file metadata or refuse before moving
  the target. Mode bits alone do not establish preservation of Windows ACLs,
  alternate streams, POSIX ACLs, extended attributes or hard-link semantics.
- Define and verify an equivalent protocol for each enabled platform. Filesystem
  and network-share guarantees must not be inferred from NTFS-only tests.
- Keep the limitation visible and the public writer disabled wherever any of
  these guarantees is unproven.

The candidate temporarily removes the target name, unlike atomic replacement.
Gated prototypes now cover parts of the Windows and POSIX flow, but there is no
complete public protocol or passing end-to-end acceptance receipt for recovery
and interaction with the sync engine. Keep manual writes disabled until those
guarantees are proven on every enabled platform.

The recovery design must distinguish a process crash from operating-system or
power loss. On POSIX, syncing file contents alone does not necessarily persist
the directory entry; the parent directory also needs an explicit `fsync`
([Linux fsync documentation](https://man7.org/linux/man-pages/man2/fsync.2.html)).
On Windows, the documented file flush requires a handle with `GENERIC_WRITE`;
the exact supported namespace durability protocol and filesystem scope remain
to be established ([Microsoft FlushFileBuffers](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-flushfilebuffers)).
