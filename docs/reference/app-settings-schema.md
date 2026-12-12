# Application settings schema / Schéma nastavení aplikace

## English

`src/mutaui/adapters/settings.py` defines application storage and `CURRENT_SCHEMA_VERSION = 1`. These are MutaUI preferences; they are separate from native Mutagen YAML and daemon state.

### Profile location

| Platform | Default directory |
| --- | --- |
| Windows | `%APPDATA%\MutagenControl`; if `APPDATA` is absent, `~/.config/MutagenControl` |
| macOS | `~/Library/Application Support/MutagenControl` |
| Linux | `$XDG_CONFIG_HOME/MutagenControl`, or `~/.config/MutagenControl` when unset |

`MUTAGEN_CONTROL_CONFIG_DIR` overrides the complete profile directory on every platform. `--demo` always uses a fresh temporary profile, even when this variable is already set; it has a separate instance scope and restores the original environment when it exits. `settings.json`, `metrics.sqlite3`, and the separate profile/preset/provenance stores live beneath that directory. See [privacy and local data](../privacy.md).

### Validation and recovery

The settings object contains `schema_version` and the keys in `DEFAULT_SETTINGS`. Unknown root keys are **discarded**, including in current-schema files. Invalid known values produce warnings and validated defaults; a future schema produces a warning and writes are blocked even if the caller supplies current defaults. Startup preserves corrupt or unsupported settings, opens the GUI with validated in-memory values and a warning, and leaves original bytes available for review. A failed history migration produces a warning and permits the GUI's in-memory history fallback; explicit installer/recovery self-tests still require their requested database. Session preferences separately validate notes, notification flags, and sync/forward proposals.

Writes acquire the profile writer lock, validate the complete object and the on-disk schema, and replace the main file atomically. MutaUI does not keep settings backup copies. Missing or unreadable settings load as defaults; invalid and future schemas are not migrated.

### One-time migration

Before opening the normal GUI, `app.py::_prepare_profile_data` migrates supported old profile directories, normalizes settings, and migrates history. Linux recognizes `~/.mutaui` and `$XDG_CONFIG_HOME/mutaui`; macOS recognizes its former XDG profile location. `MUTAGEN_CONTROL_CONFIG_DIR` disables old-directory discovery.

Profile migration copies data to the current location, retains source files, rejects conflicting files and linked paths, and writes `.mutagen-profile-migration.json`. A completed receipt prevents subsequent launches from importing old profile data again. For ordinary files, migration checks the staged bytes and rechecks both source and newly published destination before recording completion; detected changes stop migration without deleting either copy. Existing destination files that were already accepted as imported are preserved. For SQLite, migration copies the main file and existing recovery journal/WAL sidecars separately into a private directory, then lets SQLite open that copy and produce a backup. It preserves hot-journal/WAL recovery data. Since the files are copied separately, migration checks their identities, sizes and timestamps before/after copying and verifies copied bytes against the source; detected changes fail closed. These checks do not make a coherent atomic snapshot: a later writer/checkpoint can still race the final check and receipt, and a failed migration may leave a newly copied destination for review. The comparison includes committed WAL pages that a raw main-file hash would miss, but it does not compare rows or logical database contents; equivalent records with different SQLite page layout can be conservatively reported as a conflict.

These checks are not an atomic lock against every writer. The migration does not hold a lock that an older application or external editor is guaranteed to honor, and a change can still occur after the final check but before the receipt is written. The legacy source is retained, so this race does not delete the original, but a completed migration can miss a concurrent late write. SQLite byte comparison can also stop conservatively when equivalent records have different physical layouts. Before first launching a version that migrates a profile, close older application instances and avoid editing legacy profile files. If migration reports a conflict, preserve both old and current profile directories and reconcile them before retrying. Eliminating the remaining interval requires a source snapshot or an OS-level lock contract shared by all legacy writers; the current migration does not claim that guarantee.

Settings normalization writes supported current keys atomically. An already normalized file is left unchanged. Invalid or future-schema data is not migrated. This migration also removes unknown keys from current-schema files; they are not a supported extension mechanism. MutaUI does not keep settings rollback copies.

Field descriptions are generated in the [settings reference](../settings-reference.md).

