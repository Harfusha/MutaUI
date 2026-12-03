# Manual Conflict Safety Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans and verify each task before moving on.

**Goal:** Enable safe, recoverable manual conflict resolution across supported platforms.

**Architecture:** Validate a handle-bound quarantine and non-replacing installation protocol before exposing it. Use durable recovery and a verified session pause; preserve the existing disabled gate until all required conditions pass.

**Tech Stack:** Python 3.12, native filesystem APIs, Mutagen, PySide6.

**Spec:** `docs/superpowers/specs/2026-12-01-manual-conflict-safety-design.md`

## Tasks

- [ ] Prove or reject the Windows protocol under concurrent writes, renames,
  memory mappings, sharing conflicts and process interruption; specify recovery.
- [ ] Establish a non-lossy protocol for Linux and macOS, including unsupported
  filesystems, cross-device boundaries, and real process races.
- [ ] Implement durable journal, exact-session pause and safe restart recovery;
  never overwrite a newly created destination during recovery.
- [ ] Integrate the verified writer, consent, localized UI and truthful status.
- [ ] Run focused native race and crash tests, real Mutagen convergence, and
  full applicable platform suites; document separate external acceptance gates.

## Current evidence

- A gated Windows candidate now combines the exact-session pause, private
  backups of both versions, held winning source, and journaled installation.
  Four focused NTFS tests passed, including disabled-gate and changed-file
  refusals. An isolated Mutagen 0.18.1 test confirmed both real backups,
  installation, explicit resume and convergence; two additional real-daemon
  interruption scenarios passed using the underlying journal primitive.
  This candidate is not connected to the public writer. External session
  admission/resume, power loss, metadata preservation, macOS and the complete
  UI workflow remain unproven. Do not enable manual writes yet.
  The private backup manifest now records the target, proposed file and
  quarantine paths before proposal creation. A separate Windows subprocess
  exited immediately after creating the proposal: both backups, the manifest,
  and the untouched target remained available. A durable preparation record is
  now written before proposal creation, so the existing recovery view can find
  it; it cannot be used to install or restore files. A matching later record
  supersedes it in the view while both records remain on disk. This covers
  process exit, not power loss or automatic recovery. The focused Windows
  candidate, recovery, dialog, guard and CI checks passed 104 tests; the real
  Mutagen candidate path passed again with the preparation journal in place.
  A native Windows capture of the actual recovery dialog displaying a real
  preparation record was inspected; this is not an accessibility audit.
- The Windows candidate now rechecks the exact paused session and observer
  scope before proposal creation and again before installation. Injected tests
  found that the earlier candidate could write before noticing a resume; the
  revised candidate stops before replacing the target in those scenarios.
  Four isolated Mutagen 0.18.1 tests exercised an external CLI resume or new
  overlapping session before proposal creation and before installation. The
  checks cannot prevent a resume or new observer between inspection and a
  filesystem operation. The proposal is now staged in the private backup
  directory outside both selected roots. The writer refuses installation if its
  security descriptor differs from the original, so some otherwise eligible
  Windows files may be rejected. A further isolated Mutagen test resumed the
  exact session after the filesystem handles were acquired but before the
  namespace moves; the selected winner installed without overwriting either
  version, and an explicit flush converged both roots. This supports protection
  during the two file moves, not discovery/admission of sessions after handles
  are released. Eight real-Mutagen timing scenarios passed after the staging
  change. Two new isolated Mutagen 0.18.1 Windows cases also resumed the
  selected session or created an overlapping observer after the original moved
  to quarantine while the target name was absent. A new guard check runs between
  the two renames; both cases verified it aborts before installing the proposal,
  retaining original and both choices in quarantine/private backups. Explicit
  flush after the abort converged both roots to the selected winner. This does
  not provide atomic session admission or exclude every external Mutagen client.
  The focused Windows recovery, candidate, guard, dialog and CI policy suite
  passed **112 tests**. A broader WSL run of the Linux recovery journal,
  conflict resolver and pause guard passed **143 tests, 23 skips**; it exercises
  Linux no-replace recovery but not a full application-level manual resolution
  with real Mutagen. Configured static checks passed. The
  public writer must remain disabled.
- An earlier complete Windows `scripts/ci/run_tests.py` run reported **2,201
  passed, 49 skipped** and branch coverage **4,905/5,364 = 91.44%**. It is
  historical after the later candidate changes below.
- The latest complete Windows runner reported **2,206 passed, 49 skipped**,
  then failed its required branch-coverage gate: **4,913/5,372 = 91.46%**
  (95% required). POSIX-only behavior was skipped; the production manual-write
  test remains explicitly skipped because the public gate is disabled. This is
  local current-candidate evidence, not hosted CI.
