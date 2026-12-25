# MutaUI roadmap

## Current priorities - 25 Dec 2026

- **Done locally:** 10.2.4 source `0426d65`, exact local installer, portable executable, ZIP; native packaging and both packaged self-tests passed. 91 relevant Qt checks (including blank endpoint). Prior artifacts preserved. This is not a public release or installation.
- **Prepared in source, not packaged:** Windows candidate 10.2.5 includes the three UX/profile slices below through `967ba00`. Build from the prepared versioned source using the existing Python 3.12 environment, with separate versioned output and work directories; preserve 10.2.4. No package, installation, tag or public release yet.
- **Done in source after that build:** Settings → Mutagen CLI can reopen setup after the first run. If Mutagen is missing, its setup page offers the executable picker and installation guide together; checking the binary becomes available after choosing it. Finishing setup also updates the visible release-check preference. Just opening setup does not run a command, open a website, or write settings. Demo Settings cannot launch live setup. 74 focused Qt/controller checks passed, including Czech and English keyboard re-entry, missing CLI, and saved preference visibility.
- **Done in source:** new forwarding sessions in Basic mode now honor the same Unix socket defaults from a saved connection profile as Advanced mode. The normal Basic form remains compact; selecting a profile with socket settings reveals just the relevant section, with the values editable and reflected in the command preview. Switching to a plain profile clears the settings. The overwrite review stays intact. The socket dropdowns use the available form width, preventing truncated Czech choices. 130 focused profile/session/socket checks passed; Czech actual Qt layout viewed offscreen. No live CLI/SSH or session creation.
- **Done in source:** selecting a saved sync profile now keeps custom file detection values (including non-preset polling intervals and scan mode), displays a separate saved detection choice and uses its exact arguments. Unsupported defaults, such as advanced per-endpoint permissions, are listed with their stored values and a native YAML project route. Review remains disabled unless the user chooses supported settings only; the original profile is not changed. The warning/choice resets when switching profiles. Both Basic and Advanced behave consistently; 158 focused profile/session/configuration checks passed and Czech Qt layout was reviewed offscreen. No live CLI/SSH or session creation.
- **Next:** consider extending supported native sync profile fields in the creation form, using existing native CLI capability checks (the current form explicitly marks unsupported fields). Review conflict resolution, task progress and recovery with keyboard navigation and both languages. Check native first-use separately from offscreen controls; do not claim a live remote session from demo.
- **Waiting:** native visual installer/startup acceptance and public release workflow remain distinct; verify current artifact before any publication. Record verified source/build/runtime separately and reconcile this roadmap after each completed slice.


This page lists product work that can still change behavior. Local development
has no approval or verification gates.

## Current product boundary

Manual conflict resolution currently supports local/local conflicts in
`two-way-safe` (either winner) and `one-way-safe` (ALPHA only) on Windows
and Linux. It rechecks the exact conflict, rejects known overlapping
sessions, atomically replaces one copy, and verifies Mutagen convergence. Independent
Mutagen clients are not globally locked; close clients that can touch the paths
before use. On macOS, for unknown modes and for remote endpoints, conflicts remain read-only.

## Agent access

The optional MCP server now covers diagnostics, settings, configuration, projects,
profiles, event history, bounded approved log reads, portable bundle import/export,
ignore conversion and explanation, local and SSH conflict inspection, and replacement
and project-action recovery. Keep each write behind user elicitation and the same
exact-target/freshness checks as the corresponding MutaUI workflow. A dedicated
console release transport is available through `build_mcp.cmd`. Remaining limits:
automatic conflict-recovery journal replay still needs operator review of affected
files. `get_resource_history` reads persisted GUI CPU/RAM samples; it cannot report
an instantaneous live process sample from the separate MCP process.

## Latest development and remaining work (24–25 Dec 2026)

- The immutable local Windows 10.2.3 candidate was built from `96d6923`: installer, standalone, and portable bundle verified, both packaged GUI self-tests passed. No installation, tag, or public release. Public latest was verified as v10.2.0 (20 Dec 2026).
- The separate local 10.2.4 build contains the blank native sync/forward endpoint fix `c956d5e`, verified with 85 project/action checks and six focused offscreen Qt checks. Neither the 10.2.3 nor 10.2.4 package contains the later setup changes above.
- Completed source UX improvements: recover invalid SSH profile edits, reset obsolete CLI onboarding results, preserve ignore-preset drafts, keep the diagnostic refresh dialog recoverable, and explain empty portable-import selections. The last two fixes are `8989b1c` and `b0e3d7e`.
- Remaining practical acceptance: exercise the installer and native Windows first-run UI, then connection/profile onboarding, portable import/export, and recovery with synthetic sessions. Check Linux and macOS where available; do not imply macOS conflict mutation support.
- Prioritize a clear ordinary workflow (connect, select endpoints, inspect conflict, resolve where supported) over adding new feature scope. Keep action text, empty/loading/error states and keyboard navigation consistent. Existing operator consent for destructive sync remains meaningful; avoid adding routine development gates.
- Conflict Inspector distinguishes same-named sessions in the filter and table by their exact native identifier; selection remains tied to that identifier. 46 focused offscreen conflict dialog checks pass; no live SSH or sync operation performed.

- External conflict comparison now keeps exactly one owned diff process and its read-only temporary copies alive until it finishes. Fetch/Compare are disabled with Czech/English guidance during that time; a new comparison uses fresh private temporary input without overwriting an earlier copy. The chosen conflict is rechecked after the file picker. 55 focused offscreen conflict dialog and local-copy checks pass; no SSH or external application was launched.

- Onboarding now persists settings before closing. A write failure retains the selected executable and startup-update choice, leaves the wizard open, and displays a Czech/English inline correction and Finish retry; memory still changes only on a successful write. 31 focused onboarding checks pass (including corrected old test stand-ins for the existing CLI reset behavior), without a native CLI or daemon operation.

- Native project YAML editor protects unsaved drafts on Close, Escape and window close (Czech/English confirmation, default Keep Editing). Canceling a close leaves an active preview and its chosen text intact; only explicit discard closes with unapplied changes, while untouched files and confirmed saves close normally. 27 focused project-editor checks pass offscreen with synthetic files; no native CLI/SSH/sync operation or installer change.

- Conflict advice now saves before closing its editor. If policy validation or a disk write fails, the rule list and enable choice remain editable and the active policy remains unchanged. 50 focused offscreen conflict dialog checks pass; no conflict was resolved or native sync operation performed.

- New/Edit Connection Profile validates and persists before closing. A write or profile-store rejection keeps every field and default editable for an explicit retry. Stale disk data still cannot be overwritten; the draft remains open with Czech/English copy-and-reopen guidance. All 35 profile checks and 4 targeted main-window profile checks pass offscreen on synthetic stores; no CLI, SSH, sync or installer operation.

- Global YAML reload now preserves unsaved drafts by default, requiring explicit discard only for changed loaded source; same/new path, CZ/EN, unchanged CRLF, stale consent and existing async recovery were covered by 38 focused offscreen checks. Session summaries also retain the fresh status after refresh. No real CLI, SSH, sync or installation.

- Release state: the existing 10.2.4 installers and portable artifacts remain unchanged. The source-only improvements above are not installed or published. Keep local untracked state outside any future package and distinguish its exact build from later source changes.

## Run

Use `uv run python app.py --demo` for synthetic sessions or `uv run python app.py`
for the installed Mutagen CLI.
