# Troubleshooting / Řešení potíží

## Mutagen CLI is missing

MutaUI expects a separate local Mutagen CLI. Install it using the [official instructions](https://mutagen.io/documentation/introduction/installation), make `mutagen` available on `PATH`, then run `mutagen version` in a new terminal. Restart MutaUI after changing `PATH`. MutaUI does not install a server component or remote agent.

## A sync does not start or the preview differs

Open the session or wizard details and inspect the endpoint paths, mode, direction, and operation preview. Confirm that the selected Mutagen CLI is the intended version. Do not retry against valuable data until the difference is understood. For existing sessions, consult the [session settings reference](settings-reference.md); creation defaults do not rewrite existing Mutagen configuration.

## SSH connection fails

Check that the local OpenSSH client can resolve the alias and connect independently. Review `~/.ssh/config`, key permissions, network access, and the remote account. The SSH-profile connection test forces strict host-key checking. Native session authentication follows Mutagen and OpenSSH configuration; separate remote inspection also rejects unknown host keys. For an unknown or changed host key, verify its fingerprint with the host administrator over a trusted channel; do not disable checking or remove a warning to force a connection. See [SSH transport](https://mutagen.io/documentation/transports/ssh) and [remote inspection](remote-inspection.md).

## A file is missing or has unexpected contents

Pause before making further changes. Do not reset, replace, or terminate the session as a recovery shortcut. Review the session’s Mutagen status and logs, then use the [conflict inspector](conflict-inspector.md), [copy comparison](conflict-diff.md), and [manual conflict recovery](manual-conflict-resolution.md). Mutagen synchronization can propagate edits and deletions; recover from a known-good copy when needed.

## The application does not open or behaves differently after an upgrade

Record the OS version and architecture, MutaUI release, Mutagen version, and the exact error. Verify the release checksum and use an artifact for the matching OS and architecture. Check the current capability and acceptance pages for the tested platform and package combinations. See the [installation guide](installation.md) and [acceptance traceability](acceptance-traceability.md).

## Startup coordination or profile preparation fails

On an ordinary desktop launch and the GUI routes `--open-session`, `--open-folder`, and `--open-project`, MutaUI shows an error dialog if it cannot safely establish single-instance coordination or prepare its profile. A coordination error does not prove that another instance is running. These failures still return code 2 and write to stderr where available. Keep the dialog details with any support report.

The CLI and preview routes `--doctor` and `--demo` do not show a blocking startup dialog. Check stderr where available and the process exit code; startup failures return code 2. `--self-test` also avoids dialogs and reports through its self-test result/log.

A profile-preparation failure stops startup before the main window opens. Migration and recovery paths preserve originals and create backups where needed, but a failed preparation does not guarantee that every profile file stayed unchanged. Keep the profile and all backups intact while diagnosing; do not replace them with defaults.

## The v9.8.0 Linux AppImage closes during suspend

Reopen MutaUI after waking the system. The published v9.8.0 AppImage can exit when logind announces suspend. The repair is in source. [Linux suspend verification](acceptance-traceability.md#linux-suspend-in-v980-and-repaired-source)

## Share diagnostics safely

Use the app’s diagnostics or the relevant session status and local logs only when needed. Remove private paths, hostnames, account names, tokens, and key material before sharing output. Never share private key contents. Report reproducible issues through the project issue tracker with the versions and steps needed to reproduce them.

## Mutagen CLI chybí

MutaUI potřebuje samostatné místní Mutagen CLI. Nainstalujte jej podle [oficiálního návodu](https://mutagen.io/documentation/introduction/installation), zpřístupněte příkaz `mutagen` v `PATH` a v novém terminálu spusťte `mutagen version`. Po změně `PATH` MutaUI restartujte. MutaUI neinstaluje serverovou část ani vzdáleného agenta.

## Synchronizace se nespustí nebo náhled neodpovídá

Otevřete podrobnosti relace nebo průvodce a zkontrolujte cesty endpointů, režim, směr a náhled operace. Ověřte, že je vybraná zamýšlená verze Mutagen CLI. Pokud rozdíl nechápete, neopakujte operaci nad důležitými daty. U existující relace si přečtěte [přehled nastavení](settings-reference.md); výchozí hodnoty pro vytvoření nepřepisují konfiguraci existující relace Mutagenu.

## SSH spojení selže

Ověřte samostatně, že místní OpenSSH klient zná alias a naváže spojení. Zkontrolujte `~/.ssh/config`, oprávnění klíče, síť a vzdálený účet. Test spojení v SSH profilech vynucuje striktní kontrolu host klíče. Ověřování nativních relací se řídí konfigurací Mutagenu a OpenSSH; samostatná vzdálená inspekce také odmítá neznámé host klíče. U neznámého nebo změněného klíče ověřte fingerprint se správcem hostitele důvěryhodným kanálem; nevypínejte kontrolu ani neobcházejte varování. Viz [SSH transport](https://mutagen.io/documentation/transports/ssh) a [vzdálená inspekce](remote-inspection.md).

## Soubor chybí nebo má neočekávaný obsah

Než provedete další změny, pozastavte práci. Nepoužívejte reset, nahrazení ani ukončení relace jako rychlou obnovu. Zkontrolujte stav a logy relace Mutagenu, potom použijte [inspektor konfliktů](conflict-inspector.md), [porovnání kopií](conflict-diff.md) a [ruční obnovu po konfliktu](manual-conflict-resolution.md). Synchronizace Mutagenem může šířit změny i mazání; v případě potřeby obnovujte ze známé dobré kopie.

## Aplikace se neotevře nebo se po aktualizaci chová jinak

Zaznamenejte verzi a architekturu OS, vydání MutaUI, verzi Mutagenu a přesnou chybu. Ověřte kontrolní součet vydání a použijte balíček pro odpovídající OS a architekturu. Ověřené kombinace platforem a balíčků uvádí aktuální přehled schopností a akceptace. Viz [instalace](installation.md) a [přehled akceptace](acceptance-traceability.md).

## Selže koordinace při spuštění nebo příprava profilu

Při běžném spuštění z plochy i při GUI trasách `--open-session`, `--open-folder` a `--open-project` MutaUI zobrazí chybu, pokud nedokáže bezpečně zajistit koordinaci jediné instance nebo připravit profil. Chyba koordinace sama o sobě nedokazuje, že jiná instance běží. Tyto chyby přesto vrací kód 2 a zapisují do stderr, pokud je dostupné. Text dialogu přiložte k případnému hlášení podpory.

CLI a ukázková trasa `--doctor` a `--demo` nezobrazují blokující dialog. Sledujte stderr, pokud je dostupné, a návratový kód procesu; chyba při spuštění vrací kód 2. `--self-test` také nezobrazuje dialog a výsledek zapisuje do svého výstupu nebo logu.

Při chybě přípravy se hlavní okno neotevře. Migrační a obnovovací postupy podle potřeby zachovávají originály a vytvářejí zálohy, ale neúspěšná příprava nezaručuje, že všechny soubory profilu zůstaly beze změny. Při diagnostice ponechte profil i všechny zálohy nedotčené; nenahrazujte je výchozím nastavením.

## AppImage v9.8.0 se při uspání Linuxu ukončí

Po probuzení systému spusťte MutaUI znovu. Vydaný AppImage v9.8.0 se může ukončit, když logind oznámí uspání. Oprava je ve zdrojovém kódu. [Ověření uspání Linuxu](acceptance-traceability.md#linux-suspend-in-v980-and-repaired-source)

## Bezpečné sdílení diagnostiky

Diagnostiku aplikace, stav relace a místní logy použijte jen v potřebném rozsahu. Před sdílením odstraňte soukromé cesty, názvy hostitelů a účtů, tokeny a údaje o klíčích. Obsah soukromého klíče nikdy nesdílejte. Opakovatelnou chybu nahlaste v issue trackeru projektu s verzemi a kroky k reprodukci.