- Docker Desktop reports Server 29.4.1 and the pinned Linux image contains
  Python 3.12.16, pytest 9.2.0 and Mutagen 0.18.1. A tiny Python container
  started successfully. The Linux recovery test selection then ran without
  `--init` and passed 142 tests, 23 skips, but its abrupt-child-exit test timed
  out because the container PID 1 did not reap the child. Two retries with
  `--init` stayed in Docker `Created` and were stopped without a test result.
  Follow-up used a Python subreaper as container PID 1: the focused Linux
  selection completed 143 passed and 23 skipped. The runner passed, but the
  wrapper exited 1 afterward because its orphan-reaping snippet had a syntax
  error. The previously failing abrupt-exit test passed alone in Docker with
  exit code 0 under the same subreaper setup. This is supplementary Linux
  journal/resolver evidence, not full project CI or real Mutagen manual
  resolution; the checkout stays read-only during these Docker runs.
- After the latest journal publication and session recheck changes, the combined
  Windows journal, candidate, pause guard, recovery dialog, CI policy and real
  Mutagen integration selection passed **137 tests, 1 skipped** in 420 seconds.
  The one skip is platform/fixture gated; this was not the full project suite.
  The configured static checks also passed on this candidate.
- Windows journal records are now written and flushed under a private pending
  name, then published without replacement using the held file handle. A crash
  before publication leaves previous records readable; incomplete pending files
  cannot represent an operation that reached the filesystem move. Tests stop a
  subprocess immediately after creating the pending file and again after its
  flush, refuse a colliding published name, and reject hard-linked pending
  entries. This establishes process-exit behavior on local NTFS, not power-loss
  durability or protection from an actor who can modify the journal directory.
  The focused Windows candidate, guard, journal and CI-runner selection passed
  74 tests with 18 skips; the configured static checks and `git diff --check`
  passed. The full Windows branch-coverage gate has not been rerun for this
  candidate. WSL Python 3.14 passed 35 journal and guard tests with four
  Windows-only skips. A full Docker run remains pending without producing output.

- A first Linux-only recovery-record store creates private, exclusive JSON
  records, fsyncs each record and its directory, checks directory identity, and
  refuses malformed or unsafe entries and incomplete operation identities. Six
  focused tests passed as an
  unprivileged user on WSL, including abrupt child-process exit and a moved
  journal directory. An isolated Docker Python 3.12.16 smoke test also read a
  complete record after its writer exited abruptly; the container exited cleanly.
  A journaled Linux quarantine prototype now writes the record before its first
  rename and checks the original file identity and digest against it. In a real
  child process terminated immediately after that rename, the record, original
  in quarantine, and proposal remained available; the canonical target was
  absent. A subsequent recovery from that journal refused a competing target,
  then linked the retained original into the vacant name while leaving the
  quarantine and proposal intact. Ten focused WSL tests passed, including
  rejection of unsafe recovery paths and a FIFO. The crash-and-recovery scenario
  also passed in a disposable Python 3.12.16 Docker container. This is not
  yet a complete journal:
  the prototype is not connected to the public writer, lacks restart UX and a removal protocol,
  has no Windows/macOS implementation, and has not established power-loss or
  concurrent-adversary guarantees. Manual writes remain disabled.
- The Linux journal now stores device and inode of both target and quarantine
  directories and rejects a substituted directory before recovery. It also
  preserves the native conflict digest as opaque text, as the real parser permits
  non-hexadecimal values. Twelve focused WSL tests passed. This checks directory
  identity at inspection time; it does not lock POSIX directory names against
  subsequent rename, isolate sync observers, or enable the public writer. The
  identity-bound crash-and-recovery scenario also passed in a disposable
  Python 3.12.16 Docker container.
- The Linux prototype now checks the recovered file and directory identities
  again after linking. Separate-process modification and directory-move tests
  return an uncertain result and retain the changed objects and journal. Before
  the two moves it flushes both file handles; after each move it flushes the
  relevant directories. Injected directory-sync failures after either move stop
  the operation and retain the journal and available files. The focused WSL
  journal suite passed 16 tests, and a Python 3.12 Docker process-crash/recovery
  scenario passed. These checks do not prove power-loss durability or prevent
  changes after the final check; the public writer remains disabled.
