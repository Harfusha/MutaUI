# Actual UI screenshots

These images were captured on **2026-12-09** from the v9.8.0-based Windows
master preview with Qt's offscreen backend, using locked Python 3.12 / PySide6
6.8.3 dependencies. The source was the working tree based on commit
`2885837112f066bf55535883eee247c0e4af8639`. The capture script used an isolated
temporary profile and the offline demo, with no Mutagen CLI commands.

The Overview, selected Sync and Forwarding sessions, and both creation dialogs
were refreshed on **2026-12-10** after the session layout update. The new
Forwarding tab uses the same offline demo and capture settings.

Settings, Diagnostics, and the creation and navigation dialogs were refreshed
again on **2026-12-10** after the dialog polish. The Support Bundle capture
shows the default safe export preview.

The demo session data is synthetic and session-changing actions are disabled. The
page images use **Advanced mode, 100% scale, and a 1380 × 900 viewport**. They
cover all 11 navigation pages, with a second Overview capture to show the other
theme and language. A separate offscreen matrix rendered 20 pairwise
theme/language/mode/scale cases from 100% to 320%, plus a 720 × 520 compact-window
capture. Three representative 320% Overview, Sync, and Settings screens were visually
inspected; this does not establish native accessibility acceptance.

| Screen | Theme and language |
| --- | --- |
| ![Overview in English with the dark theme](assets/images/actual-ui/overview-en-dark.png) | Overview — English, dark |
| ![Overview in Czech with the light theme](assets/images/actual-ui/overview-cs-light.png) | Overview — Czech, light |
| ![Forwarding sessions inside the Overview](assets/images/actual-ui/overview-forwarding-en-dark.png) | Overview, Forwarding tab — English, dark |
| ![Sync sessions in English with the light theme](assets/images/actual-ui/sync-en-light.png) | Sync — English, light |
| ![Forwarding sessions in Czech with the dark theme](assets/images/actual-ui/forward-cs-dark.png) | Forwarding — Czech, dark |
| ![Action history in English with the dark theme](assets/images/actual-ui/history-en-dark.png) | Action History — English, dark |
| ![Daemon controls in Czech with the light theme](assets/images/actual-ui/daemon-cs-light.png) | Daemon — Czech, light |
| ![Application settings in English with the dark theme](assets/images/actual-ui/settings-en-dark.png) | Settings — English, dark |
| ![Monitoring graphs in Czech with the light theme](assets/images/actual-ui/monitoring-cs-light.png) | Monitoring — Czech, light |
| ![Diagnostics in English with the light theme](assets/images/actual-ui/diagnostics-en-light.png) | Diagnostics — English, light |
| ![Alerts in Czech with the dark theme](assets/images/actual-ui/alerts-cs-dark.png) | Alerts — Czech, dark |
| ![Endpoints in English with the dark theme](assets/images/actual-ui/endpoints-en-dark.png) | Endpoints — English, dark |
| ![Server groups in Czech with the light theme](assets/images/actual-ui/servers-cs-light.png) | Servers — Czech, light |

## Dialogs

These dialog captures use 100% scale and their natural window sizes.

| Dialog | Theme and language |
| --- | --- |
| ![New sync dialog with Czech labels](assets/images/actual-ui/new-sync-cs-light.png) | New Sync — Czech, light |
| ![New forwarding dialog showing TCP endpoint fields](assets/images/actual-ui/new-forward-en-dark.png) | New Forward — English, dark |
| ![Quick Navigator showing the first workspace pages](assets/images/actual-ui/navigator-en-dark.png) | Quick Navigation — English, dark |
| ![Support Bundle with the safe report selected](assets/images/actual-ui/support-en-dark.png) | Support Bundle — English, dark |

## Reproduce a page set

After [setting up the development environment](developer/build-and-release.md), run:

```sh
uv run --locked python scripts/gui_capture.py ui-preview/en-dark --theme dark --language en --mode advanced --scale 1 --dialogs --session-states
```

Change theme/language to capture the other combinations. Files `page-00.png` through `page-10.png` correspond to the route order in `src/mutaui/ui/page_shell.py`. `--session-states` adds `overview-forwarding.png` and selected-row views `page-01-selected.png` and `page-02-selected.png`. The gallery uses the English/light selected Sync view and Czech/dark selected Forwarding view.

The adopted images were visually inspected for the expected page, theme, language, and basic layout. They are a documentation gallery, not the full 20-case [visual QA matrix](ui-visual-qa.md), and do not establish native desktop, keyboard, screen-reader, or release-package acceptance. Long pages intentionally show the initial viewport; more controls are available by scrolling.
