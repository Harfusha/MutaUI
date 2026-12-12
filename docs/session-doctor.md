# Session Doctor / Diagnostika relace

## English

Session Doctor is an offline, deterministic interpretation of typed Mutagen
snapshots. It does not execute commands or attempt recovery. Findings include
severity, certainty, evidence, observation time, an explanation, a safe next
step, and a Mutagen documentation link. Automated fixes stay disabled.

Findings are authoritative only when the CLI is configured, the daemon answered,
both sync and forwarding snapshots are no more than 60 seconds old, and the
snapshot is not stale. Missing timestamps, an offline daemon, or a failed list
query produce an explicit unknown or stale summary. An empty list alone never
proves that everything is healthy.

Rules cover daemon and CLI availability, stale snapshots, SSH authentication
and host trust, disconnected endpoints, root and scanning problems, conflicts,
permissions, symbolic links, staging, forwarding failures, session errors, and
intentional pause or manual mode. High CPU is only a suspected finding when a
recent process measurement exists. A short in-memory trend compares complete
snapshots while the app is open; it is not saved across launches. Open
**Diagnostics → Troubleshoot…** for explanations and user-invoked next steps.

## Support bundle and privacy

Use **Copy Safe Summary** under **Diagnostics → Reports and Support** for a
sanitized clipboard summary in the current app language. **Support Bundle**
opens export options with the safe report selected by default. The dialog shows
a preview or disclosure for the selected export. Saving always uses a file path
you choose; MutaUI does not upload reports.

The safe diagnostics report uses a fixed allowlist. It includes app and OS
family, Python and Qt versions, whether a Mutagen version was reported, daemon
and session summaries, observation ages, safe problem codes, an optional
numeric CI build ID, resource measurements, and recent event counts. Exact OS
release and Mutagen version are redacted. Event text, session and endpoint
identifiers, names, paths, hostnames, usernames, and raw errors are excluded.

The local self-check reports app and settings path availability, SQLite
integrity, and Python, Qt, and Mutagen CLI versions. Its CLI version query does
not start the daemon. It makes no remote writes and creates no export file.

A full session snapshot can contain local paths, endpoint addresses, usernames,
session IDs and names, and raw errors. Support Bundle shows a sensitivity notice
and content preview before Save; it notes when the preview is truncated. The safe
clipboard summary and safe JSON report use the allowlist above and do not ask
for confirmation. Copying full diagnostic text can include paths, binary
locations, usernames, and errors; that direct clipboard action asks first, with
**No** as the default.

## Language and report formats

Summary headings, severity labels, generated remedy steps, and known issue
explanations follow the current UI language. Unmapped explanations and
technical values remain in their source form. Recognized derived session
states are localized in the UI, copied summaries, and Markdown reports. JSON
keeps stable Mutagen state values, property names, issue codes, and commands.
Copied summaries and exported reports use the same endpoint-aware remedy
generator as the visible diagnosis.

Session-specific findings are marked **Confirmed** only when the overall report
is authoritative; otherwise they are **Suspected**. Copied summaries and reports
preserve that certainty and label the snapshot as current or unverified. JSON
reports expose the same state as `snapshot_authoritative`.
If the native session state is `error` or `halted` but no session finding exists,
the copied summary and exported report include the visible fallback error with
its confirmed or suspected certainty.

The local session log snapshot is limited to 500 recent app events and 1,200
lines from a local log file you select. Raw event messages and monitored log
lines are omitted by default. Each has a separate unchecked opt-in control and
the dialog marks selected text as sensitive because it may contain local paths,
endpoint addresses, session IDs or names, usernames, credentials, or error text.
Review the preview before sharing. The snapshot does not include the monitored
log file's path.

## Česky

Session Doctor je offline deterministická interpretace typovaných snímků
Mutagenu. Nespouští příkazy ani se nepokouší obnovovat stav. Nálezy obsahují
závažnost, míru jistoty, důkazy, čas pozorování, vysvětlení, bezpečný další krok
a odkaz do dokumentace Mutagenu. Automatické opravy zůstávají vypnuté.

Nález je autoritativní pouze při nakonfigurovaném CLI, dostupném démonu,
snímcích synchronizace i přeposílání starých nejvýše 60 sekund a snímku, který
není označen jako zastaralý. Chybějící čas, nedostupný démon nebo selhání dotazu
na seznam vytvoří výslovný stav „neznámý“ nebo „zastaralý“. Prázdný seznam sám o
sobě nedokazuje, že je vše v pořádku.

