# macOS setup / Nastavení macOS

## English

1. Download the `arm64` DMG for Apple Silicon or `x86_64` DMG for Intel from [GitHub Releases](https://github.com/Harfusha/MutaUI/releases).
2. Open the DMG and drag `MutagenControl.app` to the `Applications` shortcut.
3. Release builds are unsigned and unnotarized. macOS may show its own warning in **System Settings → Privacy & Security** before opening the downloaded app.
4. Install Mutagen separately using the [official guide](https://mutagen.io/documentation/introduction/installation). The Homebrew command is `brew install mutagen-io/mutagen/mutagen`.
5. Run `mutagen version` in Terminal, then launch MutaUI. Onboarding checks the local CLI without connecting to endpoints.
6. Follow [First sync](first-sync.md) with disposable local folders.

Finder/Services folder integration is not implemented.

For source development, use macOS and Python 3.12. See the [build guide](../developer/build-and-release.md), [capability matrix](../capability-matrix.md), and [Troubleshooting](../troubleshooting.md).

## Česky

1. Z [GitHub Releases](https://github.com/Harfusha/MutaUI/releases) stáhněte `arm64` DMG pro Apple Silicon nebo `x86_64` DMG pro Intel.
2. Otevřete DMG a přetáhněte `MutagenControl.app` na zástupce `Applications`.
3. Vydání nejsou podepsaná ani notarizovaná. macOS může před otevřením zobrazit vlastní upozornění v **Nastavení systému → Soukromí a zabezpečení**.
4. Mutagen nainstalujte zvlášť podle [oficiálního návodu](https://mutagen.io/documentation/introduction/installation). Příkaz pro Homebrew je `brew install mutagen-io/mutagen/mutagen`.
5. V Terminálu ověřte `mutagen version` a spusťte MutaUI. Průvodce zkontroluje místní CLI, ale nepřipojuje se k endpointům.
6. Proveďte [první synchronizaci](first-sync.md) nad dočasnými místními složkami.

Integrace složek do Finderu/Services není implementovaná.

Vývoj ze zdrojů vyžaduje macOS a Python 3.12. Viz [návod k sestavení](../developer/build-and-release.md), [matice schopností](../capability-matrix.md) a [řešení potíží](../troubleshooting.md).
