# Windows setup / Nastavení Windows

## English

1. Download the Windows x64 installer, portable ZIP or single EXE from [GitHub Releases](https://github.com/Harfusha/MutaUI/releases). Compare the download with that release's `SHA256SUMS.txt`. The release workflow produces unsigned binaries, so Windows may show an unknown-publisher warning.
2. Run the per-user installer (default: `%LOCALAPPDATA%\Programs\Mutagen Control`) or extract the portable ZIP to a new folder and run `MutagenControl.exe`. Keep the whole portable folder; do not merge different releases. The installer needs no administrator rights and uninstall preserves settings/history.
3. Install the Mutagen CLI separately using the [official guide](https://mutagen.io/documentation/introduction/installation). Run `mutagen version` in PowerShell, and restart MutaUI after changing `PATH`. Packaged MutaUI does not require a separate Python installation.
4. Launch MutaUI. Onboarding checks the local CLI and sync/forward help, without automatically connecting to endpoints.
5. Follow [First sync](first-sync.md) using disposable local folders.

The installer is available in English and Czech. It optionally adds **Send To → Mutagen Control** in File Explorer for the current user. See [launch commands and file-manager integration](../single-instance-cli.md). Source users need Python 3.12 and the [development environment](../developer/build-and-release.md). `start.cmd` installs runtime dependencies; the test and build tools need the additional development groups.

See [Troubleshooting](../troubleshooting.md), the [capability matrix](../capability-matrix.md), and [installation/upgrade](../installation.md). Automated installer checks and their evidence are distinct from a manual walkthrough of every Windows version.

## Česky

1. Z [GitHub Releases](https://github.com/Harfusha/MutaUI/releases) stáhněte Windows x64 instalátor, přenosný ZIP nebo samostatné EXE. Ověřte soubor proti `SHA256SUMS.txt`. Release workflow vytváří nepodepsané soubory, proto Windows může zobrazit upozornění na neznámého vydavatele.
2. Spusťte instalátor pro aktuálního uživatele (výchozí složka `%LOCALAPPDATA%\Programs\Mutagen Control`) nebo rozbalte přenosný ZIP do nové složky a spusťte `MutagenControl.exe`. Ponechte celý obsah přenosné složky a neslučujte různá vydání. Instalátor nepotřebuje správce a odinstalace zachová nastavení i historii.
3. Mutagen CLI nainstalujte zvlášť podle [oficiálního návodu](https://mutagen.io/documentation/introduction/installation). V PowerShellu spusťte `mutagen version`; po změně `PATH` MutaUI restartujte. Zabalená aplikace nevyžaduje samostatný Python.
4. Spusťte MutaUI. Průvodce ověří místní CLI a nápovědu sync/forward, ale automaticky se nepřipojí k endpointům.
5. Proveďte [první synchronizaci](first-sync.md) nad dočasnými místními složkami.

Instalátor je dostupný česky a anglicky. Pro aktuálního uživatele může přidat položku **Odeslat → Mutagen Control** v Průzkumníku. Viz [spouštěcí příkazy a integrace správce souborů](../single-instance-cli.md). Spuštění ze zdrojů potřebuje Python 3.12 a [vývojové prostředí](../developer/build-and-release.md). `start.cmd` instaluje běhové závislosti; testy a build potřebují i vývojové skupiny.

Viz [řešení potíží](../troubleshooting.md), [matici schopností](../capability-matrix.md) a [instalaci/aktualizaci](../installation.md). Automatické testy instalátoru nenahrazují ruční průchod každé verze Windows.