Nálezy pro konkrétní relaci jsou označené jako **Potvrzeno** pouze při
autoritativním celkovém reportu; jinak jako **Podezření**. Kopírované souhrny a
reporty tuto míru jistoty zachovávají a označí snímek jako aktuální nebo
neověřený. JSON používá stejné vyjádření v poli `snapshot_authoritative`.
Pokud nativní stav relace hlásí `error` nebo `halted`, ale report neobsahuje
nález pro relaci, kopírovaný souhrn i export obsahují viditelnou náhradní chybu
a její míru jistoty.

Pravidla pokrývají dostupnost démona a CLI, zastaralé snímky, SSH ověření a
důvěru v hostitele, odpojené koncové body, problémy s kořeny a skenováním,
konflikty, oprávnění, symbolické odkazy, staging, chyby přeposílání, chyby
relací a záměrnou pauzu či ruční režim. Vysoké vytížení CPU je pouze podezřením,
pokud existuje čerstvé měření procesů. Krátký trend v paměti porovnává úplné
snímky během běhu aplikace; mezi spuštěními se neukládá. V **Diagnostice →
Řešení potíží…** jsou vysvětlení a další kroky, které spouští uživatel.

## Sada podpory a soukromí

Volba **Kopírovat bezpečný souhrn** v části **Diagnostika → Zprávy a podpora**
vloží do schránky sanitizovaný souhrn v aktuálním jazyce aplikace. **Sada
podpory** otevře možnosti exportu s předvoleným bezpečným reportem. Dialog
zobrazí náhled nebo informaci o vybraném exportu. Cestu k souboru vždy vybíráte
sami; MutaUI reporty nikam nenahrává.

Bezpečný diagnostický report používá pevný seznam povolených polí. Obsahuje
aplikaci a rodinu operačního systému, verze Pythonu a Qt, informaci, zda bylo
zjištěno číslo verze Mutagenu, souhrny démona a relací, stáří pozorování,
bezpečné kódy problémů, případné číselné ID běhu CI, měření prostředků a počty
nedávných událostí. Přesná verze operačního systému a Mutagenu se skryje. Texty
událostí, identifikátory relací a koncových bodů, názvy, cesty, hostitelé,
uživatelská jména a původní chybové zprávy se vynechají.

Místní diagnostická kontrola hlásí dostupnost cest k aplikaci a nastavení,
integritu SQLite a verze Pythonu, Qt a Mutagen CLI. Dotaz na verzi CLI nespustí
démona. Nemění vzdálený stav a nevytváří exportní soubor.

Úplný snímek relací může obsahovat místní cesty, adresy endpointů, uživatelská
jména, ID a názvy relací i původní chybová hlášení. Sada podpory zobrazí upozornění
na citlivost a náhled obsahu před uložením; uvede i případné zkrácení náhledu.
Bezpečný souhrn ve schránce a bezpečný JSON report používají výše uvedený seznam
povolených polí a potvrzení nevyžadují. Kopírování úplného diagnostického textu
může obsahovat cesty, umístění binárek, uživatelská jména a chyby; tato přímá
akce se schránkou se nejdřív zeptá, s výchozí volbou **Ne**.

## Jazyk a formáty reportu

Nadpisy souhrnu, úrovně závažnosti, navržené kroky a známá vysvětlení následují
jazyk rozhraní. Nepřeložená vysvětlení a technické hodnoty zůstávají v původním
jazyce. Rozpoznané odvozené stavy relací se překládají v rozhraní, souhrnu i
Markdown reportu. JSON zachovává stabilní hodnoty stavů Mutagenu, názvy polí,
kódy problémů a příkazy. Kopírované souhrny i exportované reporty používají
stejný generátor kroků podle koncového bodu jako viditelná diagnostika.

Místní snímek protokolů obsahuje nejvýše 500 nedávných událostí aplikace a
1 200 řádků z místního souboru protokolu, který vyberete. Původní texty
událostí a sledované řádky protokolu jsou ve výchozím stavu vynechány. Každý
obsah má samostatnou nezaškrtnutou volbu; dialog označí vybraný text jako
citlivý, protože může obsahovat místní cesty, adresy endpointů, ID nebo názvy
relací, uživatelská jména, přihlašovací údaje nebo texty chyb. Před sdílením
prohlédněte náhled. Cesta sledovaného souboru se do snímku nevkládá.
