# SSH profiles / SSH profily

Mutagen manages SSH transport for sync and forwarding sessions. The SSH profile manager uses the local OpenSSH client to inspect configuration and run an explicit connection test. Separately, [remote conflict inspection](remote-inspection.md) uses a read-only Paramiko/SFTP connection and a user-selected private key; it does not copy or export key material. Read the official [Mutagen SSH transport guide](https://mutagen.io/documentation/transports/ssh) before configuring a remote endpoint.

## Inspect an existing profile

Open **Settings → Connection Profiles → Inspect SSH Profiles…** to inspect aliases from `~/.ssh/config` and bounded `Include` files. MutaUI reads those files without writing them. Select an alias and choose **Resolve with ssh -G** to display effective local options without connecting to the host. `ssh -G` evaluates `Host` and `Match` blocks, so a `Match exec` condition can execute its command locally during resolution. MutaUI asks before running it and defaults to **No**. Direct callers of `resolve_ssh_options` must explicitly pass `allow_match_exec=True` for the same reason. The connection test can also run local commands configured for the alias, such as `Match exec` during configuration evaluation or `ProxyCommand` when establishing the connection. `LocalCommand` can run after a successful connection when `PermitLocalCommand` is enabled. Its confirmation warns about local commands and defaults to **Cancel**. The test uses batch mode with `StrictHostKeyChecking=yes` on a new target connection (`ControlPath=none`). It disables automatic target host-key updates (`UpdateHostKeys=no`), secondary IP-address key checking (`CheckHostIP=no`), and configured port forwarding (`ClearAllForwardings=yes`). It ends the remote shell with `exit 0`, which is supported by standard Unix and Windows shells without requiring a separate `true` executable.

Configuration reads accept regular files only and read at most 1 MiB per file,
with at most 64 included files and eight nesting levels. A changing or oversized
file is reported instead of being used as a complete profile. OpenSSH commands
have closed standard input, a finite execution timeout, and a combined 1 MiB
output budget; truncated output is not presented as a successful inspection.

Resolution and connection tests run in the background. **Done**, **Esc**, and
the window close control all ask for confirmation while an operation is running.
After the dialog closes, late results are discarded without reopening a message
box. An OpenSSH process already running can continue until it completes or reaches
its execution timeout. A completed connection-test result appears in the details
panel and is announced to an active screen reader.

## Host key errors

An unknown host key or a key that changed is a security check, not a setup shortcut. Confirm the host fingerprint with its administrator through a trusted channel and update OpenSSH configuration only after verification. MutaUI does not write SSH configuration or display private-key contents. Its connection test retains strict target host-key verification while disabling automatic additions to the target key database. Configured helpers, including jump-host connections, have separate behavior and may make their own changes. Do not bypass a mismatch to make a test pass.

## Before creating a Mutagen session

1. Confirm that the local OpenSSH client works with the alias and identity you intend to use.
2. Verify host identity and network access independently.
3. In MutaUI, inspect the selected alias and run the explicit connection check only when you intend to connect.
4. In the sync or forward wizard, review the remote endpoint and complete operation preview before creating a session.

SSH authentication and host-key behavior are also described in the [SSH user guide](user/ssh.md). Use the [troubleshooting guide](troubleshooting.md#ssh-connection-fails) for connection failures.

## Kontrola SSH profilů

SSH transport synchronizačních a přesměrovacích relací spravuje Mutagen. Správce SSH profilů používá místního klienta OpenSSH pro kontrolu konfigurace a výslovný test spojení. Samostatná [inspekce vzdáleného konfliktu](remote-inspection.md) používá spojení Paramiko/SFTP pouze pro čtení a uživatelem vybraný soukromý klíč; klíč nekopíruje ani neexportuje. Před nastavením vzdáleného endpointu si přečtěte oficiální [dokumentaci SSH transportu Mutagenu](https://mutagen.io/documentation/transports/ssh).

### Kontrola existujícího profilu

V **Nastavení → Profily připojení** otevřete kontrolu SSH profilů (**Inspect SSH Profiles…** v anglickém rozhraní). Zobrazí aliasy z `~/.ssh/config` a omezeně načítaných souborů `Include`, které nemění. Vyberte alias a spusťte **Resolve with ssh -G** pro zobrazení efektivních místních voleb bez připojení k hostiteli. `ssh -G` vyhodnocuje bloky `Host` a `Match`, takže podmínka `Match exec` může při zjišťování spustit svůj místní příkaz. MutaUI se před spuštěním ptá a výchozí volbou je **Ne**. Přímí volající `resolve_ssh_options` musí ze stejného důvodu výslovně předat `allow_match_exec=True`. Test spojení může spustit také místní příkazy nastavené pro alias, například `Match exec` při vyhodnocování konfigurace nebo `ProxyCommand` při navazování spojení. `LocalCommand` může běžet po úspěšném připojení, pokud je zapnuto `PermitLocalCommand`. Potvrzení testu upozorňuje na místní příkazy a výchozí volbou je **Zrušit**. Test používá dávkový režim a `StrictHostKeyChecking=yes` v novém spojení s cílem (`ControlPath=none`). Zakazuje automatické aktualizace klíčů cílového hostitele (`UpdateHostKeys=no`), doplňkovou kontrolu klíče podle IP adresy (`CheckHostIP=no`) a nastavená přesměrování portů (`ClearAllForwardings=yes`).

Načítají se pouze běžné soubory, nejvýše 1 MiB z každého, s limitem 64 souborů
a osmi úrovní zanoření. Změněný nebo příliš velký soubor se ohlásí místo použití
jako úplný profil. Příkazy OpenSSH mají uzavřený standardní vstup, časový limit
a společný limit výstupu 1 MiB; neúplný výstup se nezobrazí jako úspěšná kontrola.

Načtení efektivních voleb a test spojení běží na pozadí. **Hotovo**, **Esc** i křížek
okna během operace vyžadují potvrzení zavření. Po zavření se pozdní výsledky zahodí
a neotevřou další zprávu. Již běžící proces OpenSSH může pokračovat do dokončení
nebo vypršení svého časového limitu. Výsledek dokončeného testu spojení se zobrazí
v panelu podrobností a oznámí aktivní čtečce obrazovky.

### Chyba host klíče

Neznámý nebo změněný host klíč je bezpečnostní kontrola, ne překážka k obejití. Ověřte fingerprint u správce hostitele důvěryhodným kanálem a konfiguraci OpenSSH změňte až po ověření. MutaUI nepřepisuje konfiguraci SSH ani nezobrazuje obsah soukromých klíčů. Při testu spojení zachovává přísné ověřování klíče cílového hostitele a zakazuje automatické doplňování jeho databáze klíčů. Nastavené pomocné příkazy včetně spojení přes přeskokové hostitele se řídí vlastními pravidly a mohou provádět vlastní změny. Neshodu neobcházejte jen kvůli úspěchu testu.

### Před vytvořením relace Mutagenu

1. Ověřte, že místní klient OpenSSH funguje se zamýšleným aliasem a identitou.
2. Nezávisle ověřte identitu hostitele a síťové spojení.
3. V MutaUI zkontrolujte vybraný alias a spusťte výslovný test spojení jen tehdy, když se chcete připojit.
4. V průvodci synchronizací nebo přeposíláním zkontrolujte vzdálený endpoint a celý náhled operace před vytvořením relace.

Další informace o SSH ověřování a host klíčích jsou v [uživatelském návodu SSH](user/ssh.md). Při chybě spojení použijte [řešení potíží](troubleshooting.md#ssh-connection-fails).
