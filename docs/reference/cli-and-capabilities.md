# CLI and capabilities / CLI a schopnosti

## English

There are two command surfaces: the MutaUI application launcher and the separately installed Mutagen CLI.

### MutaUI launcher

Run `uv run --locked python app.py --help` from a source checkout, or use `--help` on the packaged executable. Launch routes include `--open-session`, `--open-folder`, `--open-project`, and `--doctor`; `--demo`, `--self-test`, and `--version` are separate modes. Linux also has explicit install/remove/migrate file-manager integration switches. Routes are mutually exclusive. See the complete [single-instance and launch CLI guide](../single-instance-cli.md).

Opening a folder, session, or project selects a GUI context. It does not automatically create, terminate, or edit a Mutagen session. A normal second launch forwards its route to the existing local application instance.

### Mutagen CLI

MutaUI discovers the configured/local Mutagen executable. Onboarding requests `version`, `sync create --help`, and `forward create --help` with read-only calls. This checks executable availability and command families; it does not certify every native option or connect to test every endpoint.

Session inventory reads native snapshots. Create/replacement flows validate drafts, and replacement argument rendering checks the installed create help for the requested flags. Fields may still be marked as requiring CLI, endpoint, or platform verification. Unknown native values remain visible; a blocked action should retain its reason instead of guessing a value or command.

The official command reference is the [Mutagen documentation](https://mutagen.io/documentation/introduction/getting-started). MutaUI's [capability matrix](../capability-matrix.md) describes the implemented platform behavior. The generated [settings reference](../settings-reference.md) maps application and native configuration fields.

Sources: `src/mutaui/services/command_line.py`, `src/mutaui/ui/onboarding.py`, `src/mutaui/adapters/mutagen_client.py`, and the sync/forward replacement services.

## Česky

Existují dvě rozhraní příkazů: spouštěč MutaUI a samostatně nainstalovaný Mutagen CLI.

Pro MutaUI použijte `uv run --locked python app.py --help` nebo `--help` u hotového programu. Volby `--open-session`, `--open-folder`, `--open-project` a `--doctor` otevřou kontext v GUI. `--demo`, `--self-test` a `--version` jsou samostatné režimy; Linux má také volby pro instalaci, odstranění a migraci integrace správce souborů. Režimy se navzájem vylučují. Otevření kontextu samo nevytváří ani neupravuje relace. Běžné druhé spuštění předá požadavek existující místní instanci. Podrobnosti: [spouštění a jedna instance](../single-instance-cli.md).

Průvodce ověřuje nalezený Mutagen pomocí `version`, `sync create --help` a `forward create --help`. Jde o dostupnost programu a rodin příkazů, nikoli o potvrzení každé volby či všech endpointů. Návrhy vytvoření/náhrady se validují; sestavení příkazů náhrady kontroluje potřebné přepínače proti nápovědě instalovaného CLI. Některá pole stále vyžadují ověření CLI, endpointu či platformy. Neznámé nativní hodnoty zůstávají viditelné a zablokovaná operace má vysvětlit důvod.

Viz [oficiální dokumentaci Mutagenu](https://mutagen.io/documentation/introduction/getting-started), [matici schopností](../capability-matrix.md) a generovaný [přehled nastavení](../settings-reference.md).