## Česky

`src/mutaui/adapters/settings.py` definuje schéma nastavení verze 1. Jde o preference MutaUI, oddělené od nativního YAML a stavu Mutagenu.

Na Windows je profil v `%APPDATA%\MutagenControl` (bez `APPDATA` v `~/.config/MutagenControl`), na macOS v `~/Library/Application Support/MutagenControl` a na Linuxu v `$XDG_CONFIG_HOME/MutagenControl`, případně `~/.config/MutagenControl`. Proměnná `MUTAGEN_CONTROL_CONFIG_DIR` přepíše celou cestu profilu. `--demo` vždy použije nový dočasný profil i při nastavené proměnné, běží v samostatném rozsahu instance a po ukončení obnoví původní prostředí.

Povolené kořenové položky určuje `DEFAULT_SETTINGS`. **Neznámé položky se odstraní i ze současného schématu.** Neplatné známé hodnoty se nahradí validovaným výchozím nastavením s varováním. Budoucí schéma vyvolá varování a zápis je zablokován i pro aktuální výchozí hodnoty. Start zachová poškozené nebo nepodporované nastavení a otevře GUI s validovanými hodnotami v paměti a varováním. Při nedostupné historii může GUI použít historii v paměti; explicitní test obnovy stále vyžaduje zadanou databázi. Poznámky, oznámení a návrhy konfigurace relací se validují samostatně.

Zápis získá zámek profilu, ověří také schéma na disku a atomicky nahradí hlavní soubor. MutaUI nevytváří záložní kopie nastavení. Chybějící nebo nečitelný soubor se načte jako výchozí hodnoty; neplatná a budoucí schémata se při migraci nepřepíší.

Start aplikace jednorázově převede podporované staré adresáře profilu, nastavení a historii. Linux rozpoznává `~/.mutaui` a `$XDG_CONFIG_HOME/mutaui`, macOS dřívější XDG adresář. Vlastní `MUTAGEN_CONTROL_CONFIG_DIR` toto hledání vypne. Původní soubory zůstanou zachovány; konflikty a symbolické odkazy migraci zastaví. Dokončený záznam `.mutagen-profile-migration.json` zabrání opakovanému importu starých dat. U SQLite se hlavní soubor a existující obnovovací žurnál/WAL kopírují odděleně do soukromého adresáře a SQLite z této kopie vytvoří zálohu. Tím se zachovají hot-journal/WAL data. Protože kopie souborů není atomická, migrace před kopií a po ní ověřuje identitu, velikost a časy souborů a porovnává bajty kopie se zdrojem; zjištěná změna migraci zastaví. To nezajišťuje atomický snímek: zapisovatel nebo checkpoint může změnit zdroj po poslední kontrole, ale před potvrzením, a neúspěšná migrace může ponechat nově zkopírovaný cíl k ruční kontrole. Porovnání zahrne změny uložené pouze ve WAL, které by hash hlavního souboru minul, ale neporovnává řádky ani logický obsah; stejné záznamy s odlišným rozložením stránek SQLite mohou být konzervativně vyhodnoceny jako konflikt.

U běžných souborů se před potvrzením ověří staged kopie a znovu zdroj i nově publikovaný cíl; zjištěná změna migraci zastaví a obě kopie ponechá. Již existující cíl, který byl bezpečně uznán jako importovaný, se zachová. Kontroly ale nejsou atomickým zámkem vůči všem zapisovatelům: migrace nemá zámek, který starší aplikace nebo externí editor musí respektovat, a změna může nastat po poslední kontrole, ale před zápisem potvrzení. Starý zdroj se nemaže, avšak pozdní souběžná změna může v dokončeném importu chybět. Před prvním spuštěním verze migrující profil zavřete starší instance a neupravujte staré soubory profilu. Při konfliktu zachovejte starý i nový adresář a data před opakováním ručně sjednoťte. Zbývající interval lze odstranit jen snímkem zdroje nebo zámkem operačního systému, který sdílejí všichni zapisovatelé; současná migrace tuto záruku neposkytuje.

Normalizace atomicky zapisuje současné podporované klíče bez záložních kopií. Neplatné a budoucí schéma odmítne. Odstraní také neznámé klíče současného schématu.