- On Linux the Conflict Inspector now reads the experimental journal in a
  background task and exposes pending operation paths for manual review. Read
  errors show the journal directory rather than an empty success state; closing
  waits for the scan. Native Windows Qt captures with mocked records were
  inspected in English and Czech; this is a visual check of the dialog, not a
  Linux runtime or accessibility acceptance. The production writer still does
  not create these records, and the view does not pause or restore sessions.
  The Windows UI/controller/CI selection passed 488 tests; the latest focused
  dialog run passed 28, including scan failure and close-while-scanning. The
  configured static checks passed. These checks do not establish full CI or
  actual Linux GUI acceptance.
- A Windows NTFS journal prototype now checks a protected DACL, current owner,
  fixed volume and pinned directory identities, and creates exclusively opened,
  flushed records. It rejects unsafe path aliases, hard-linked records, changed
  ACLs and incomplete entries. The quarantine prototype records its operation
  before moving held files; native tests interrupted it after each move, refused
  an occupied recovery target, preserved a competing process's file, and
  injected directory-flush failures. The same record was displayed by the
  actual Windows conflict dialog, and a Czech capture was inspected. These are
  local NTFS tests; the public writer still uses the old gated path, the prototype
  does not pause or isolate all sessions, and power-loss, SACL preservation and
  macOS acceptance remain unverified.
- The Windows prototype now pins the journal directory and exact record through
  both installation and recovery. Separate-process deletion attempts failed;
  deleting the record before pinning stopped installation before either file
  moved. Security checks cover both the directory and individual records. A
  current focused run passed 17 Windows tests; the broader Windows selection
  passed 195 tests with 28 platform skips before a constant reuse, and WSL
  passed 125 with 40 skips. The current Linux crash/recovery smoke test also
  passed in Python 3.12 Docker. These are not full CI or production acceptance.
- Mutagen 0.18.1 on Windows removed the native conflict entry from its session
  listing when the session was paused. A post-pause requirement that this entry
  remain visible therefore failed against a real isolated daemon. A candidate
  guard checks the native digest before pause and rechecks file fingerprints
  after pause; its full interruption tests are separate from the public writer.
- With the official checksum-verified Mutagen 0.18.1 CLI and isolated Windows
  daemon, an actual two-way conflict passed three prototype scenarios: normal
  journaled installation and synchronization, process exit after moving the
  original, and process exit after installing the proposal. After either crash,
  daemon restart retained the exact session's paused state; the first scenario
  restored the original only into an empty name and the second refused to
  overwrite the occupied target. The tests checked the native conflict before
  pause and both file fingerprints after pause. They invoke the prototypes
  directly, do not exercise the application's public writer or real backup
  creation, and do not prove safety against new observers or power failure.
- After adding a duplicate-session refusal, all three real Mutagen scenarios
  passed again against the current guard. A full local Windows runner executed
  2,168 passing tests with 48 expected skips, but failed its branch gate at
  4,854/5,308 (91.45%, required 95%). The guard changed during that full run,
  so the full result is not a receipt for the final candidate. Targeted current
  guard and real-daemon tests passed. Static checks passed separately.
- The journal schema now binds the proposed file's device, inode and SHA-256.
  Windows and Linux prototypes reject a changed proposal before moving the
  original; Windows also rejected an attempted competing write while the
  proposal handle was held. Three isolated real-Mutagen conflict scenarios
  passed again with the updated schema. The production resolver remains gated;
  the Windows prototype now holds the inspected winning source without write or
  delete sharing while its proposal is created and installed. Native tests
  rejected concurrent writes, rename replacement, existing writable mappings,
  stale previews and hard-linked sources. Three isolated real-Mutagen conflict
  scenarios passed with this hold. The Windows conflict installation entry now
  requires the recorded proposal hash to match the held winning source; it
  rejects a changed winner or a different proposal before moving the target.
  The public writer remains disconnected.
- Conflict post-flush verification now rejects malformed paused values and
  non-integer excluded-conflict counts instead of treating them as a running,
  complete session, and repeats observer isolation against the fresh listing.
  Missing default-valued fields remain accepted as in the native JSON format.
  This check is still behind the disabled writer gate; rechecking observers
  cannot prevent new sessions from appearing between checks.
- A WSL `renameat2(RENAME_EXCHANGE)` experiment atomically exchanged a proposed
  file with a concurrently substituted target and retained the substituted file
  under the other name. This could avoid the missing-target interval, but it
  still applies the proposal to a stale target and requires identity checks,
  durable recovery, metadata protection and sync isolation. A Windows NTFS
  `ReplaceFileW` experiment retained a backup normally, but failed with sharing
  violation 32 when the original was held without delete sharing. Neither
  experiment establishes a portable or acceptable replacement protocol.
- Existing production manual writes are disabled on all platforms.
- A local Windows NTFS spike moved the held original by handle, then refused a
  no-replace installation when a concurrent destination appeared. The original
  and concurrent contents both remained intact. Crash recovery and session
  safety were not tested; this does not authorize enabling the writer.
