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
newer-schema data that cannot be migrated stops normal startup with an error;
keep the original profile and investigate the reported problem rather than
repeatedly overwriting it.

The settings rollback service accepts only a valid sibling migration backup and
creates a pre-rollback copy. It is a developer recovery API, not an exposed GUI
command. A subsequent normal launch migrates restored old settings again.

Portable import previews preferences, profiles, and ignore presets before
writing. It keeps per-file backups and attempts to restore the affected files
if an import stage fails; the error dialog reports rollback failures. Portable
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
migrovat, zastaví běžný start s chybou. Ponechte původní profil a řešte konkrétní
hlášení místo opakovaného přepisování.

Služba rollbacku přijímá pouze platnou sousední zálohu migrace a nejprve vytvoří
kopii před obnovou. Jde o vývojářské API, nikoli příkaz dostupný v GUI. Další
běžný start obnovená stará nastavení znovu migruje.

Přenosný import nejprve ukáže preference, profily a ignore presety. Vytváří
zálohy jednotlivých souborů a při chybě se pokusí obnovit dotčené soubory;
případné chyby obnovy uvede dialog. Balíček neobsahuje poznámky relací, nativní
stav Mutagenu, historii ani záznamy vytvoření, takže nejde o úplnou zálohu
aplikace nebo endpointů.

Viz [ruční řešení konfliktu](../manual-conflict-resolution.md),
[řízené nahrazení](../controlled-replacement.md) a
[schéma přenosu profilů](../reference/profile-export-schema.md).
