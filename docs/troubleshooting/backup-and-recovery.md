# Local data and recovery / Místní data a obnova

## English

MutaUI keeps settings, connection profiles, ignore presets, project references,
and local history in its application profile. It does not create backup copies
of settings or imported files. Missing or unreadable settings load defaults; use
a clean profile to start over.

Portable bundles contain only selected preferences and profile data. Import
validates the bundle and shows a preview, then replaces changed local files one
at a time. If an import is interrupted or a write fails, some selected files may
already have changed. MutaUI does not roll back the import.

MutaUI does not back up endpoint contents when creating or replacing a Mutagen
session. Manual conflict resolution keeps temporary transaction data only for
the duration of resolution or recovery. See [controlled
replacement](../controlled-replacement.md), [manual conflict
resolution](../manual-conflict-resolution.md), [settings schema](../reference/app-settings-schema.md),
and [portable bundle schema](../reference/profile-export-schema.md).

## Česky

MutaUI ukládá nastavení, profily připojení, ignore presety, odkazy na projekty a
místní historii do profilu aplikace. Nevytváří záložní kopie nastavení ani
importovaných souborů. Chybějící nebo nečitelná nastavení načte jako výchozí;
pro nový začátek použijte čistý profil.

Přenosný balíček obsahuje jen vybrané preference a data profilů. Import balíček
ověří a ukáže náhled, pak postupně atomicky nahradí změněné místní soubory. Při
přerušení nebo chybě zápisu už mohou být některé soubory změněné. MutaUI import
nevrací.

MutaUI při vytvoření ani nahrazení relace Mutagenu nezálohuje obsah endpointů.
Ruční řešení konfliktu uchovává dočasná transakční data pouze po dobu řešení či
obnovy. Viz [řízené
nahrazení](../controlled-replacement.md), [ruční řešení
konfliktů](../manual-conflict-resolution.md), [schéma
nastavení](../reference/app-settings-schema.md) a [schéma přenosného
balíčku](../reference/profile-export-schema.md).