- A separate local NTFS spike held a writable memory map after closing its
  original Python file object. Opening the proposed read/delete handle with
  write and delete sharing denied failed with Windows sharing violation 32.
  This tests one existing-mapping case, not every filesystem or mapping race.
- In a separate Windows process, a competing `FILE_RENAME_POSIX_SEMANTICS`
  replacement against the target failed with sharing violation 32 while the
  target's read/delete handle denied delete sharing. The target and rival both
  retained their contents. This was a local NTFS spike, not a recovery test.
- The internal Windows handle-rename primitive now defaults to refusing an
  occupied destination; the old gated replacement prototype explicitly opts in
  to its unsafe overwrite mode. A native regression verifies refusal preserves
  both files and that renaming to a vacant name succeeds. Resolver, UI and CI
  policy checks passed **140 tests, 1 skip** on Windows. Public manual writes
  remain disabled: this primitive alone does not provide a complete protocol.
- The no-replace operations now have explicit internal primitives: Windows
  handle rename defaults to no replacement, and POSIX uses Linux `renameat2`
  or macOS `renameatx_np` with no overwriting fallback. Unsupported platforms
  refuse. A Windows test launches a competing process and verifies the held
  target blocks its POSIX-style replacement. A Linux WSL test launches a
  separate process with an existing writable handle and verifies its edit,
  competing destination, and proposed replacement survive. The POSIX
  primitive passed **12 focused tests** under WSL Python 3.14; Windows resolver
  and CI policy checks passed **109 tests, 3 platform skips**. macOS native
  behavior and full suites for this delta remain unverified.
- A separate Linux WSL regression demonstrates a remaining race: if the source
  path is replaced before quarantine, no-replace rename moves
  that newer object. Its inode differs from the still-open inspected object.
  The eventual protocol must detect and safely recover that mismatch before
  attempting installation; the primitive alone is not sufficient.
- The complete resolver unit-test file subsequently passed on Ubuntu WSL with
  Python 3.14: **57 passed, 9 Windows-only skips**. This checks local Linux
  primitive behavior; it is not the project's required Python 3.12 full gate.
- Conflict preview inspection now reads through a no-follow file handle and
  checks the opened object's identity. POSIX opens each parent relative to held
  no-follow directory descriptors, then reopens the chain to detect a move during
  inspection; Windows pins parent handles and opens the
  final path as a reparse point rather than following it. Regressions confirmed
  that swapping a file or parent to a symlink, or moving a parent during a read,
  on Linux and swapping the file to
  a hard link on Windows are refused. The local resolver suite passed **59
  tests, 10 Windows-only skips** on WSL Python 3.14; Windows resolver/UI/CI
  checks passed **132 tests, 6 POSIX-only skips**. This hardens preview only;
  replacement, crash recovery, and macOS native verification remain open.
- After the parent-move guard, the WSL resolver suite passed **60 tests, 10
  Windows-only skips**. An earlier Windows resolver run had 42 failures around
  directory pinning; a later focused run and subsequent suite passed. The
  original failure detail was truncated and its cause remains unverified.
- A separate child process exited immediately after moving the original by
  handle. Both original and proposed replacement remained intact, but the
  canonical target name was absent. An isolated Mutagen 0.18.1 session was
  observed paused before a daemon stop. Two attempts to observe the same session
  after stopping and explicitly restarting the daemon failed with a connection
  timeout; persistence of the paused state is therefore not verified. Both
  temporary test directories were removed. The existing generic pause post-check
  previously accepted a missing paused field. It now requires an explicit
  Boolean for pause and resume; eight negative cases and the related action
  suites passed. A subsequent real Mutagen 0.18.1 integration test used the
  existing bounded daemon-readiness helper, paused one exact local session via
  the application client, restarted the isolated daemon, and observed the same
  exact session still explicitly paused. This is Windows evidence only.
- After the pause/resume post-check change, the targeted action and replacement
  suites passed **172 tests**. Real isolated local-sync and forward-replacement
  integration cases passed **3 tests** on Windows. The full cross-platform
  suites have not yet been rerun for this change.
- The general session-list API now rejects incomplete native listings, and
  planned session actions reject duplicate identifiers before execution and in
  the post-check. The related targeted suites passed **175 tests**; four real
  isolated Mutagen cases, including pause across restart, passed on Windows.
  The eventual conflict protocol must still enforce the complete listing and
  exact identity at each of its own state transitions.
