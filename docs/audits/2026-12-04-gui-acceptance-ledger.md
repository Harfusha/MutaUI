# MutaUI – GUI and workflow acceptance ledger

> Dated evidence only. Current outstanding work is maintained in the [live project plan](../roadmap.md).

Baseline master: 5768ead3ec651d77382f1e6679ef21dc8a54f25f (2026-12-04). Earlier detail-navigation patch is based on f5b87d5 and applies to this baseline. Tested in disposable Git archive, no live checkout writes, desktop focus, native daemon, SSH, project hooks, or production data. Screenshots render actual Qt widgets (offscreen), not mock illustrations.

## Coverage and evidence

- 32 page matrix cases (basic and advanced × EN/CZ × light/dark × 100/150/200/320% Qt scale). 256 individual page renders: 5 basic and 11 advanced routes per theme/language/scale pairing. 7168 visible-widget/control observations. Qt button sizeHint heuristic: 0 textual buttons narrower by >3 px; this does not establish screen-reader compliance.
- 336 dialog renders (21 variants × 16 theme/language/scale combinations), 2464 control observations; 336/336 render successes. 48 onboarding captures (three steps × 16 combinations). Dialogs rendered using expected logical geometry (screen-aware dialogs would otherwise be clamped by Qt's offscreen 800×800 physical synthetic screen, e.g. 250×250 at 320%); native display remains unverified.
- 60 state renders (empty, stale rows, offline, partially fresh, synthetic loading, error × EN/CZ × Overview, Sync, Forwarding, Diagnostics, Endpoints). State fixtures use stale timestamps rather than demo mode's automatic freshness; loading presentation is synthetic, not an actual CLI poll.
- 942 existing GUI, workflow and localization tests collected in 32 test modules. Initial long run: 941 passed, 1 AST locale test failed because I modified the isolated source during the run while the test process retained the old catalog. The failing locale test passes when rerun against a pristine exact baseline. This is not a single 942/942 run; 942 distinct baseline tests observed passing across the original run and isolated rerun. One existing runpy warning.
- First + second patches combined 19/19 focused cases, third patch 4/4 focused cases. Locale AST gate passes on the combined candidate after endpoint tooltip and unnamed-session fallback translations were added. Broad post-patch impacted suite: 152/152 passed (54.05s), see final-qa-log2.txt. Additional mainwindow/snapshot/diagnostic regressions 16/16 (8.87s); final copy grammar regressions 7/7 (8.53s). Fresh archive applied all four patches in order; resulting source/test file SHA256 hashes match the tested candidate. No claims of release/physical acceptance.

## Page-by-page review and interaction coverage

| Route | State / functional witness | Result / issue |
|---|---|---|
| Overview | Demo session metrics, severity, fresh/stale/partial/offline and empty, graph cards | Renders in both modes and themes. INFO-only findings historically looked red in Diagnostics while dashboard showed 0 issues; fixed severity summary. Focused offscreen regression verifies the RAM graph remains reachable by vertical scrolling at `QT_SCALE_FACTOR=3.2`; native display remains unverified. |
| Sync | Selection, detail, filters, empty, errors, local paths, wizard/basic/advanced, safe mode warning | F-01, F-02, F-03, F-04. Native mutating actions not invoked. |
| Forwarding | Selection, detail, filters, empty, error, source/destination, Unix socket overwrite confirmation | F-01/F-03/F-04; simulated safety tests, no port binding. |
| Action History | Event panel, persisted raw log view/export/purge tests, filter/find and clearing | Recognized app-owned startup messages are localized in the view; stored records and exports keep original text. |
| Daemon | Running, offline, unavailable, startup registration display | Demo only; no actual start, stop, registration. |
| Settings | Appearance/language, CLI, behavior, YAML, connection profiles, ignore presets, projects, portable import/export, About, sections | Rendered and manager dialogs exercised; some controls intentionally require native capabilities. |
| Monitoring | Charts, tabs, period, CPU/RAM/disk/network graph axes | Visual matrix success; resource metrics synthetic. |
| Diagnostics | INFO/warning/error, snapshot truthfulness, conflict inspector, recommendation policy, support bundle, replacement recovery, troubleshooter | F-05 severity copy, no manual conflict writes enabled. |
| Alerts | Resource limits, recovery policy, release checks | Visual render and tests; no outbound network/release action. |
| Endpoints | Selected endpoint details, empty/stale/partial state and metadata | Rendered; ALPHA/BETA native terms retained, wizard/detail copy improved. |
| Servers | Group list, filters, action scope | Demo render + tests; no native host access. |

Dialog variants: create-sync basic/advanced; create-forward basic/advanced; navigator; connection profiles; ignore presets/conversion; conflict inspector/recommendations; performance tuning; valid portable preview; project create/action/viewer/manager/YAML editor; empty interrupted replacement recovery; SSH profiles; support bundle; empty troubleshooter. Onboarding has 3 separately captured pages. Additional dialogs produced inside existing workflow tests are covered at test level, not all possible nested QMessageBox/file picker native variants were visually captured. The invalid bundle fixture was correctly rejected before the preview in production code; valid bundle preview rendered in all matrix cases.

## Findings

| ID | Severity | Reproduction and evidence | Status |
|---|---|---|---|
| F-01 | P1 usability | 320% Sync/Forward `Show details · Alt+D` historically focuses Session settings while detail starts off viewport (Sync y=682, Forward y=558 vs viewport height 522; both no detail focus). Screenshot before/sync.png. | FIX patch 1: actual keyboard-focusable selectable detail label, scroll toward detail top. Tests cover EN/CZ×Sync/Forward. |
| F-02 | P2 onboarding | Sync create wizard offered local folder picker only for ALPHA and BETA remote-looking placeholder. Both endpoints can be local; users may think ALPHA always source. Accessible names of identical Browse buttons must distinguish endpoint. | FIX patch 2: browse both, cancel keeps value, native endpoint A/B labels with direction determined by mode, EN/CZ tooltips accessible. Screenshot dialogs-geometry/dark-cs-3.2/create-sync-advanced.png. |
| F-03 | P1 misleading state | Empty retained/no native confirmation (offline) displays “No sync sessions yet” and “Create first sync session”; row signature does not change between stale and verified-empty. Evidence states-5768ead/en-offline-sync.png and native empty-state path. | FIX patch 3: authoritative per-kind status check on every snapshot even unchanged rows; unavailable/checking messaging, hide first-session action until list known. EN/CZ×2 tests verify transition out/back. Screenshot states-final/en-offline-sync.png. |
| F-04 | P1 readability/localization | Empty description was 35px high but its actual width required 68px; English and Czech visibly clipped even 1200×675. Detail showed untranslated Reset History/Terminate Session; compound dynamic Issues/Total untranslated. Parent review of initial keyboard jump found selected context missing after scroll. | FIX patch 3 layout policy + patch 1/2 language and session identity/status at top of detail. Final 320% detail top Sync y=78 / Forward y=97 (viewport 522), focused. See final-selected/sync-logical.png and states-final/cs-empty-sync.png. |
| F-05 | P2 misleading severity | Default DEMO dashboard 0 issues and 100% health while diagnostics displayed a red warning count for intentionally paused INFO finding. | FIX patch 2; informational notes explicitly say no errors/warnings; INFO blue, warning amber, error/critical red. Stale suffix retained and stale info amber. Two EN/CZ regressions. |
| F-06 | P2 consent UX | New project creation checkbox active before preview; Create stays blocked but user may grant stale consent prematurely. Screenshot dialogs-5768ead/dark-cs-1/project-create.png. | FIX patch 2: only a successfully validated current preview enables consent; editing resets/disables it. Regression tests valid, edit invalidation. |
| F-07 | P2 layout | Advanced settings pages, graph cards and detail stack require vertical scrolling at 320%; side nav bottom group also scrolls. A 720×520 offscreen window exposed horizontal navigation clipping: 216px content in a 154px viewport while the horizontal bar was disabled. | FIXED in `4ea646aa69398e283ae83a7d172b1d1fd5293f82`: show the horizontal bar when needed. Regression verifies the selected route remains vertically visible and any horizontal overflow has a visible scrollbar at normal and 320% scale. Full `test_mainwindow_flows.py`: 467 passed. Native ergonomics/accessibility remains open. |
| F-08 | P3 copy/log localization | Czech Action History previously showed English “Application started (DEMO mode)”. Native session identifiers, unknown event strings and code values remain unchanged. | FIXED for recognized app-owned startup messages: view localizes them after language changes; stored records, search/export source and exported text remain raw. Regression verifies Czech display and raw export. Unknown/external event strings remain as authored. |
| F-09 | P3 language polish | English count grammar “1 findings”, “1 forwarding sessions”, “1 affected session(s)”; no semantic error. | FIX patch 4: normal singular/plural counts; seven focused tests passed, including existing diagnostics assertions and one/zero/multiple session views. |
| F-10 | Acceptance boundary | Native CLI, macOS/Linux, live SSH, actual daemon lifecycle, screen reader/tray behavior, actual 4K/320 monitor and native dialog chrome not proven by offscreen renders. `conflict_resolver.py` also keeps manual writes feature-gated off: identity-conditional atomic replacement and interruption recovery are not proven on any supported platform. | OPEN real hardware/OS and integration evidence; no production claims. Manual conflict writes remain disabled until a platform-specific safe replacement and recovery path has exact regression and acceptance evidence. |
| F-11 | P2 privacy | Safe Diagnostics previously copied custom kernel release and Mutagen version suffix verbatim after syntax-only checks; custom strings could carry machine/user labels or IP-shaped values. | FIX: OS family is enum-limited; exact OS release and Mutagen version are redacted; only Mutagen-version presence is reported. App/Python/Qt numeric cores retained, suffixes removed. Synthetic sentinel tests cover custom labels and IP forms. |

## Patch integration

All four patches are integrated in code commit `d5e1687fc073c453cce0abbeac7626220572cc30`, based on `5768ead3ec651d77382f1e6679ef21dc8a54f25f`. Git-normalized source and test files match the separately tested `verify-final-5768ead` candidate; raw SHA-256 differs only where the two Windows checkouts use different line endings.

Patch provenance, applied in this order:

1. `mutaui-session-details-ux.patch`
2. `mutaui-comprehensive-qa-5768ead.patch`
3. `mutaui-empty-state-qa.patch`
4. `mutaui-count-copy-qa.patch`

Exact-commit Windows validation for the integrated UI fixes: 3,879 passed, 86 platform-specific skips, 0 failures; line coverage 96.91%, branch coverage 95.02%, on `d5e1687fc073c453cce0abbeac7626220572cc30`. After F-08 localization, the full Windows suite passed on exact code commit `2a77cc8b3268b05c1b30834b40ec190f253d9174`: 3,880 passed, 86 skipped, 0 failures out of 3,966 collected; line coverage 97.52% (23,545/24,144), branch coverage 95.02% (7,349/7,734). The JUnit and coverage artifacts are in `mutaui-windows-f08-full-run2/`. Focused F-08 and purge regressions passed 5/5; static, typing, formatting, strict documentation build and source checks passed on the code and test-double changes. This evidence does not establish native Linux/macOS, hardware, assistive-technology or release acceptance. No deployment or release action was performed.

Manual conflict writes remain disabled: the current source explicitly has no supported platform with proven identity-conditional atomic replacement or recovery after interruption. Any future enablement also needs fresh safety acceptance, including exclusion of overlapping Mutagen clients. The 86 skips include POSIX-only behavior and the intentionally disabled manual-write scenario.

## Privacy re-review and sanitized incident boundary

Independent source/docs/synthetic-fixture review ran on `45810c26f733633443ff4c90c43d6a4b721e107a`; it found F-11, now fixed in `bd3c49ab0db62d86d4b9a398afdd57d7c220de8e`. Review used no private logs, credentials, or runtime profile data; it is not legal certification. Safe Diagnostics can be exported locally from a real snapshot without including raw event or error text, identifiers, paths, or exact OS/Mutagen versions. The allowlist report alone is not independent ground truth for a specific incident. A real incident comparison remains externally blocked until an operator supplies a short locally sanitized account of observed symptoms and expected outcome, with no raw logs or identifiers.

Current-source review on `99e5ffbbb2e9fd8528172df6500e38d255acbd5b` also checked Support Bundle behavior: the full snapshot preview uses the same captured payload later exported and shows truncation; saving it requires a separate warning confirmation. Raw event and monitored-log text default off, require explicit opt-in and a second warning. All exports go to a user-selected local path. Synthetic tests cover these routes; no actual incident or private log was inspected.

## WSL2 Linux synthetic validation

Exact candidate `bd3c49ab0db62d86d4b9a398afdd57d7c220de8e` passed 163 tests with 23 Windows-only skips and no failures in WSL2 Ubuntu, Python 3.12.16. Scope: `test_insights.py`, `test_session_doctor.py`, `test_conflict_resolver.py`, `test_conflict_resolver_boundaries.py`, `test_diagnostics_workflow.py`, and `test_real_mutagen_safe_report_export_uses_isolated_cli_snapshot`. The last case used the existing SHA-verified Mutagen 0.18.1 archive (`7735286c778cc438418209f24d03a64f3a0151c8065ef0fe079cfaf093af6f8f`) and its own temporary daemon/config/profile. Pytest basetemp was under WSL `/tmp`; project source was read from the existing checkout. No dependency install, user daemon, external SSH, live incident data, or visible native desktop was used. This is supplementary WSL evidence, not native Ubuntu/Fedora packaging or GUI acceptance.

Evidence folders: `matrix-5768ead/` (page screenshot + control JSON), `dialogs-geometry/` (dialog matrix), `states-5768ead/` (before empty/offline), `states-final/` (after), `final-selected/` (actual corrected keyboard jump), `audit-collection.txt`, `audit-junit.xml`, `audit-pytest-log.txt`, `final-qa-log2.txt`, `mutaui-wsl-privacy-final-bd3c49a/`. All fixtures isolated; screenshots are synthetic demo content.

## Current master checkpoint after v9.8.0

Historical master candidate `99e5ffbbb2e9fd8528172df6500e38d255acbd5b` passed hosted Checks #213 (`47328637086`): dependency/security/YAML/secret checks, static checks and full test suites on Windows, Ubuntu 24.04, macOS 15 ARM and Intel, plus canonical four-target coverage. Ubuntu AppImage/DEB, Windows package/install/upgrade/rollback, and both macOS DMGs were built and verified. This was the prior source/package checkpoint, not a release.

Current master candidate `8fccc6ad774dab44cc02ebb592544451b0b3bef2` passed Checks #216 (`47340732191`): dependency/security/YAML/secret checks, static checks and full test suites on Windows, Ubuntu 24.04, macOS 15 ARM and Intel, plus canonical four-target coverage and package verification. This is a source/package checkpoint, not a new release. Hosted/offscreen checks do not prove physical accessibility, sleep/wake, screen-reader, independent usability, hardware performance, or soak acceptance.

On this exact candidate, the 320% offscreen dashboard-scroll regression and bounded Windows atomic-replace regression are included in the platform suites and passed. Manual conflict disabled copy explains competing-client file replacement/session resume risks, unverified recovery, and external resolution. Manual writes remain disabled: no supported platform proves identity-conditional atomic replacement or overlapping-client exclusion.

The published unsigned v9.8.0 acceptance remains the separate tag receipt recorded in the completion plan; this master checkpoint is not a new release. Remaining external gates: operator-sanitized incident ground truth, native Linux distro/file-manager acceptance, physical Windows/macOS/Linux accessibility and usability, operator-owned SSH/SFTP/network matrix, reference hardware, and soak.
