# Install and upgrade / Instalace a aktualizace

MutaUI (Mutagen Control) manages an independently installed **Mutagen CLI**. Download MutaUI from [GitHub Releases](https://github.com/Harfusha/MutaUI/releases) and choose the package for your OS and CPU. Install Mutagen using its [official installation guide](https://mutagen.io/documentation/introduction/installation).

## Choose a package

| Platform | Packages | Setup |
| --- | --- | --- |
| Windows x64 | Per-user installer, portable ZIP or single EXE | [Windows guide](getting-started/windows.md) |
| macOS Apple Silicon / Intel | Separate `arm64` / `x86_64` DMGs | [macOS guide](getting-started/macos.md) |
| Linux x86-64 | AppImage or amd64 Debian package; glibc 2.39 minimum | [Linux guide](getting-started/linux.md) |

Release packages are unsigned and ship without provenance attestations. macOS packages are also unnotarized.

## Upgrade and first launch

The Windows installer upgrades the per-user installation at `%LOCALAPPDATA%\Programs\Mutagen Control`; uninstall leaves settings and history in the user profile. Extract portable releases into a new folder and keep the entire folder together. Replace macOS/Linux application packages using the same installation method as before.

MutaUI migrates supported older local settings/history formats at startup. A clean profile is also fine if you prefer to start over; the [recovery guide](troubleshooting/backup-and-recovery.md) is optional. Updating MutaUI or changing a creation profile does not itself recreate running Mutagen sessions.

Onboarding checks the local CLI version and available commands. It does not automatically connect to endpoints. Follow [First sync](getting-started/first-sync.md) if you want a guided trial; disposable folders are useful for that. Mutagen manages the actual sync/forward transports and any remote Mutagen agent.

For SSH, configure and verify the host in OpenSSH first. MutaUI's explicit connection test uses strict host-key checking; see [SSH profiles](ssh-profiles.md).

## Run from source

A source checkout requires **Python 3.12** and `uv`; a packaged app includes Python and Qt. Install `uv` using its usual installation instructions, then run:

```sh
uv sync
uv run python app.py --demo
uv run python app.py
```

Run these commands from the repository root. On Windows, `start.cmd` can create the environment and install runtime dependencies. On Linux, source use requires the Qt system libraries listed in `.github/workflows/ci.yml` and Python 3.12.

## Updates and help

Release checks are off by default. In **Advanced → Alerts → Release updates**, enable and save **Check releases on startup** to allow a public GitHub release metadata request; the same page offers a manual check while enabled. The application sends no session, endpoint or path data in that request and never downloads or installs an update.

Use [Troubleshooting](troubleshooting.md) for errors and [the issue tracker](https://github.com/Harfusha/MutaUI/issues) for reproducible defects. Include the OS, MutaUI and Mutagen versions and remove private data before sharing diagnostics.

## Česky

MutaUI (Mutagen Control) spravuje samostatně nainstalované **Mutagen CLI**. Z [GitHub Releases](https://github.com/Harfusha/MutaUI/releases) vyberte balíček pro svůj OS a procesor. Mutagen nainstalujte podle [oficiálního návodu](https://mutagen.io/documentation/introduction/installation).

- [Windows x64](getting-started/windows.md): instalátor pro aktuálního uživatele, přenosný ZIP nebo samostatné EXE.
- [macOS](getting-started/macos.md): samostatné DMG pro Apple Silicon a Intel.
- [Linux x86-64](getting-started/linux.md): AppImage nebo amd64 balíček Debian, minimum glibc 2.39.

Balíčky nejsou podepsané a neobsahují ověření původu sestavení. Balíčky pro macOS nejsou notarizované. macOS může před spuštěním zobrazit vlastní bezpečnostní upozornění.

Windows instalátor aktualizuje uživatelskou instalaci v `%LOCALAPPDATA%\Programs\Mutagen Control` a odinstalace zachová nastavení i historii. Přenosné vydání rozbalte do nové složky a ponechte celý její obsah pohromadě. Na macOS/Linuxu použijte stejný způsob instalace jako dosud. Migrace podporovaných starších místních dat proběhnou při startu. Pro čistý začátek můžete použít nový profil; [návod k obnově](troubleshooting/backup-and-recovery.md) je volitelný.

Průvodce ověří místní CLI, ale automaticky se nepřipojuje k endpointům. [První synchronizace](getting-started/first-sync.md) nabízí volitelný postup pro vyzkoušení; k tomu se hodí dočasné složky. SSH hostitele nejprve nastavte a ověřte v OpenSSH; viz [SSH profily](ssh-profiles.md).

Spuštění ze zdrojů vyžaduje Python 3.12 a `uv`; příkazy výše spusťte z kořene repozitáře. Na Linuxu jsou potřeba také systémové knihovny Qt.

Kontrola aktualizací je vypnutá. V pokročilém režimu na stránce **Upozornění → Aktualizace vydání** volba **Při spuštění kontrolovat vydání** povolí načtení veřejných metadat GitHub Releases a ruční kontrolu na stejné stránce. Aplikace v tomto požadavku neposílá údaje o relacích, cestách či endpointech a aktualizace nestahuje ani neinstaluje.
