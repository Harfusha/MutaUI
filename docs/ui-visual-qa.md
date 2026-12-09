# UI screenshot and visual QA

`scripts/gui_capture.py` renders the offline demo without executing Mutagen CLI commands. It captures the navigation pages visible in the requested Basic/Advanced mode. Use the [locked development environment](developer/build-and-release.md).

## Capture one page set

```sh
uv run --locked python scripts/gui_capture.py ui-preview/light-cs-advanced-1_25x --theme light --language cs --mode advanced --scale 1.25
```

Theme, language, mode and scale are explicit CLI options. Supported scales are 1, 1.25, 1.5, 2 and 3.2; `--window-width` and `--window-height` set logical dimensions. The script sets `QT_SCALE_FACTOR` from `--scale`, so an environment-only scale override is not sufficient. On Windows, `gui_preview.cmd` passes explicit scales of 1, 1.5, and 2 with Advanced mode to capture all navigation pages.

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
