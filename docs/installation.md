# Install and upgrade / Instalace a aktualizace

MutaUI (Mutagen Control) manages an independently installed **Mutagen CLI**. Download MutaUI from [GitHub Releases](https://github.com/Harfusha/MutaUI/releases), choose the package for your OS and CPU, and compare it with the release's `SHA256SUMS.txt`. Install Mutagen using its [official installation guide](https://mutagen.io/documentation/introduction/installation) and check `mutagen version` in a terminal.

## Choose a package

| Platform | Packages | Setup |
| --- | --- | --- |
| Windows x64 | Per-user installer, portable ZIP or single EXE | [Windows guide](getting-started/windows.md) |
| macOS Apple Silicon / Intel | Separate `arm64` / `x86_64` DMGs | [macOS guide](getting-started/macos.md) |
| Linux x86-64 | AppImage or amd64 Debian package; glibc 2.39 minimum | [Linux guide](getting-started/linux.md) |

The v9.6.0 release completed the Windows, Ubuntu 24.04, Apple Silicon and Intel macOS build matrix and published these package types. See [acceptance traceability](acceptance-traceability.md) for the exact release and workflow evidence. Release packages are unsigned; macOS packages are also unnotarized. The release workflow publishes checksums and SBOMs, not package signatures or attestations. A checksum verifies agreement with the release manifest, not publisher identity.

## Upgrade and first launch

The Windows installer upgrades the per-user installation at `%LOCALAPPDATA%\Programs\Mutagen Control`; uninstall leaves settings and history in the user profile. Extract portable releases into a new folder and keep the entire folder together. Replace macOS/Linux application packages using the same installation method as before.

MutaUI migrates supported older local settings/history formats at startup; this is separate from replacing an application package. See [backup and recovery](troubleshooting/backup-and-recovery.md) before moving data or rolling back to an older release. Updating MutaUI or changing a creation profile does not itself recreate running Mutagen sessions.

Onboarding checks the local CLI version and available commands. It does not automatically connect to endpoints. Follow [First sync](getting-started/first-sync.md) with two disposable local folders, review the operation preview, verify a sample file transfer, and remove the test session when finished. Mutagen manages the actual sync/forward transports and any remote Mutagen agent.

For SSH, configure and verify the host in OpenSSH first. MutaUI's explicit connection test uses strict host-key checking; see [SSH profiles](ssh-profiles.md).

## Run from source

A source checkout is different from a packaged download. It requires **Python 3.12** and the pinned Python dependencies; a packaged app includes Python and Qt.

```sh
python -m pip install uv==0.13.8
uv sync --locked
uv run --locked python app.py --demo
uv run --locked python app.py
```

Run these commands from the repository root. Close the demo before starting the normal application. On Windows, `start.cmd` can create the environment and install runtime dependencies; developer/test commands also need the groups listed in [build and release](developer/build-and-release.md). On Linux, source use requires the Qt system libraries listed in `.github/workflows/ci.yml`. It can be an option when a prebuilt package's glibc floor is unsuitable, provided Python 3.12 and the pinned dependencies run on that OS.

## Updates and help

Release checks are off by default. In **Advanced → Alerts → Release updates**, enable and save **Check releases on startup** to allow a public GitHub release metadata request; the same page offers a manual check while enabled. The application sends no session, endpoint or path data in that request and never downloads or installs an update.

Use [Troubleshooting](troubleshooting.md) for errors and [the issue tracker](https://github.com/Harfusha/MutaUI/issues) for reproducible defects. Include the OS, MutaUI and Mutagen versions and remove private data before sharing diagnostics.

## Česky

MutaUI (Mutagen Control) spravuje samostatně nainstalované **Mutagen CLI**. Z [GitHub Releases](https://github.com/Harfusha/MutaUI/releases) vyberte balíček pro svůj OS a procesor a porovnejte soubor s `SHA256SUMS.txt`. Mutagen nainstalujte podle [oficiálního návodu](https://mutagen.io/documentation/introduction/installation) a v terminálu ověřte `mutagen version`.

- [Windows x64](getting-started/windows.md): instalátor pro aktuálního uživatele, přenosný ZIP nebo samostatné EXE.
- [macOS](getting-started/macos.md): samostatné DMG pro Apple Silicon a Intel.
- [Linux x86-64](getting-started/linux.md): AppImage nebo amd64 balíček Debian, minimum glibc 2.39.

Vydání v9.6.0 dokončilo sestavení pro všechny čtyři cíle; konkrétní výsledky uvádí [přehled akceptace](acceptance-traceability.md). Release balíčky nejsou podepsány a macOS balíčky nejsou notarizovány. Workflow publikuje kontrolní součty a SBOM, nikoli podpisy či attestations. Shoda kontrolního součtu potvrzuje shodu s manifestem vydání, ne identitu vydavatele.

Windows instalátor aktualizuje uživatelskou instalaci v `%LOCALAPPDATA%\Programs\Mutagen Control` a odinstalace zachová nastavení i historii. Přenosné vydání rozbalte do nové složky a ponechte celý její obsah pohromadě. Na macOS/Linuxu použijte stejný způsob instalace jako dosud. Migrace podporovaných starších místních dat proběhnou při startu; před přesunem dat či návratem ke starší verzi si přečtěte [zálohu a obnovu](troubleshooting/backup-and-recovery.md).

Průvodce ověří místní CLI, ale automaticky se nepřipojuje k endpointům. Proveďte [první synchronizaci](getting-started/first-sync.md) nad dočasnými složkami. SSH hostitele nejprve nastavte a ověřte v OpenSSH; viz [SSH profily](ssh-profiles.md).

Spuštění ze zdrojů vyžaduje Python 3.12 a připnuté závislosti; příkazy výše spusťte z kořene repozitáře. Na Linuxu jsou potřeba také systémové knihovny Qt. Zdrojové spuštění neznamená podporu libovolné starší distribuce nebo libovolné verze Pythonu.

Kontrola aktualizací je vypnutá. V pokročilém režimu na stránce **Upozornění → Aktualizace vydání** volba **Při spuštění kontrolovat vydání** povolí načtení veřejných metadat GitHub Releases a ruční kontrolu na stejné stránce. Aplikace v tomto požadavku neposílá údaje o relacích, cestách či endpointech a aktualizace nestahuje ani neinstaluje.
