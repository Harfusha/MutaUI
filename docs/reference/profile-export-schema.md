# Profile export schema / Schéma přenosu profilů

## English

`src/mutaui/services/portable_bundle.py` defines portable schema version 1 with a 5 MiB maximum. The JSON envelope contains exactly `schema_version`, `created_at`, `created_with`, `app_version`, `platform`, `machine_paths_included`, `items`, and `checksum`. Its SHA-256 checksum covers canonical JSON for the envelope without `checksum`; it detects content changes, not the identity or trustworthiness of its author.

### Bundle items and current UI support

| Item | Format | Current desktop behavior |
| --- | --- | --- |
| `connection_profiles` | List of validated profile records | Exported; import previews create/merge/skip choices |
| `preferences` | Object restricted to `PREFERENCE_KEYS` | Exported; import applies individually selected preferences |
| `ignore_presets` | List of validated preset records | Exported; import previews create/replace/skip choices |
| `project_references` | Up to 1,000 records with `id`, `name`, absolute/redacted `path`, and `created_at` | Exported; optional import previews create/replace/skip and local path selection |

Do not use a portable bundle as a complete project or profile-directory backup. It excludes executable paths, session notes, creation provenance, Mutagen session state, and history. Project references are bookmarks only. Project YAML, hook bodies, lock files and sessions are neither exported nor applied. Project rows default to **Skip**. A redacted path or a path from another operating system requires **Choose file…** before **Create new** becomes available; this binds the selected local path to the exact imported ID. A conflicting ID can be replaced explicitly, while duplicate local paths are rejected. Project references participate in the same recoverable transaction as preferences and profiles.

The current preference allowlist includes display language/theme, new-sync profile, favorites, notification thresholds, and tray preferences; it does not include every application setting.

Absolute local endpoint paths are redacted by default. Including them requires an explicit choice recorded by `machine_paths_included`. URL password components are redacted, but endpoint names, usernames, remote paths, labels, and tags can still identify a machine or project. Review the exported file before sharing it. Imported endpoint URLs containing embedded credentials are rejected.

Export writes directly to the selected destination. If that file exists, it is replaced.

Import reads at most 5 MiB and checks the exact schema, checksum, bounded records, allowed preferences, and unique profile/preset/project IDs before preview. Applying it rechecks the stores against the preview, serializes and validates every selected change in an isolated staging directory, then records exact before/after bytes in `.portable-import-transaction.json` before touching live data. The settings file and `settings.json.last-valid.bak` participate in the same transaction. Choose **Apply selected** in the preview to import directly; no second confirmation appears. The UI publishes imported preferences only after commit.

A per-profile advisory lock serializes MutaUI writers. Every changed existing file receives a private `.pre-import.<id>.bak`. On an ordinary write failure or the next startup after interruption, recovery restores only files that still match this import's recorded generations. A newer external edit stops recovery and preserves both the files and journal for inspection. Keep them together and resolve the conflicting change before retrying startup. Individual replacements are atomic; the set of files is recoverable, not an operating-system atomic multi-file write. Content checks cannot make an uncooperative external editor obey the application lock. File data and parent directories are flushed on POSIX; Windows uses file flushing and its filesystem replacement guarantees.

The desktop flow is implemented in `src/mutaui/ui/controllers/settings_bundle_controller.py`. See [settings storage](app-settings-schema.md) for migration and [backup and recovery](../troubleshooting/backup-and-recovery.md) for a full local backup.

## Česky

`src/mutaui/services/portable_bundle.py` definuje přenosné schéma verze 1 s limitem 5 MiB. JSON obálka obsahuje přesně `schema_version`, `created_at`, `created_with`, `app_version`, `platform`, `machine_paths_included`, `items` a `checksum`. SHA-256 se počítá z kanonického JSON bez `checksum`; ověřuje změnu obsahu, nikoli autora nebo jeho důvěryhodnost.

`items` obsahuje profily připojení, povolené preference, ignore presety a `project_references`. Desktopové UI exportuje všechny čtyři položky a nabízí jejich výslovný import. Odkazy na projekty obsahují nejvýše 1 000 záznamů s přesnými poli `id`, `name`, absolutní nebo redigovanou `path` a `created_at`. Neobsahují YAML, hooky, soubory zámků ani relace. Profily nabízejí vytvořit/sloučit/přeskočit, presety vytvořit/nahradit/přeskočit a preference se vybírají jednotlivě.

Odkazy na projekty mají výchozí volbu **Přeskočit**. Pro redigovanou cestu nebo cestu z jiného OS nejprve použijte **Vybrat soubor…**; zvolená místní cesta se naváže na konkrétní importované ID. Poté lze výslovně vytvořit odkaz nebo nahradit konfliktní ID. Duplicitní místní cesty se odmítají. Odkazy jsou součástí stejné obnovitelné transakce jako ostatní importovaná data; samotné projekty se nemění ani nespouštějí.

Balíček nenahrazuje úplnou zálohu profilu nebo projektu. Neobsahuje cesty k programům, poznámky relací, údaje pro opětovné vytvoření relace, stav Mutagenu ani historii. Exportuje jen preference uvedené v `PREFERENCE_KEYS`, nikoli všechna nastavení aplikace.

Absolutní místní endpointy se standardně skryjí; jejich zahrnutí vyžaduje výslovnou volbu zaznamenanou v obálce. Hesla v URL se redigují, názvy endpointů, uživatelé, vzdálené cesty, štítky a tagy ale mohou zůstat. Před sdílením obsah zkontrolujte. Import odmítá URL endpointů s vloženými přihlašovacími údaji.

Export zapisuje přímo do zvoleného umístění. Pokud soubor existuje, nahradí jej.

Import načte nejvýše 5 MiB, ověří strukturu, součet, velikost a jedinečná ID záznamů před náhledem. Před zápisem znovu kontroluje změny úložišť, připraví a ověří všechny vybrané soubory v odděleném pracovním adresáři a zapíše přesné původní i nové bajty do `.portable-import-transaction.json`. Nastavení i `settings.json.last-valid.bak` patří do stejné transakce. Volba **Použít vybrané** v náhledu import rovnou provede bez dalšího potvrzení. UI použije nové preference až po dokončení.

Zámek profilu koordinuje zápisy MutaUI a soubory se soukromými zálohami `.pre-import.<id>.bak` uchovávají původní data. Při chybě nebo dalším startu po přerušení se obnoví jen soubory, které stále odpovídají generaci zaznamenané importem. Novější externí změna obnovu zastaví; soubory i žurnál zůstanou pro kontrolu. Zachovejte je společně a konflikt vyřešte před dalším startem. Jednotlivé náhrady jsou atomické, celá sada souborů je obnovitelná transakce. Externí editor nemusí respektovat zámek aplikace. Na POSIX se flushují i adresáře; Windows využívá flush souborů a záruky náhrady svého souborového systému.
