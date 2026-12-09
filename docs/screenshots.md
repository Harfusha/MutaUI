# Actual UI screenshots

These images were captured on **2026-12-09** from the v9.8.0-based Windows
master preview with Qt's offscreen backend, using locked Python 3.12 / PySide6
6.8.3 dependencies. The source is based on commit
`82365468419ecf686fc35dbb7d1ac2341fd09f92` plus the shared typography refresh.
`scripts/gui_capture.py` rendered the offline demo; it did not run Mutagen CLI
commands.

The demo session data is synthetic and session-changing actions are disabled. All
images below use **Advanced mode, 100% scale, and a 1380 × 900 viewport**. They
cover all 11 navigation pages, with a second Overview capture to show the other
theme and language. A separate offscreen matrix rendered 20 pairwise
theme/language/mode/scale cases from 100% to 320%, plus a 720 × 520 compact-window
capture. Three representative 320% Overview, Sync, and Settings screens were visually
inspected; this does not establish native accessibility acceptance.

| Screen | Theme and language |
| --- | --- |
| ![Overview in English with the dark theme](assets/images/actual-ui/overview-en-dark.png) | Overview — English, dark |
| ![Overview in Czech with the light theme](assets/images/actual-ui/overview-cs-light.png) | Overview — Czech, light |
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

## Reproduce a page set

After [setting up the development environment](developer/build-and-release.md), set `MUTAGEN_CONTROL_CONFIG_DIR` to a new temporary directory and run:

```sh
uv run --locked python scripts/gui_capture.py ui-preview/en-dark --theme dark --language en --mode advanced --scale 1
```

Change theme/language to capture the other combinations. Files `page-00.png` through `page-10.png` correspond to the route order in `src/mutaui/ui/page_shell.py`. The gallery uses English/dark pages 00, 03, 05, 09; Czech/light pages 00, 04, 06, 10; English/light pages 01, 07; and Czech/dark pages 02, 08.

The adopted images were visually inspected for the expected page, theme, language, and basic layout. They are a documentation gallery, not the full 20-case [visual QA matrix](ui-visual-qa.md), and do not establish native desktop, keyboard, screen-reader, or release-package acceptance. Long pages intentionally show the initial viewport; more controls are available by scrolling.
