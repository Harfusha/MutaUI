# Session reconfiguration / Změna konfigurace relace

## English

**Session Settings** separates the read-only native configuration from proposed
values stored in MutaUI. Save the proposal, then use the separate review action
for sync or forwarding to apply it through controlled replacement.

Replacement requires a fresh native snapshot, verified exact-ID creation
provenance, non-project ownership, known fields, and flags supported by the
installed CLI help. Runtime endpoint support still matters; a CLI capability
check is not a remote filesystem test. Review the diff, exact session ID,
command, interruption, and recovery behavior before confirming. The R2
replacement dialog does not create a file backup: keep any data backup you need
independently.

Eligible replacements are created paused, verified, and resumed only if the old
session was running. Unknown creation or cleanup outcomes remain explicit rather
than causing a blind retry. Project-owned sessions use their native project
files and project actions.

See [reconfiguration preview](../reconfiguration-preview.md),
[controlled replacement](../controlled-replacement.md), and
[settings reference](../settings-reference.md).

## Česky

**Nastavení relace** odděluje nativní konfiguraci pouze pro čtení od navržených
hodnot uložených v MutaUI. Návrh uložte a poté jej použijte samostatnou kontrolou
nahrazení synchronizační nebo přesměrovací relace.

Nahrazení vyžaduje čerstvý nativní snímek, ověřený záznam vytvoření pro přesné ID,
relaci mimo správu projektu, známá pole a volby podporované nápovědou instalovaného
CLI. Podpora na endpointu je stále nutná; kontrola schopností CLI není testem
vzdáleného souborového systému. Před potvrzením zkontrolujte diff, přesné ID,
příkaz, přerušení a chování obnovy. Dialog nahrazení R2 nevytváří zálohu souborů;
potřebné zálohy dat si uchovejte samostatně.

Náhrada se vytvoří pozastavená, ověří se a obnoví pouze v případě, že původní
relace běžela. Neznámý výsledek vytvoření nebo úklidu se zobrazí místo slepého
opakování. Relace spravované projektem používají nativní soubory projektu a jeho
akce.

Viz [náhled změny](../reconfiguration-preview.md),
[řízené nahrazení](../controlled-replacement.md) a
[přehled nastavení](../settings-reference.md).
