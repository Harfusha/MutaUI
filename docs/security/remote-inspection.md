# Remote conflict inspection security boundary

The Conflict Inspector uses Paramiko to read a single SSH/SFTP conflict copy after the operator selects the exact conflict and side, selects a private key, and confirms the displayed remote target. It is an opt-in read-only operation; it never modifies the remote endpoint.

## Connection and path controls

- The remote host must already have a matching entry in the user's `known_hosts`. Unknown or changed host keys fail closed.
- The adapter uses only the explicitly selected private key. SSH-agent and implicit key discovery are disabled. The UI does not save a remote password or install keys.
- Reads use SFTP. Observed symlinks and paths outside the selected endpoint root are rejected. When the server supports open-file metadata, it is checked against the selected path before reading and checked again afterward, alongside the final path metadata.
- The desktop request limits a remote copy to 2 MiB. The service accepts explicit limits up to 16 MiB; there is no desktop size-limit control. The complete operation shares one wall-clock limit, normally 10 seconds and at most 30 seconds, including connection and SFTP setup. Each network operation receives only the remaining time. Cancelling closes registered SSH/SFTP resources and discards late results.
- A temporary local copy is hashed, classified as text or binary, and deleted when the inspector closes. For local/SSH comparisons, the local copy is kept in the same temporary folder and an explicitly selected diff tool opens both copies. Two remote endpoints are not supported by the diff UI.
- The JSONL audit stores hashes of host and remote target, content hash, size, and host-key fingerprint. It omits usernames, private-key paths, and raw remote paths.

## Verification limits

SFTP path inspection and opening are separate server operations. Metadata checks
detect observed changes but do not provide an atomic no-follow or file-identity
guarantee against a process concurrently replacing remote paths. This feature
remains a bounded read of a trusted endpoint, never an authority for a remote
write. An operating-system name lookup or a non-cooperating SSH implementation
can finish in the background after cancellation; the caller returns within its
budget, no later artifact is delivered, and later network steps are refused.

The source is `src/mutaui/services/remote_inspector.py`; `src/mutaui/ui/conflict_inspector_dialog.py` constructs the desktop request and manages cleanup. Unit tests inject an SSH/SFTP client. The Linux suite in `integration/ssh` starts an isolated OpenSSH server to exercise real SFTP reads, host-key rejection, and audit redaction. Passing this fixture establishes the tested local protocol behavior, not arbitrary external-host or packaged installed-user acceptance. See [acceptance traceability](../acceptance-traceability.md) for dated runs and remaining platform/manual gaps.

## Hranice zabezpečení vzdálené kontroly

Conflict Inspector používá Paramiko ke čtení jedné SSH/SFTP kopie konfliktu až poté, co obsluha vybere konkrétní konflikt i stranu, soukromý klíč a potvrdí zobrazený vzdálený cíl. Jde o dobrovolnou operaci pouze pro čtení; vzdálený cíl nikdy nemění.

### Připojení a cesty

- Vzdálený host musí mít odpovídající záznam v uživatelském `known_hosts`. Neznámý nebo změněný klíč připojení odmítne.
- Adaptér použije pouze výslovně vybraný soukromý klíč. SSH-agent a automatické hledání klíčů jsou vypnuté. UI neukládá vzdálené heslo ani neinstaluje klíče.
- Čtení používá SFTP. Zjištěné symbolické odkazy a cesty mimo kořen vybraného endpointu odmítne. Pokud server poskytuje metadata otevřeného souboru, porovná je před čtením s vybranou cestou a po čtení je zkontroluje znovu společně s aktuálními metadaty cesty.
- Desktopový požadavek má limit 2 MiB. Služba dovoluje výslovně zadaný limit až 16 MiB, ale desktop nenabízí jeho změnu. Celá operace sdílí jeden časový limit, standardně 10 sekund a nejvýše 30 sekund, včetně připojení a přípravy SFTP. Každý síťový krok dostane pouze zbývající čas. Zrušení uzavře registrovaná SSH/SFTP spojení a zahodí pozdní výsledky.
- Dočasná místní kopie se zahashuje, označí jako textová či binární a smaže při zavření inspektoru. Pro porovnání místní a SSH kopie se obě uloží do stejné dočasné složky a otevřou ve výslovně zvoleném diff nástroji. Dva vzdálené endpointy UI porovnat neumí.
- JSONL audit ukládá hashe hostu a vzdáleného cíle, hash obsahu, velikost a otisk host klíče. Neobsahuje uživatelská jména, cesty ke klíčům ani surové vzdálené cesty.

### Meze ověření

Kontrola cesty a otevření souboru jsou samostatné operace serveru SFTP. Metadata
odhalí zjištěné změny, ale nezaručují atomické odmítnutí odkazu ani neměnnou
identitu souboru proti procesu, který současně nahrazuje vzdálenou cestu. Funkce
zůstává omezeným čtením důvěryhodného endpointu a nikdy neopravňuje ke vzdálenému
zápisu. Překlad jména v operačním systému nebo nespolupracující SSH implementace
může po zrušení doběhnout na pozadí; volající se vrátí v časovém limitu, žádný
pozdní artefakt nepředá a další síťové kroky odmítne.

Implementace je v `src/mutaui/services/remote_inspector.py`; desktopový požadavek a úklid kopií řídí `src/mutaui/ui/conflict_inspector_dialog.py`. Jednotkové testy používají vloženého SSH/SFTP klienta. Linuxová sada `integration/ssh` spouští izolovaný OpenSSH server a ověřuje skutečné SFTP čtení, odmítnutí chybného host key a redakci auditu. Úspěch této sady dokládá testované místní chování protokolu, nikoli libovolný externí host nebo nainstalovaný balíček. Datované výsledky a zbývající ruční/platformní ověření uvádí [přehled akceptace](../acceptance-traceability.md).
