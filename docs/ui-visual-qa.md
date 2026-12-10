# UI screenshot and visual QA

`scripts/gui_capture.py` renders the offline demo without executing Mutagen CLI commands. It captures the navigation pages visible in the requested Basic/Advanced mode. Use the [locked development environment](developer/build-and-release.md).

Each run gets a temporary MutaUI profile. On Windows, if Qt's offscreen backend finds no font families, the script registers local Segoe UI and Consolas fonts before creating the window. If Windows fonts are unavailable, it reports an error instead of saving unreadable captures.

## Capture one page set

```sh
uv run --locked python scripts/gui_capture.py ui-preview/light-cs-advanced-1_25x --theme light --language cs --mode advanced --scale 1.25
```

Theme, language, mode and scale are explicit CLI options. Supported scales are 1, 1.25, 1.5, 2 and 3.2; `--window-width` and `--window-height` set logical dimensions. The script sets `QT_SCALE_FACTOR` from `--scale`, so an environment-only scale override is not sufficient. On Windows, `gui_preview.cmd` passes explicit scales of 1, 1.5, and 2 with Advanced mode to capture all navigation pages.

Add `--dialogs` to also capture New Sync, New Forward, Quick Navigation, the Troubleshooter, and Support Bundle. The dialogs open on synthetic data without submitting changes.

Add `--session-states` for the Overview's Forwarding tab and a selected session on each session page. Use those captures to check the action order and the full detail card.

## Capture the matrix

```sh
uv run --locked python scripts/capture_ui_matrix.py ui-preview/matrix
```

The current matrix has **20 cases**, covering every pair of dark/light theme, English/Czech, Basic/Advanced mode and 100/125/150/200/320% scale. The 320% cases use a 1200 × 675 logical viewport, representing 3840 × 2160 physical pixels. This is pairwise coverage, not all 40 possible combinations.

Inspect the resulting PNGs for clipped text, overlapping controls, scroll behavior, long English/Czech labels, keyboard focus and readability. Captures alone do not establish visual or accessibility acceptance; verify keyboard and native desktop behavior interactively as well. Record the platform, commit and inspected cases with any UI PR.

## Check a compact window

Use a 720 × 520 logical window to inspect wrapped settings navigation, independently scrolling navigation/content, and table overflow:

```sh
uv run --locked python scripts/gui_capture.py ui-preview/compact-cs-dark --theme dark --language cs --mode advanced --scale 1 --window-width 720 --window-height 520
```

This supplements the scale matrix. It does not represent every supported desktop
size or replace native keyboard/accessibility review.

Use actual application captures for the [screenshot gallery](screenshots.md); synthetic mockups do not show the implemented UI. Keep temporary matrices out of the repository unless specific reviewed images are being adopted as documentation assets.

## Review dialog states

At compact size, check both themes and languages through selection, filtering, previews, validation errors, disabled actions, cancellation, and keyboard focus. Let Qt settle after showing a panel or changing the selection before judging its geometry. Check that the labels and action buttons remain visible after wrapping.

Use the isolated demo and disposable project/YAML fixtures for capture. The dialog sweep includes creation and session settings, onboarding, navigation, profiles and OpenSSH, ignore rules, project creation and management, diagnostics and support, import, and conflict and replacement recovery. Use the focused GUI tests for action boundaries that require mocked CLI responses, permissions, or failures. Native file pickers, tray, and screen readers require the target desktop.

For a Windows check with real sessions, start the normal `app.py` entry point with a disposable `MUTAGEN_CONTROL_CONFIG_DIR` and `MUTAGEN_DATA_DIRECTORY`. At the minimum workspace size, check that Save Settings stays visible, a loaded Global YAML file does not create horizontal scrolling, and healthy Diagnostics keeps its investigation buttons in view. Shrink the onboarding wizard and confirm its content can scroll while Next and Finish stay visible.

On Windows, open a Sync or Forwarding session in the portable build and press `Alt+D` from the session table or search field. Check that the detail scrolls into view, gets a visible focus outline, and accepts keyboard text selection. With Narrator enabled, use [Speech Recap](https://support.microsoft.com/en-us/accessibility/windows/narrator/chapter-2-narrator-basics) to verify that the announcement includes the selected session name and status. Repeat with disposable sessions and a separate app profile.
