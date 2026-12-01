# SSH

## English

Mutagen manages SSH transport for sync and forwarding sessions. MutaUI's
**Settings → Connection Profiles → Inspect SSH Profiles…** reads OpenSSH aliases
and can inspect effective local options with `ssh -G`. Its separately requested
connection test uses the local OpenSSH client with batch authentication and
strict host-key checking; it does not change SSH config or host-key files.

Conflict inspection is a different connection path: an explicit action opens a
read-only Paramiko/SFTP connection to fetch one file using a selected private
key and the existing `known_hosts` file. It does not inherit arbitrary OpenSSH
alias, proxy, or agent configuration. See the
[remote inspection limits](../remote-inspection.md) before using it.

See [SSH profiles](../ssh-profiles.md) and the official
[Mutagen SSH transport guide](https://mutagen.io/documentation/transports/ssh).

## Česky

SSH transport synchronizačních a přesměrovacích relací spravuje Mutagen. V
**Nastavení → Profily připojení** otevřete kontrolu SSH profilů
(**Inspect SSH Profiles…** v anglickém rozhraní). Ta čte aliasy OpenSSH a může
pomocí `ssh -G` zobrazit výsledné místní volby. Samostatně vyžádaný test spojení
používá místního klienta OpenSSH s batch ověřováním a striktní kontrolou host
klíče; nemění SSH konfiguraci ani soubory host klíčů.

Inspekce konfliktu má jinou cestu připojení: výslovná akce otevře spojení
Paramiko/SFTP pouze pro čtení jednoho souboru pomocí vybraného soukromého klíče a
existujícího `known_hosts`. Nepřebírá libovolné nastavení aliasů, proxy ani agenta
OpenSSH. Před použitím si přečtěte
[omezení vzdálené inspekce](../remote-inspection.md).

Viz [SSH profily](../ssh-profiles.md) a oficiální
[dokumentaci SSH transportu Mutagenu](https://mutagen.io/documentation/transports/ssh).
