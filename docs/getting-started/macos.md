# macOS setup / Nastavení macOS

## English

1. Download the `arm64` DMG for Apple Silicon or `x86_64` DMG for Intel from [GitHub Releases](https://github.com/Harfusha/MutaUI/releases). Verify the download against the release's `SHA256SUMS.txt`.
2. Open the DMG and drag `MutagenControl.app` to the `Applications` shortcut.
3. Release builds are unsigned and unnotarized. macOS may require an explicit approval in **System Settings → Privacy & Security** before opening the downloaded app; check the source and checksum before approving it.
4. Install Mutagen separately using the [official guide](https://mutagen.io/documentation/introduction/installation). The Homebrew command is `brew install mutagen-io/mutagen/mutagen`.
5. Run `mutagen version` in Terminal, then launch MutaUI. Onboarding checks the local CLI without connecting to endpoints.
6. Follow [First sync](first-sync.md) with disposable local folders.

Release automation runs both `macos-15` and `macos-15-intel`; regular PR checks currently run only Windows and Linux. The v9.6.0 macOS builds and DMGs have hosted release evidence in [acceptance traceability](../acceptance-traceability.md). Manual Finder/Gatekeeper and desktop acceptance remain separate checks. Finder/Services folder integration is not implemented.

For source development, use native macOS, Python 3.12 and the [locked development environment](../developer/build-and-release.md). See the [capability matrix](../capability-matrix.md) and [Troubleshooting](../troubleshooting.md).

## Česky

1. Z [GitHub Releases](https://github.com/Harfusha/MutaUI/releases) stáhněte `arm64` DMG pro Apple Silicon nebo `x86_64` DMG pro Intel. Soubor ověřte proti `SHA256SUMS.txt`.
2. Otevřete DMG a přetáhněte `MutagenControl.app` na zástupce `Applications`.
3. Vydání nejsou podepsaná ani notarizovaná. macOS může před otevřením vyžadovat potvrzení v **Nastavení systému → Soukromí a zabezpečení**; před schválením zkontrolujte zdroj a kontrolní součet.
4. Mutagen nainstalujte zvlášť podle [oficiálního návodu](https://mutagen.io/documentation/introduction/installation). Příkaz pro Homebrew je `brew install mutagen-io/mutagen/mutagen`.
5. V Terminálu ověřte `mutagen version` a spusťte MutaUI. Průvodce zkontroluje místní CLI, ale nepřipojuje se k endpointům.
6. Proveďte [první synchronizaci](first-sync.md) nad dočasnými místními složkami.

Release workflow používá `macos-15` i `macos-15-intel`; běžné PR kontroly nyní běží jen na Windows a Linuxu. Buildy macOS a DMG vydání v9.6.0 mají důkazy z hostovaného CI v [přehledu akceptace](../acceptance-traceability.md). Ruční testy Finderu, Gatekeeperu a desktopu jsou samostatné. Integrace složek do Finderu/Services není implementovaná.

Vývoj ze zdrojů vyžaduje macOS, Python 3.12 a [uzamčené vývojové prostředí](../developer/build-and-release.md). Viz [matice schopností](../capability-matrix.md) a [řešení potíží](../troubleshooting.md).
