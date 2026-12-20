# Manual conflict resolution / Ruční řešení konfliktů

## English

Manual resolution is available for conflicts whose ALPHA and BETA endpoints are
both local on Windows or Linux. In `two-way-safe`, either side can win. In
`one-way-safe`, only ALPHA can win. Unknown or auto-resolved modes are refused.
On macOS and for remote endpoints, inspection is read-only.

Choose the winning copy and confirm the exact session and path once. MutaUI
requires the session to be unpaused, rechecks the current native conflict and
both local files, refuses known overlapping sync sessions, pauses the exact
session, replaces only the losing copy atomically, resumes it, then asks Mutagen
to flush that session. It reports success only after both local copies match the
winner and the conflict disappears.

MutaUI chooses a writable system temporary folder outside both sync roots for
transaction data. It removes that data after verified success and retains it if
recovery is needed. You do not need to choose or maintain a backup folder.

Mutagen does not expose a global lock for independent clients. Close other
Mutagen clients that can change these paths before applying a resolution. MutaUI
checks known sessions and file identity, but cannot stop a separate process from
changing a file during the operation. If state changes or convergence cannot be
verified, MutaUI reports an incomplete result and keeps recovery data.

## Česky

Ruční řešení je dostupné pro konflikty, jejichž koncové body ALPHA i BETA jsou
místní a aplikace běží ve Windows nebo Linuxu. V režimu `two-way-safe` může
vyhrát kterákoli strana; v režimu `one-way-safe` pouze ALPHA. Neznámé a
automaticky řešené režimy aplikace odmítne. Na macOS a u vzdálených koncových bodů je dostupná jen kontrola bez zápisu.

Vyberte vítěznou kopii a jednou potvrďte přesnou relaci a cestu. MutaUI vyžaduje
nepozastavenou relaci, ověří aktuální nativní konflikt i oba místní soubory,
odmítne známé překrývající se relace, přesnou relaci pozastaví, atomicky nahradí
prohrávající kopii, obnoví ji a požádá Mutagen o synchronizaci. Úspěch oznámí až
poté, co se obě místní kopie shodují s vítězem a konflikt zmizí.

MutaUI sama vybere zapisovatelnou systémovou dočasnou složku mimo oba kořeny
synchronizace. Po ověřeném úspěchu transakční data odstraní; při potřebě obnovy
je ponechá. Nemusíte vybírat ani spravovat složku záloh.

Mutagen neposkytuje globální zámek pro nezávislé klienty. Před potvrzením
zavřete ostatní klienty Mutagenu, které mohou tyto cesty měnit. MutaUI kontroluje
známé relace a identitu souborů, nedokáže však zastavit samostatný proces, aby
během operace soubor nezměnil. Při změně stavu nebo neověřeném sjednocení oznámí
neúplný výsledek a ponechá data pro obnovu.
