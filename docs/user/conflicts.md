# Conflicts and recovery / Konflikty a obnova

## English

The conflict inspector displays locally available Mutagen conflict metadata. Remote inspection is separate and runs only after an explicit request. Compare copies before deciding what to recover. Do not use reset, replace, or terminate as a shortcut to recover data.

Manual resolution supports local/local conflicts on macOS, Windows, and Linux. In `two-way-safe`, choose ALPHA or BETA; in `one-way-safe`, ALPHA is the only winner. MutaUI rechecks the exact conflict, briefly pauses the exact session, replaces only the losing copy, resumes it, then verifies both local copies after a Mutagen sync. Close other Mutagen clients first: MutaUI cannot lock independent clients globally. Temporary recovery data is removed after success and retained if recovery is needed. Remote conflicts and unknown modes remain read-only.

A record of interrupted preparation that does not identify the proposed file remains visible for review and cannot authorize restoration. Preserve the record and all current files.

Follow the [conflict inspector](../conflict-inspector.md), [copy comparison](../conflict-diff.md), [recommendations](../conflict-recommendations.md), and [manual resolution](../manual-conflict-resolution.md) guides.

## Česky

Inspektor konfliktů zobrazuje lokálně dostupná metadata konfliktů Mutagenu. Vzdálená inspekce je oddělená a spouští se jen na výslovnou žádost. Než rozhodnete, co obnovit, porovnejte kopie. Reset, nahrazení ani ukončení relace nepoužívejte jako rychlou obnovu dat.

Ruční řešení podporuje místní/místní konflikty v macOS, Windows a Linuxu. V režimu `two-way-safe` vyberte ALPHA nebo BETA; v režimu `one-way-safe` může vyhrát pouze ALPHA. MutaUI znovu ověří přesný konflikt, přesnou relaci krátce pozastaví, nahradí pouze prohrávající kopii, obnoví relaci a po synchronizaci ověří oba místní soubory. Nejdřív zavřete ostatní klienty Mutagenu: MutaUI nedokáže globálně uzamknout nezávislé klienty. Dočasná data pro obnovu po úspěchu odstraní a při potřebě obnovy ponechá. Vzdálené konflikty a neznámé režimy zůstávají pouze pro čtení.

Záznam přerušené přípravy, který neurčuje totožnost navrženého souboru, zůstává viditelný ke kontrole a neopravňuje k obnově. Uchovejte záznam i všechny současné soubory.

Postup popisují [inspektor konfliktů](../conflict-inspector.md), [porovnání kopií](../conflict-diff.md), [doporučení](../conflict-recommendations.md) a [ruční řešení](../manual-conflict-resolution.md).
