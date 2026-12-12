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

Download the package for your OS and architecture from [GitHub Releases](https://github.com/Harfusha/MutaUI/releases). See the [installation guide](installation.md) and [capability matrix](capability-matrix.md).

## Startup coordination or profile preparation fails

On an ordinary desktop launch and the GUI routes `--open-session`, `--open-folder`, and `--open-project`, MutaUI shows an error dialog if it cannot safely establish single-instance coordination or prepare its profile. A coordination error does not prove that another instance is running. These failures still return code 2 and write to stderr where available.

The CLI and preview routes `--doctor` and `--demo` do not show a blocking startup dialog. Check stderr where available and the process exit code; startup failures return code 2. `--self-test` also avoids dialogs and reports through its self-test result/log.

A profile-preparation failure stops startup before the main window opens. A failed migration can leave some local settings changed. If those settings do not matter, start with a clean profile; otherwise inspect the affected files before retrying.

## The v9.8.0 Linux AppImage closes during suspend

Reopen MutaUI after waking the system. The v9.8.0 AppImage can exit when logind announces suspend; the issue is fixed in current source.

## Share diagnostics safely

Sharing diagnostics is optional. Remove private paths, hostnames, account names,
tokens, and key material first. Never share private key contents.

## Mutagen CLI chybí

MutaUI potřebuje samostatné místní Mutagen CLI. Nainstalujte jej podle [oficiálního návodu](https://mutagen.io/documentation/introduction/installation), zpřístupněte příkaz `mutagen` v `PATH` a v novém terminálu spusťte `mutagen version`. Po změně `PATH` MutaUI restartujte. MutaUI neinstaluje serverovou část ani vzdáleného agenta.

## Synchronizace se nespustí nebo náhled neodpovídá

Otevřete podrobnosti relace nebo průvodce a zkontrolujte cesty endpointů, režim, směr a náhled operace. Ověřte, že je vybraná zamýšlená verze Mutagen CLI. Pokud rozdíl nechápete, neopakujte operaci nad důležitými daty. U existující relace si přečtěte [přehled nastavení](settings-reference.md); výchozí hodnoty pro vytvoření nepřepisují konfiguraci existující relace Mutagenu.

## SSH spojení selže

Ověřte samostatně, že místní OpenSSH klient zná alias a naváže spojení. Zkontrolujte `~/.ssh/config`, oprávnění klíče, síť a vzdálený účet. Test spojení v SSH profilech vynucuje striktní kontrolu host klíče. Ověřování nativních relací se řídí konfigurací Mutagenu a OpenSSH; samostatná vzdálená inspekce také odmítá neznámé host klíče. U neznámého nebo změněného klíče ověřte fingerprint se správcem hostitele důvěryhodným kanálem; nevypínejte kontrolu ani neobcházejte varování. Viz [SSH transport](https://mutagen.io/documentation/transports/ssh) a [vzdálená inspekce](remote-inspection.md).

## Soubor chybí nebo má neočekávaný obsah

Než provedete další změny, pozastavte práci. Nepoužívejte reset, nahrazení ani ukončení relace jako rychlou obnovu. Zkontrolujte stav a logy relace Mutagenu, potom použijte [inspektor konfliktů](conflict-inspector.md), [porovnání kopií](conflict-diff.md) a [ruční obnovu po konfliktu](manual-conflict-resolution.md). Synchronizace Mutagenem může šířit změny i mazání; v případě potřeby obnovujte ze známé dobré kopie.

## Aplikace se neotevře nebo se po aktualizaci chová jinak

Z [GitHub Releases](https://github.com/Harfusha/MutaUI/releases) stáhněte balíček pro svůj OS a architekturu. Viz [instalace](installation.md) a [matice schopností](capability-matrix.md).

## Selže koordinace při spuštění nebo příprava profilu

Při běžném spuštění z plochy i při GUI trasách `--open-session`, `--open-folder` a `--open-project` MutaUI zobrazí chybu, pokud nedokáže bezpečně zajistit koordinaci jediné instance nebo připravit profil. Chyba koordinace sama o sobě nedokazuje, že jiná instance běží. Tyto chyby přesto vrací kód 2 a zapisují do stderr, pokud je dostupné.

CLI a ukázková trasa `--doctor` a `--demo` nezobrazují blokující dialog. Sledujte stderr, pokud je dostupné, a návratový kód procesu; chyba při spuštění vrací kód 2. `--self-test` také nezobrazuje dialog a výsledek zapisuje do svého výstupu nebo logu.

Při chybě přípravy se hlavní okno neotevře. Neúspěšná migrace může některá místní nastavení změnit. Pokud na nich nezáleží, použijte čistý profil; jinak před opakováním zkontrolujte dotčené soubory.

## AppImage v9.8.0 se při uspání Linuxu ukončí

Po probuzení systému spusťte MutaUI znovu. AppImage v9.8.0 může při uspání oznámeném logindem skončit; aktuální zdrojový kód obsahuje opravu.

## Bezpečné sdílení diagnostiky

Sdílení diagnostiky je dobrovolné. Před sdílením odstraňte soukromé cesty,
názvy hostitelů a účtů, tokeny a údaje o klíčích. Obsah soukromého klíče nikdy
nesdílejte.
