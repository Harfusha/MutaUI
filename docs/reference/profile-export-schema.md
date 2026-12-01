# Profile export schema / Schéma přenosu profilů

## English

`src/mutaui/services/portable_bundle.py` defines portable schema version 1 with a 5 MiB maximum. The JSON envelope contains exactly `schema_version`, `created_at`, `created_with`, `app_version`, `platform`, `machine_paths_included`, `items`, and `checksum`. Its SHA-256 checksum covers canonical JSON for the envelope without `checksum`; it detects content changes, not the identity or trustworthiness of its author.

### Bundle items and current UI support

| Item | Format | Current desktop behavior |
| --- | --- | --- |
| `connection_profiles` | List of validated profile records | Exported; import previews create/merge/skip choices |
| `preferences` | Object restricted to `PREFERENCE_KEYS` | Exported; import applies individually selected preferences |
| `ignore_presets` | List of validated preset records | Exported; import previews create/replace/skip choices |
| `project_references` | List of metadata objects | Present in schema; desktop export leaves it empty and desktop import does not apply it |

Do not use a portable bundle as a complete project or profile-directory backup. It excludes executable paths, session notes, creation provenance, Mutagen session state, and history. The current preference allowlist includes display language/theme, new-sync profile, favorites, notification thresholds, and tray preferences; it does not include every application setting.

Absolute local endpoint paths are redacted by default. Including them requires an explicit choice recorded by `machine_paths_included`. URL password components are redacted, but endpoint names, usernames, remote paths, labels, and tags can still identify a machine or project. Review the exported file before sharing it. Imported endpoint URLs containing embedded credentials are rejected.

Import checks the exact schema and item keys, checksum, size, profile records, allowed preferences, and preset records before the preview. Profile IDs must be unique. Applying an import rechecks both the connection-profile and ignore-preset stores for changes since the preview. It snapshots the affected local files and attempts to restore them if a later write fails, reporting any recovery errors. This is a multi-file operation with rollback, not one atomic transaction across the entire profile directory.

The desktop flow is implemented in `src/mutaui/ui/controllers/settings_bundle_controller.py`. See [settings storage](app-settings-schema.md) for migration and [backup and recovery](../troubleshooting/backup-and-recovery.md) for a full local backup.

## Česky

`src/mutaui/services/portable_bundle.py` definuje přenosné schéma verze 1 s limitem 5 MiB. JSON obálka obsahuje přesně `schema_version`, `created_at`, `created_with`, `app_version`, `platform`, `machine_paths_included`, `items` a `checksum`. SHA-256 se počítá z kanonického JSON bez `checksum`; ověřuje změnu obsahu, nikoli autora nebo jeho důvěryhodnost.

`items` obsahuje profily připojení, povolené preference, ignore presety a `project_references`. Desktopové UI exportuje a importuje první tři položky. Pole `project_references` je součástí schématu, ale UI jej exportuje prázdné a při importu neuplatňuje. Profily nabízejí vytvořit/sloučit/přeskočit, presety vytvořit/nahradit/přeskočit a preference se vybírají jednotlivě.

Balíček nenahrazuje úplnou zálohu profilu nebo projektu. Neobsahuje cesty k programům, poznámky relací, údaje pro opětovné vytvoření relace, stav Mutagenu ani historii. Exportuje jen preference uvedené v `PREFERENCE_KEYS`, nikoli všechna nastavení aplikace.

Absolutní místní endpointy se standardně skryjí; jejich zahrnutí vyžaduje výslovnou volbu zaznamenanou v obálce. Hesla v URL se redigují, názvy endpointů, uživatelé, vzdálené cesty, štítky a tagy ale mohou zůstat. Před sdílením obsah zkontrolujte. Import odmítá URL endpointů s vloženými přihlašovacími údaji.

Import ověří strukturu, součet, velikost a záznamy před náhledem. Před zápisem znovu kontroluje změny úložišť profilů a presetů. Uloží původní podobu dotčených souborů a při pozdější chybě se pokusí je obnovit; případné chyby obnovy zobrazí. Jde o více zápisů s rollbackem, nikoli o jedinou atomickou transakci celého profilu.