- Project termination now refuses to report success from a partially malformed
  session list, while the separate checked parser still preserves valid rows for
  incomplete-status display. The related client, action, project, replacement,
  reconfiguration and snapshot suites passed **246 tests**.
- The subsequent full Windows runner failed: **2064 passed, 1 failed, 2
  skipped**. The local-sync replacement integration reported a Mutagen daemon
  connection timeout. Its focused run had passed earlier with the same client
  changes. A later host CPU sample was 100%; that does not establish the timeout's
  cause. No full-suite pass is claimed.
- On an Ubuntu WSL filesystem, a separate process held the original file open,
  wrote to it after `renameat2(RENAME_NOREPLACE)` moved it to quarantine, and
  created a competing entry at its former name. Installing the proposed file
  with `RENAME_NOREPLACE` failed with `EEXIST`; the held writer's edit, the new
  competing entry, and the proposed replacement all remained intact. This is a
  single local-filesystem spike, not crash recovery or macOS/remote evidence.
- On the same WSL filesystem, a Linux write lease blocked a competing open for
  writing and could not be acquired with an existing writable handle or mapping.
  However, a separate process could still replace the leased pathname. A lease
  alone therefore cannot protect the destination identity during replacement.
- The recovery guide now asks the operator to preserve current and newer files
  before choosing what to restore, instead of directing an unconditional copy
  over both endpoints. The Windows conflict, recovery-guide, UI and CI runner
  tests passed: **119 passed, 7 platform skips**; targeted Ruff checks passed.
- A later Windows full run reported **2060 passed, 28 skipped** and failed the
  JUnit gate: this shell did not have the test Mutagen binary in its environment,
  so 20 required integration cases were skipped. This is not a full-suite pass;
  prepare the checksum-verified test CLI and rerun with `MUTAGEN_BINARY` set.
- A local Windows probe opened a temporary directory with `GENERIC_WRITE` and
  received success from `FlushFileBuffers` on its handle. This single API result
  does not prove that earlier rename operations survive power loss or establish
  supported behavior on other filesystems or access configurations.
- With the official checksum-verified Mutagen 0.18.1 CLI available, the full
  Windows run reported **2080 passed, 8 expected platform/disabled skips**. Its
  quality gate still failed: branch coverage was **4655/4920 = 94.61%**, below
  the required 95%. This is not a full CI pass; add meaningful missing coverage
  without weakening the threshold, then repeat validation. Since that run, the
  conflict inspector was simplified and the real pause test was extended; the
  full receipt predates these latest changes.
- A later isolated Windows integration regression synced a real file, paused
  its exact Mutagen session, terminated a child immediately after moving that
  file outside both roots, and restarted the daemon. The session remained paused;
  the moved original and the other endpoint still contained their data. This
  covers one process interruption, not the recovery protocol or power loss.
- Preview fingerprints and the post-consent preflight now bind the inspected
  device, file identity, directory chain and metadata as well as file contents.
  A same-content replacement of either endpoint invalidates the consented plan;
  replacement before plan preparation also invalidates the preview fingerprint.
  Windows resolver and UI checks passed **84 tests, 7 skips**; the WSL resolver
  file passed **63 tests, 10 Windows-only skips**. This does not close the later
  check-to-write race and does not enable manual writes.
- Backup payloads are now read through the inspected, bounded no-follow handles
  and their evidence must still equal the consented files. A regression swaps an
  endpoint for a different file with identical contents between preflight and
  backup; the prototype refuses without replacing the other endpoint. Recovery
  instructions also state that partial backups may be incomplete. Windows
  resolver, recovery-guide and UI tests passed **97 tests, 7 skips**; the WSL
  resolver passed **64 tests, 10 skips** before the guide-only wording change.
  The writer remains disabled: this does not close later replacement races,
  protect the backup directory against substitution, or implement crash recovery.
- The controller now captures the fingerprint before the user chooses and
  confirms a resolution, and preparation verifies it afterward. A UI/controller
  regression changes ALPHA during the confirmation prompt and confirms that no
  resolution is applied; Windows focused checks passed **98 tests, 7 skips**.
  Earlier external editor previews are not yet bound to this fingerprint.
- Configured full-project mypy passed **120 source files** after these changes.
  Running mypy against only the two edited modules produced two Any-return
  diagnostics on unchanged lines; the configured project invocation passed.
  A combined WSL resolver/UI test attempt did not collect the UI files because
  this WSL Python lacks PySide6; no Linux GUI pass is claimed.
