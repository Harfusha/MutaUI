# Application settings schema / Schéma nastavení aplikace

## English

`src/mutaui/adapters/settings.py` defines application storage and `CURRENT_SCHEMA_VERSION = 1`. These are MutaUI preferences; they are separate from native Mutagen YAML and daemon state.

### Profile location

| Platform | Default directory |
| --- | --- |
| Windows | `%APPDATA%\MutagenControl`; if `APPDATA` is absent, `~/.config/MutagenControl` |
| macOS | `~/Library/Application Support/MutagenControl` |
| Linux | `$XDG_CONFIG_HOME/MutagenControl`, or `~/.config/MutagenControl` when unset |

`MUTAGEN_CONTROL_CONFIG_DIR` overrides the complete profile directory on every platform. `settings.json`, `metrics.sqlite3`, and the separate profile/preset/provenance stores live beneath that directory. See [privacy and local data](../privacy.md).

### Validation and recovery

The settings object contains `schema_version` and the keys in `DEFAULT_SETTINGS`. Unknown root keys are **discarded**, including in current-schema files. Invalid known values produce warnings and validated defaults; a future schema produces a warning and saving its loaded values is blocked. Session preferences separately validate notes, notification flags, and sync/forward proposals.

Writes validate the complete object, replace the main file atomically, and then attempt to update `settings.json.last-valid.bak` with the successfully written bytes. If the main file is missing or cannot be decoded as JSON, loading can restore this valid sidecar. Before replacing corrupt bytes during that recovery, it creates a timestamped `.corrupt.*.bak`. A warning identifies that recovery occurred. Replacing invalid existing settings through the writer preserves the first `.invalid.bak` when available.

### One-time migration

Before opening the normal GUI, `app.py::_prepare_profile_data` migrates supported old profile directories, normalizes settings, and migrates history. Linux recognizes `~/.mutaui` and `$XDG_CONFIG_HOME/mutaui`; macOS recognizes its former XDG profile location. `MUTAGEN_CONTROL_CONFIG_DIR` disables old-directory discovery.

Profile migration copies data to the current location, retains source files, rejects conflicting files and linked paths, and writes `.mutagen-profile-migration.json`. A completed receipt prevents subsequent launches from importing old profile data again. SQLite migration uses a consistent backup including recoverable journal/WAL data.

Settings normalization preserves exact original bytes in a sibling `.pre-migration.*.bak`, writes only the supported current keys, reads the result back, and restores the source bytes if verification fails. An already normalized file is left unchanged. Invalid or future-schema data is not migrated. This migration also removes unknown keys from current-schema files; they are not a supported extension mechanism.

The rollback service accepts a valid sibling pre-migration backup and first creates `.pre-rollback.*.bak` for the current settings. Restoring old settings does not enable an old runtime mode: a later normal launch performs migration again. See [backup and recovery](../troubleshooting/backup-and-recovery.md). Field descriptions are generated in the [settings reference](../settings-reference.md).

## Česky

`src/mutaui/adapters/settings.py` definuje schéma nastavení verze 1. Jde o preference MutaUI, oddělené od nativního YAML a stavu Mutagenu.

Na Windows je profil v `%APPDATA%\MutagenControl` (bez `APPDATA` v `~/.config/MutagenControl`), na macOS v `~/Library/Application Support/MutagenControl` a na Linuxu v `$XDG_CONFIG_HOME/MutagenControl`, případně `~/.config/MutagenControl`. Proměnná `MUTAGEN_CONTROL_CONFIG_DIR` přepíše celou cestu profilu.

Povolené kořenové položky určuje `DEFAULT_SETTINGS`. **Neznámé položky se odstraní i ze současného schématu.** Neplatné známé hodnoty se nahradí validovaným výchozím nastavením s varováním. Budoucí schéma vyvolá varování a jeho načtené hodnoty nelze uložit. Poznámky, oznámení a návrhy konfigurace relací se validují samostatně.

Zápis atomicky nahradí hlavní soubor a poté se pokusí uložit potvrzenou podobu do `settings.json.last-valid.bak`. Chybějící nebo syntakticky poškozený JSON lze při načítání obnovit z této zálohy. Poškozené původní bajty se před obnovou uchovají v `.corrupt.*.bak`. Zápis přes neplatný existující soubor zachová první dostupnou `.invalid.bak`.

Start aplikace jednorázově převede podporované staré adresáře profilu, nastavení a historii. Linux rozpoznává `~/.mutaui` a `$XDG_CONFIG_HOME/mutaui`, macOS dřívější XDG adresář. Vlastní `MUTAGEN_CONTROL_CONFIG_DIR` toto hledání vypne. Původní soubory zůstanou zachovány; konflikty a symbolické odkazy migraci zastaví. Dokončený záznam `.mutagen-profile-migration.json` zabrání opakovanému importu starých dat. Databáze SQLite se kopíruje konzistentní zálohou včetně obnovitelných dat žurnálu/WAL.

Normalizace nastavení uchová přesné původní bajty v `.pre-migration.*.bak`, zapíše pouze současné podporované klíče a výsledek znovu načte. Při chybě obnoví původní soubor; platná normalizovaná data nepřepisuje. Neplatné a budoucí schéma odmítne. Odstraní také neznámé klíče současného schématu. Rollback nejprve vytvoří `.pre-rollback.*.bak` a přijme jen platnou sousední zálohu migrace. Další běžný start obnovená stará nastavení znovu převede; nejde o trvalý režim zpětné kompatibility.
