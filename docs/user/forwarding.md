# Forwarding / Přeposílání

## English

Use **Forwarding → New Forward** to review source and destination endpoints and
the exact native CLI arguments before creating a forwarding session. Choose
**Review session…** to open the final confirmation. TCP ports
are range-checked; public bind addresses require explicit confirmation. In
Advanced mode, the wizard also exposes source/destination Unix socket overwrite,
owner, group, and permission options. Requested flags must appear in the installed
CLI help; socket overwrite uses typed high-risk confirmation.

**Session Settings** shows current native values read-only and saves proposed
socket values locally. To apply a saved draft to an eligible existing session,
choose **Review saved forwarding replacement…**. This recreates the session,
briefly interrupts the listener, and verifies a paused replacement before
resuming it. Verified creation provenance and a complete current snapshot are
required; project-owned sessions use their native project workflow.

See [controlled replacement](../controlled-replacement.md),
[forward configuration](../advanced/forward-configuration.md), and the
[settings reference](../settings-reference.md).

## Česky

V **Přesměrování → Nové přesměrování** zkontrolujte zdrojový a cílový endpoint i
přesné argumenty CLI před vytvořením relace. **Zkontrolovat relaci…** otevře
závěrečné potvrzení. TCP porty se validují; veřejná adresa
bind vyžaduje výslovné potvrzení. Pokročilý režim zpřístupňuje přepisování Unix
socketu, vlastníka, skupinu a oprávnění pro oba endpointy. Požadované volby musí
uvádět nápověda nainstalovaného CLI; přepsání socketu vyžaduje textové potvrzení
rizikové operace.

**Nastavení relace** ukazuje aktuální nativní hodnoty pouze pro čtení a návrhy
hodnot socketu ukládá místně. U způsobilé existující relace lze uložený návrh
použít samostatným tlačítkem pro kontrolu nahrazení přesměrování
(**Review saved forwarding replacement…** v anglickém rozhraní). Operace relaci
znovu vytvoří, krátce přeruší listener a před obnovením ověří pozastavenou
náhradu. Vyžaduje ověřený záznam vytvoření a úplný aktuální snímek. Relace
spravované projektem se mění přes nativní projekt.

Viz [řízené nahrazení](../controlled-replacement.md),
[konfiguraci přeposílání](../advanced/forward-configuration.md) a
[přehled nastavení](../settings-reference.md).
