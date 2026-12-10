# MutaUI — Mutagen Control

**Manage Mutagen sync and port forwarding in one clear desktop workspace.** Create and review sessions, understand their health, and troubleshoot from one place—while the native Mutagen CLI remains responsible for synchronization and forwarding.

[Download for Windows, macOS, or Linux](https://github.com/Harfusha/MutaUI/releases) · [Start a first sync](docs/getting-started/first-sync.md) · [Explore the documentation](docs/index.md)

Requires a separately installed Mutagen CLI. MutaUI is an independent community project, not an official Mutagen application.

![MutaUI overview with session health, Sync and Forwarding tabs, and resource graphs](docs/assets/images/actual-ui/overview-en-dark.png)

## Why use MutaUI?

- **Review before acting.** Preview session creation and supported configuration changes before they reach Mutagen.
- **Find the session you need.** Switch between sync and forwarding on the Overview and open a session directly. Its status, endpoints, and everyday controls are together in the detail view.
- **See what needs attention.** Diagnostics puts findings first, then offers troubleshooting, technical details, and a safe summary you can copy for support.
- **Keep your workflow.** Reuse connection and project settings, and use desktop integrations such as the system tray and quick navigator.
- **Inspect conflicts carefully.** Compare local copies and, with explicit consent, inspect remote files over SSH/SFTP. Manual conflict writes remain disabled.

## Get started

1. Install Mutagen separately using its [official installation guide](https://mutagen.io/documentation/introduction/installation). MutaUI does not bundle the CLI.
2. Download the package for your operating system from [GitHub Releases](https://github.com/Harfusha/MutaUI/releases). Packaged applications include their Python/Qt runtime; you do not need Python to run them.
3. Launch **Mutagen Control**. Onboarding checks the local CLI version and capabilities. Follow the [first-sync guide](docs/getting-started/first-sync.md) with two disposable folders before connecting important data.

| Platform | Packages | Setup |
| --- | --- | --- |
| Windows x64 | Installer, portable folder ZIP, single-file EXE | [Windows](docs/getting-started/windows.md) |
| macOS Apple Silicon / Intel | Separate ARM64 and x86-64 DMGs | [macOS](docs/getting-started/macos.md) |
| Linux x86-64 | AppImage and Debian package | [Linux](docs/getting-started/linux.md) |

Release and pull-request workflows cover Windows, Ubuntu, and both macOS architectures. Releases are unsigned, and macOS DMGs are not notarized. See [installation and upgrades](docs/installation.md), the [compatibility matrix](docs/reference/compatibility-matrix.md), and [version-specific verification evidence](docs/acceptance-traceability.md) for the tested baseline and remaining native-desktop limits.

## What you can do

| Area | Available behavior |
| --- | --- |
| Sessions | Create sync and TCP/Unix-socket forwarding sessions, inspect native state, and run reviewed actions against exact session IDs. [Sync guide](docs/user/sync-wizard.md), [forwarding guide](docs/user/forwarding.md) |
| Configuration | Review effective global defaults, edit global/project YAML with validation and backups, and keep proposed changes separate from running sessions. [Configuration guide](docs/advanced/index.md) |
| Reconfiguration | Preview and apply controlled replacement of eligible standalone sync **and forwarding** sessions, with fresh-state checks and recovery reporting. Project-managed sessions remain owned by their project. [Replacement](docs/controlled-replacement.md) |
| Profiles and projects | Reuse connection and ignore presets, inspect SSH aliases, import/export portable preferences, and run native project actions with explicit hook consent. [Connections](docs/user/connections.md), [projects](docs/user/projects.md) |
| Conflicts | Inspect native conflict details, compare local copies, explicitly fetch bounded remote copies over SSH/SFTP, and review exact-path recommendations. Manual conflict writes remain disabled on every platform pending concurrency safety acceptance. [Conflicts](docs/user/conflicts.md) |
| Diagnostics | Use Session Doctor, health history, local CPU/RAM and traffic graphs, alerts, and previewed support exports. [Session Doctor](docs/user/session-doctor.md), [privacy](docs/privacy.md) |
| Desktop integration | Use the tray, Ctrl+K navigator, exact-ID/path launch routes, optional Windows Send To, and Linux Nautilus/Dolphin/Nemo integration. [Launch and OS integration](docs/single-instance-cli.md) |

**Basic** mode shows Overview, Sync, Forwarding, Settings, and Diagnostics. **Advanced** also shows Action History, Daemon, Monitoring, Alerts, Endpoints, and Servers, and exposes advanced wizard options. Switching mode preserves drafts and does not change Mutagen sessions. The mode is temporary; theme and language are saved with application settings. English is the default, with Czech available in **Settings → Display and Language**.

## More screenshots

Explore the workspace and creation forms with sample sessions from the Windows demo. See the [complete gallery and capture settings](docs/screenshots.md).

| Overview — English, dark | Overview — Czech, light | Sync — English, light |
| --- | --- | --- |
| ![English overview in dark mode](docs/assets/images/actual-ui/overview-en-dark.png) | ![Czech overview in light mode](docs/assets/images/actual-ui/overview-cs-light.png) | ![English sync page in light mode](docs/assets/images/actual-ui/sync-en-light.png) |

| Forwarding — Czech, dark | Settings — English, dark | Monitoring — Czech, light |
| --- | --- | --- |
| ![Czech forwarding page in dark mode](docs/assets/images/actual-ui/forward-cs-dark.png) | ![English settings page in dark mode](docs/assets/images/actual-ui/settings-en-dark.png) | ![Czech monitoring page in light mode](docs/assets/images/actual-ui/monitoring-cs-light.png) |

| New sync — Czech, light | New forwarding session — English, dark |
| --- | --- |
| ![New sync dialog in Czech, showing endpoint and sync options](docs/assets/images/actual-ui/new-sync-cs-light.png) | ![New forwarding dialog in dark mode, showing the listening and destination addresses](docs/assets/images/actual-ui/new-forward-en-dark.png) |

## How MutaUI uses Mutagen

Normal status monitoring reads the local CLI/daemon. MutaUI does not install an additional service or agent on your server. Mutagen handles its own endpoint connections; existing sessions can keep running when MutaUI closes.

Optional SSH features have separate boundaries: the SSH profile manager reads local OpenSSH configuration and offers a user-invoked connection test, while the conflict inspector can open a read-only Paramiko SSH/SFTP connection after explicit consent. Neither path accepts unknown/changed host keys automatically. See [SSH profiles](docs/ssh-profiles.md) and [remote inspection](docs/security/remote-inspection.md).

Creation profiles and GUI refresh settings do not edit an existing native session. Apply a reviewed [replacement](docs/controlled-replacement.md) when supported, or change the owning native project. Server bulk actions use the listed exact IDs; they do not use `--all`.

### File watching and GUI refresh are separate

**Settings → Application Behavior** controls status polling, idle/power-saving behavior, and local resource sampling. These intervals do not change Mutagen's synchronization algorithm or cap transfer speed.

The watch profile selected in **New Sync** affects the session being created:

| Profile | Creation options |
| --- | --- |
| Default | Leave Mutagen's defaults unchanged |
| Event-driven | `--watch-mode=portable --scan-mode=accelerated` |
| Fast polling | `--watch-mode=force-poll --watch-polling-interval=5` |
| Medium polling | `--watch-mode=force-poll --watch-polling-interval=20` |
| Power-saving polling | `--watch-mode=force-poll --watch-polling-interval=60` |
| Manual | `--watch-mode=no-watch` |

`no-watch` does not pause a session. **Sync Now** requests a cycle through `mutagen sync flush`.

### Updates and local data

Release checks are off by default. In **Advanced → Alerts → Release updates**, enable **Check releases on startup** and save the preference to allow GitHub release metadata checks. The same section provides a manual check. MutaUI never downloads or installs application updates.

Application preferences, profiles, history, and audits are separate from Mutagen's state. Older supported data is converted through explicit one-time migrations; the runtime uses the current schemas. See [local data locations](docs/privacy.md) and [backup and recovery](docs/troubleshooting/backup-and-recovery.md) before moving or restoring a profile.

Remote CPU/RAM and a complete stream of remote `mutagen-agent` debug logs are not supplied by the standard status interface. The UI reports available native data and can follow a selected existing local log file.

## Run from source

Use **Python 3.12**. `pyproject.toml` and `uv.lock` define the environment; the `requirements*.txt` files are generated pip exports.

```sh
python -m pip install uv==0.13.8
uv sync --locked --group build --group test --group quality
uv run --locked python app.py --demo
```

The demo uses synthetic sessions and a separate temporary profile, so it can run alongside the normal application without changing its preferences or migrating its data. Mutagen session operations are disabled in demo mode. To connect to your installed CLI, run `uv run --locked python app.py`. On Linux, install the [Qt system libraries](docs/getting-started/linux.md) first.

Windows convenience scripts remain available: `start.cmd` creates/checks a Python 3.12 environment and launches the real application; `demo.cmd` uses an existing environment. `build_fast.cmd` builds a portable folder, and `build_exe.cmd` builds a single-file EXE. Follow [build and release](docs/developer/build-and-release.md) for prerequisites, outputs, and packaged self-tests.

## Development and verification

Start with [CONTRIBUTING.md](CONTRIBUTING.md); coding agents should also read [AGENTS.md](AGENTS.md). The [architecture](ARCHITECTURE.md) and [implementation map](docs/implementation-inventory.md) point to the current modules and tests.

```sh
uv run --locked python scripts/ci/run_static_checks.py
```

This runs Ruff lint/format checks, configured mypy checks, settings-reference freshness, Markdown lint, strict MkDocs, and the source guard. See the [testing guide](docs/developer/testing.md) for local tests and [isolated runtime testing](docs/TESTING.md) for the real Mutagen/SSH suite. Full CI needs the pinned test CLI and validates its exact platform skip policy.

Verification belongs to the commit, platform, and artifact that produced it. Current instructions and version-specific receipts are linked from the [documentation index](docs/index.md); old audits and delivery plans are identified in the [historical archive](docs/history.md).

## Help and license

Use [GitHub Issues](https://github.com/Harfusha/MutaUI/issues) with the app/Mutagen versions, OS, reproduction steps, and relevant redacted diagnostics. Read [Support](SUPPORT.md) and the [Security policy](SECURITY.md) before sharing logs or reporting a vulnerability.

MutaUI's code uses the [MIT License](LICENSE); dependency and redistribution notices are in [NOTICE.md](NOTICE.md).

[![Support MutaUI on Ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/harfusha)