- The gated POSIX replacement prototype now opens its entire directory chain
  with no-follow descriptors and verifies the chain again before replacement.
  Regressions reject an ancestor changed to a symlink after preview and one
  moved during the temporary-file write. Windows resolver, UI, recovery and CI
  policy checks passed **124 tests, 9 skips**; WSL as `nobody` passed **66
  resolver tests, 10 Windows-only skips**. Ruff and configured full mypy passed.
  Directory movement after the final check and path replacement by another
  process are still not atomically excluded. The public gate remains disabled.
- The consented plan also records the chosen backup directory's identity chain;
  replacing that directory before execution is refused. Focused Windows checks
  passed **125 tests, 9 skips**; WSL as `nobody` passed **67, 10 skips**; Ruff and
  full configured mypy passed. The directory is not yet pinned for the complete
  backup operation, so a later swap remains an unresolved race.
- The visible disabled-state explanation now says safe replacement and recovery
  are unverified, rather than asserting that a safe Windows approach is
  impossible. Windows resolver, conflict dialog, recovery, controller and CI
  policy checks passed **150 tests, 9 skips**; WSL as `nobody` passed **67, 10
  skips**. Ruff and configured full mypy passed.
- New, currently unconnected quarantine/install primitives exercise the intended
  namespace transition. On Windows, handle-bound moves and no-replace install
  preserved both the original and a competing process's newly created target.
  On WSL/Linux, no-replace moves preserved the competing target and detected a
  swapped original or replacement. Invalid component names, closed handles and
  hard-linked inputs are refused before moving the original. Focused Windows
  checks passed **153 tests, 16 skips** and WSL as `nobody` **74, 13 skips**;
  Ruff and configured mypy passed. These primitives are not yet wired to the
  user workflow and require a durable recovery journal, observer isolation,
  metadata handling, and actual platform acceptance before enabling writes.
- The newly available Local AI Hub supplied scoped source evidence, but its
  `solve` call timed out without a terminal fallback result and an Agent OS task
  contract was rejected by schema validation. No model output or Agent OS
  verification receipt is claimed.
- An isolated Debian container with Python 3.12.16 and the checksum-verified
  Mutagen 0.18.1 ran the full suite as `nobody`: **2093 passed, 14 expected
  skips**. The branch gate failed at **4667/4936 = 94.55%** (required 94.8%).
  This receipt predates subsequent source/test changes. The test checkout was a
  disposable HEAD-plus-local-diff copy, without the user's untracked Hub data.
- Review of the actual Czech demo dialog showed the disabled explanation below
  the initial scroll position. It now appears first; the focused dialog test and
  a new inspected offscreen capture passed. This is not native accessibility or
  macOS/Linux desktop acceptance.
- A cancellation test had previously returned at the disabled feature gate
  before reaching its dialog; the test now explicitly opens the gated prototype
  and verifies each of four cancellation paths. Additional exact-session tests
  reject a disappeared session after pause, resume, flush or reset.
- POSIX quarantine preparation now refuses changes in ownership, mode and
  accessible extended attributes. Native Linux tests cover differing and equal
  user attributes; the Darwin descriptor API has a synthetic contract test,
  not native macOS evidence. Apple documents that its attribute listing only
  includes accessible attributes; macOS ACL preservation, hidden attributes and
  concurrent metadata changes remain unresolved, so the public gate stays off.
  The current focused Windows suite passed **180 tests, 21 skips**; WSL as
  `nobody` passed **85 tests, 13 skips**. Ruff and configured full mypy passed.
- A separate Linux process kept a writable descriptor to the original and
  changed it after quarantine. The revised primitive detects that observed
  metadata/content change and stops before installing the proposed version;
  the newer original remains in quarantine and the proposal remains separate.
  A focused WSL run of this and five related cases passed. This does not rule
  out writes after the final check; a durable journal, retention and observer
  isolation are still required.
- A stronger separate-process case wrote the same number of bytes and restored
  the old modification time after quarantine. Metadata alone missed that edit;
  bounded descriptor-based hashing now detects it before installation. The case
  and six related Linux regressions passed on WSL as `nobody`. The final race
  window and writes after the helper returns remain unresolved.
- After additional metadata-change tests, the Windows focused suite passed
  **180 tests, 23 skips** and the WSL resolver suite **87 tests, 13 skips**.
  Ruff, formatting and configured full mypy passed. These remain prototype
  checks, not a passing full CI gate or an enabled conflict resolver.
- A refreshed Docker snapshot subsequently ran **2109 tests successfully, 14
  expected skips**, against Mutagen 0.18.1; branch coverage **4694/4966 =
  94.52%** failed the 94.8% gate. The snapshot predates the later open-writer
  and attribute-change checks, so it is not evidence for the latest candidate.
