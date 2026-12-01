# Forward configuration / Konfigurace přeposílání

## English

Mutagen owns the active forwarding configuration. **New Forward** in Advanced
mode can set socket overwrite mode, owner, group, and permissions separately for
source and destination. MutaUI validates the draft, checks requested flags in
`forward create --help`, and previews exact arguments. Public TCP binds require
confirmation; socket overwrite requires typed high-risk confirmation. Remote
SSH/Docker socket paths are not inspected as local filesystem paths.

For an existing session, **Session Settings** keeps current native values
read-only and saves a local proposal. **Review saved forwarding replacement…**
can apply supported proposals by replacing an eligible non-project session with
verified local provenance. The renderer preserves observed effective socket
values, sets `--no-global-configuration` and `--paused`, and verifies native
configuration before resuming a previously running session. The listener is
interrupted during replacement. Endpoint/OS support must still hold at runtime;
CLI help alone does not verify a remote Unix socket.

See [forwarding](../user/forwarding.md),
[controlled replacement and recovery](../controlled-replacement.md), and the
[capability matrix](../capability-matrix.md).

## Česky

Aktivní konfiguraci přeposílání vlastní Mutagen. **Nové přesměrování** v pokročilém
režimu umožňuje nastavit přepisování socketu, vlastníka, skupinu a oprávnění
samostatně pro zdroj a cíl. MutaUI validuje návrh, kontroluje požadované volby v
`forward create --help` a ukazuje přesné argumenty. Veřejný TCP bind vyžaduje
potvrzení; přepsání socketu vyžaduje textové potvrzení rizikové operace. Vzdálené
SSH/Docker cesty se nezkoumají jako místní soubory.

U existující relace jsou aktuální nativní hodnoty v **Nastavení relace** pouze
pro čtení a návrh se ukládá místně. Samostatná kontrola nahrazení přesměrování
může použít podporované návrhy u relace, která nepatří projektu a má ověřený
místní záznam vytvoření. Příkaz zachová pozorované hodnoty socketu, nastaví
`--no-global-configuration` a `--paused` a před obnovením původně běžící relace
ověří nativní konfiguraci. Listener je během nahrazení přerušen. Podpora na
endpointu a OS musí platit i při spuštění; samotná nápověda CLI vzdálený Unix
socket neověří.

Viz [přeposílání](../user/forwarding.md),
[řízené nahrazení a obnovu](../controlled-replacement.md) a
[matici schopností](../capability-matrix.md).
