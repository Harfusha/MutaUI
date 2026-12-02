# Backup and recovery / Záloha a obnova

## English

Before replacing a session, preserve any data backup you need and inspect the
operation preview. Session replacement preserves configuration for best-effort
recreation; it does not back up endpoint contents or restore sync history.
Manual conflict resolution has its own backup of both local files. If a file or
native conflict changes after preview, review a fresh state before proceeding.

### Application data and upgrades

Normal startup performs supported profile-location, settings, and SQLite history
migrations before opening the GUI. The old profile files are retained, and a
completed migration receipt prevents repeated imports from the old location.
Runtime uses the current profile and schema, not a legacy compatibility mode.
See the [settings schema](../reference/app-settings-schema.md) for paths and
one-time migration rules.

Settings normalization keeps exact original bytes in a sibling
`.pre-migration.*.bak`. Successful settings writes also maintain
`settings.json.last-valid.bak`; if the main JSON is missing or corrupt, loading
can recover this valid copy and preserve corrupt bytes separately. Invalid or
newer-schema data that cannot be migrated remains untouched; the GUI uses
validated in-memory values and shows a warning. A newer schema also blocks
subsequent writes. Inspect the retained original before explicitly saving repaired
settings. If history cannot be opened, the GUI falls back to in-memory history.

The settings rollback service accepts only a valid sibling migration backup and
creates a pre-rollback copy. It is a developer recovery API, not an exposed GUI
command. A subsequent normal launch migrates restored old settings again.

Portable import previews preferences, profiles, ignore presets, and optional project references before
writing. All serialization completes in staging first. A private durable journal
covers changed files and the settings recovery sidecar; startup can roll back an
interrupted transaction. Recovery refuses to overwrite a newer external edit and
retains the journal and backups for review. Portable
bundles exclude session notes, native Mutagen state, history, and provenance,
so they are not a full application or endpoint backup.

See [manual conflict resolution](../manual-conflict-resolution.md),
[controlled replacement](../controlled-replacement.md), and
[portable profile schema](../reference/profile-export-schema.md).

## Česky

Před nahrazením relace uchovejte potřebnou zálohu dat a zkontrolujte náhled akce.
Nahrazení uchovává konfiguraci pro případné opětovné vytvoření; nezálohuje obsah
endpointů ani neobnovuje historii synchronizace. Ruční řešení konfliktu vytváří
samostatnou zálohu obou místních souborů. Změní-li se soubor nebo nativní konflikt
po náhledu, před pokračováním zkontrolujte nový stav.

### Data aplikace a aktualizace

Běžný start provede podporované migrace umístění profilu, nastavení a SQLite
historie před otevřením GUI. Původní soubory zůstanou zachované a záznam dokončené
migrace brání opakovanému importu ze starého umístění. Běh aplikace používá
současný profil a schéma, nikoli režim zpětné kompatibility. Cesty a pravidla
jednorázové migrace popisuje [schéma nastavení](../reference/app-settings-schema.md).

Normalizace uchová přesné původní bajty v sousední `.pre-migration.*.bak`.
Úspěšné uložení udržuje také `settings.json.last-valid.bak`; chybějící nebo
syntakticky poškozený hlavní JSON lze při načtení obnovit z této platné kopie a
poškozené bajty zachovat zvlášť. Neplatná data nebo novější schéma, které nelze
migrovat, zůstanou beze změny. GUI použije validované hodnoty v paměti a ukáže
varování; novější schéma také blokuje další zápisy. Před výslovným uložením
opravených hodnot zkontrolujte původní data. Nedostupnou historii může GUI
nahradit historií v paměti.

Služba rollbacku přijímá pouze platnou sousední zálohu migrace a nejprve vytvoří
kopii před obnovou. Jde o vývojářské API, nikoli příkaz dostupný v GUI. Další
běžný start obnovená stará nastavení znovu migruje.

Přenosný import nejprve ukáže preference, profily, ignore presety a volitelné odkazy na projekty. Vytváří
nejprve ověřené kopie v pracovním adresáři a před zápisem soukromý trvalý žurnál
včetně záložní generace nastavení. Start umí přerušenou transakci vrátit. Novější
externí změny obnova nepřepíše; ponechá žurnál i zálohy pro kontrolu. Balíček neobsahuje poznámky relací, nativní
stav Mutagenu, historii ani záznamy vytvoření, takže nejde o úplnou zálohu
aplikace nebo endpointů.

Viz [ruční řešení konfliktu](../manual-conflict-resolution.md),
[řízené nahrazení](../controlled-replacement.md) a
[schéma přenosu profilů](../reference/profile-export-schema.md).