- A Linux-only recovery primitive creates a no-overwrite hard link to the held
  original via `/proc/self/fd` and retains quarantine. Native WSL tests as
  `nobody` verified refusal of an occupied or concurrently created target and
  correct identity when the quarantine name is swapped. This is not integrated
  into the UI, requires `/proc` and same-filesystem hard-link support, and does
  not establish durability or protection from continued writes. macOS and
  Windows recovery still need separate safe implementations. The WSL resolver
  suite passed **95 tests, 13 skips**, Windows resolver and CI policy checks
  passed **106 tests, 28 skips**, and Ruff plus configured mypy passed.
- A separate Windows local-NTFS recovery primitive now creates a non-replacing
  hard link using the held original's native handle. Tests verified an empty
  target, an occupied target, and a target created by another process, with
  both versions preserved. Unsafe relative components, alternate streams and
  embedded NULs are rejected. This requires a synchronous handle, pinned parent
  directories and denied write/delete sharing from its caller; it is not wired
  into the UI and is not proof of crash durability or non-NTFS behavior. Windows
  focused checks passed **112 tests, 28 skips**; WSL passed **95, 19 skips**;
  Ruff and configured mypy passed. See Microsoft's
  [NtSetInformationFile](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/ntifs/nf-ntifs-ntsetinformationfile)
  and [FILE_LINK_INFORMATION](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/ntifs/ns-ntifs-_file_link_information).
- The gated controller now checks a fresh complete session listing before
  preparing the action and repeats that check during native-conflict preflight.
  It rejects changed selected endpoints, overlapping local roots or backup
  folders, duplicate/stale sessions, direct hard-link aliases, and unknown or
  remote scopes. UI/controller regressions show a newly overlapping session is
  refused both before preparation and before backup, preserving both files.
  Tests exercised the gate explicitly; production writes remain disabled.
  This check is conservative for remote sessions, cannot establish mount or
  nested hard-link isolation, and does not prevent new sessions after checking.
  Session admission, verified pause and off-Qt-thread execution remain required.
  The experimental Windows quarantine helper now refuses differing or unreadable
  owner/group/DACL descriptors and any alternate stream on either file before
  moving the original. Seven targeted native Windows tests passed, including real
  NTFS streams and differing ACL inheritance. It does not preserve or verify
  SACLs, prevent concurrent metadata changes, or establish recovery durability;
  this helper is not connected to the disabled production writer.
  The Windows resolver/UI/CI test selection passed 150 tests with 28 skips;
  WSL resolver tests passed 108 with 23 skips. Ruff and mypy passed for the
  changed resolver files. These are not end-to-end Mutagen acceptance tests.
  The current focused Windows resolver/controller/CI checks passed **146 tests,
  28 skips**, and WSL resolver checks passed **108 tests, 19 skips**; Ruff and
  configured mypy passed. These checks do not prove full platform acceptance.
- The shared audit writer now rejects a short operating-system write instead of
  reporting a complete record. An injected short write through the conflict
  service stopped before either backup or source file was modified; the focused
  writer and integration regressions passed. A partial audit line may remain and
  this JSONL log is not a crash-recovery journal.
- A subsequent append now refuses a nonempty audit file without a final newline
  before rotation or write. Regressions preserve the incomplete file and confirm
  that the conflict prototype stops before modifying sources or creating backups.
  The check is not atomic against another process and does not validate earlier
  JSON records; it does not make the log a recovery journal.
- Audit appends additionally reject replacement of the checked file by another
  inode. POSIX no-follow/nonblocking opens refuse a symlink swapped in at either
  open; both variants passed in the Python 3.12 Docker container. The focused
  Windows project/conflict/audit suite passed **189 tests, 26 skips**, and the
  Docker audit suite passed **18 tests**. Parent-path changes, concurrent writes
  to the same inode and interrupted record repair are not yet serialized; this
  audit log still cannot serve as the conflict recovery journal.
- The configured Windows static checks passed, including Ruff, mypy, Markdown,
  strict MkDocs, generated-reference freshness, and source checks. MkDocs created
  the ignored `site/` output; the check does not validate the live writer.
- Docker reported a Linux server, but `python:3.12` was not present locally and
  a pull of `python:3.12-slim` produced no output for over 20 seconds before it
  was interrupted. No Docker test of this candidate is claimed.
- Local AI Hub coordination is available in this session. Its active
  consolidated plan still marks `task_f3_repo_scope` blocked; do not treat the
  file-local notes here as a completion receipt.

## Historical resumed snapshot — 2026-12-01

- Checkout: `master` at `8bb3142a639b69368b227f2b4441a674b4a6c5ba`, three
  commits behind `origin/master`. Existing dirty and untracked work was
  preserved. No commit, push, or release was made.
