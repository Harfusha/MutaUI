# Remote conflict inspection security boundary

The Conflict Inspector uses Paramiko to read a single SSH/SFTP conflict copy after the operator selects the exact conflict and side, selects a private key, and confirms the displayed remote target. It is an opt-in read-only operation; it never modifies the remote endpoint.

## Connection and path controls

- The remote host must already have a matching entry in the user's `known_hosts`. Unknown or changed host keys fail closed.
- The adapter uses only the explicitly selected private key. SSH-agent and implicit key discovery are disabled. The UI does not save a remote password or install keys.
- Reads use SFTP. Symlinks and paths outside the selected endpoint root are rejected.
- The desktop request limits a remote copy to 2 MiB. The service accepts explicit limits up to 16 MiB; there is no desktop size-limit control. Network timeouts default to 10 seconds and cannot exceed 30 seconds.
- A temporary local copy is hashed, classified as text or binary, and deleted when the inspector closes. For local/SSH comparisons, the local copy is kept in the same temporary folder and an explicitly selected diff tool opens both copies. Two remote endpoints are not supported by the diff UI.
- The JSONL audit stores hashes of host and remote target, content hash, size, and host-key fingerprint. It omits usernames, private-key paths, and raw remote paths.

## Verification limits

The source is `src/mutaui/services/remote_inspector.py`; `src/mutaui/ui/conflict_inspector_dialog.py` constructs the desktop request and manages cleanup. Unit tests inject an SSH/SFTP client. The Linux suite in `integration/ssh` starts an isolated OpenSSH server to exercise real SFTP reads, host-key rejection, and audit redaction. Passing this fixture establishes the tested local protocol behavior, not arbitrary external-host or packaged installed-user acceptance. See [acceptance traceability](../acceptance-traceability.md) for dated runs and remaining platform/manual gaps.

## Hranice zabezpečení vzdálené kontroly

Conflict Inspector používá Paramiko ke čtení jedné SSH/SFTP kopie konfliktu až poté, co obsluha vybere konkrétní konflikt i stranu, soukromý klíč a potvrdí zobrazený vzdálený cíl. Jde o dobrovolnou operaci pouze pro čtení; vzdálený cíl nikdy nemění.

### Připojení a cesty

- Vzdálený host musí mít odpovídající záznam v uživatelském `known_hosts`. Neznámý nebo změněný klíč připojení odmítne.
- Adaptér použije pouze výslovně vybraný soukromý klíč. SSH-agent a automatické hledání klíčů jsou vypnuté. UI neukládá vzdálené heslo ani neinstaluje klíče.
- Čtení používá SFTP. Symbolické odkazy a cesty mimo kořen vybraného endpointu odmítne.
- Desktopový požadavek má limit 2 MiB. Služba dovoluje výslovně zadaný limit až 16 MiB, ale desktop nenabízí jeho změnu. Síťový timeout je standardně 10 sekund a nelze nastavit nad 30 sekund.
- Dočasná místní kopie se zahashuje, označí jako textová či binární a smaže při zavření inspektoru. Pro porovnání místní a SSH kopie se obě uloží do stejné dočasné složky a otevřou ve výslovně zvoleném diff nástroji. Dva vzdálené endpointy UI porovnat neumí.
- JSONL audit ukládá hashe hostu a vzdáleného cíle, hash obsahu, velikost a otisk host klíče. Neobsahuje uživatelská jména, cesty ke klíčům ani surové vzdálené cesty.

### Meze ověření

Implementace je v `src/mutaui/services/remote_inspector.py`; desktopový požadavek a úklid kopií řídí `src/mutaui/ui/conflict_inspector_dialog.py`. Jednotkové testy používají vloženého SSH/SFTP klienta. Linuxová sada `integration/ssh` spouští izolovaný OpenSSH server a ověřuje skutečné SFTP čtení, odmítnutí chybného host key a redakci auditu. Úspěch této sady dokládá testované místní chování protokolu, nikoli libovolný externí host nebo nainstalovaný balíček. Datované výsledky a zbývající ruční/platformní ověření uvádí [přehled akceptace](../acceptance-traceability.md).