- `uv run --locked python scripts/ci/run_static_checks.py` passed, including
  Ruff, formatting, mypy, generated settings reference, Markdown, strict MkDocs,
  and source/Qt checks. `git diff --check` passed (Git emitted only CRLF/LF
  normalization notices).
- The Windows full runner reported **2,206 passed, 49 skipped**, but exits
  unsuccessfully because branch coverage is **91.46% (4,913/5,372)** versus the
  required **95%**. The production-write gate remains false. This is not a full
  acceptance pass.
- Real Mutagen/Windows recovery tests now exercise external resume and new
  overlapping-session attempts before installation, during installation, and
  after the original is quarantined. These tests demonstrate retained recovery
  material and selected-winner convergence for the tested schedules; they do
  not prove safety for every schedule or exclude other Mutagen clients.
- Current follow-up: the 10-case real Mutagen race selection passed **10/10**
  on rerun; its first run had 9 passes and one `MutagenCommandError` with a Go
  runtime stack while creating the post-quarantine observer. The isolated case
  and full selection both passed on rerun, so the first failure is
  non-reproducible so far and remains unexplained. Manual-conflict UI/dialog
  regression tests passed **49/49**. Treat these as targeted evidence, not the
  full platform gate.
- The Linux full runner in a disposable Python 3.12 Docker container completed
  **2,181 passed, 75 skipped**, but failed coverage: **16,736/17,932 lines =
  93.33%** (required 95%) and **4,848/5,372 branches = 90.25%** (POSIX target
  94.8%). The runner also initially rejected two Windows-only race parametrized
  skips missing from the exact `linux`/`darwin` allowlists. Added a regression
  test and those two precise IDs to the POSIX allowlists only; `test_ci_runner.py`
  passed **27/27**, and the existing full-run JUnit now validates as **2,256
  tests, 0 failures, 0 errors, 75 policy-approved skips**. The full runner has
  not been rerun after this allowlist fix; coverage remains a real failure.
  The container's POSIX report counts the unexecuted Windows-only recovery and
  installer branches, including **0/160 branches** in
  `conflict_recovery_windows.py` and **0/24** in `manual_resolution_windows.py`;
  platform-aware coverage accounting or additional cross-platform branch tests
  remain necessary.
- Mutagen documents that its daemon is per-user, session-management commands
  dispatch through that daemon, and commands can automatically start it. A
  pause persists until a resume command, so the app's pause plus repeated
  listing checks are not an atomic admission lock against another CLI client.
  See [Mutagen daemon lifecycle](https://mutagen.io/documentation/introduction/daemon/)
  and [session pause/resume](https://mutagen.io/documentation/introduction/getting-started/).
  Keep manual writes disabled until an enforceable host-wide/session-wide
  exclusion mechanism covers the complete journaled install and recovery
  operation, and its race/failure behavior is proven on each supported OS.
- At this snapshot, the Windows and POSIX coverage gates were still failing.
  The failures below are historical and are superseded for release-candidate
  coverage by the hosted checks recorded next; retain them as diagnostic history.

## Post-release candidate evidence — 2026-12-03

- Release `v9.8.0` points to `97257f0a006da6d51db4d468fb35ac791e6e1810`; its
  release workflow [47202634119](https://github.com/Harfusha/MutaUI/actions/runs/47202634119)
  passed Windows, Ubuntu, macOS ARM64, macOS Intel, canonical four-target
  coverage and publish.
- Post-release master candidate `4d14f5b78c036244f4109fc99daa813eabf8d245`
  passed all configured platform, packaging and canonical coverage jobs in
  [run 47220386352](https://github.com/Harfusha/MutaUI/actions/runs/47220386352).
  The documentation follow-up at `4f89d7aba3f31d42ab685c0dcaa13efc23d997e6`
  passed the same checks in [run 47225378671](https://github.com/Harfusha/MutaUI/actions/runs/47225378671).
  These hosted receipts supersede the earlier local coverage failures for
  candidate CI acceptance; they do not prove manual-conflict safety.
- `MANUAL_RESOLUTION_ENABLED` remains `False`. Pausing and rechecking the
  per-user Mutagen daemon is not an atomic admission lock against another CLI
  client. Do not enable writes until an enforceable exclusion and recovery
  protocol is proven on each supported OS.
- Remaining acceptance: native GUI/accessibility review; macOS native
  manual-conflict acceptance; enforceable concurrent-client exclusion; an
  independent Support Bundle privacy review; external Mutagen/SSH acceptance;
  and a real sanitized Session Doctor incident. Docker/WSL observations remain
  supplementary to native platform acceptance.
