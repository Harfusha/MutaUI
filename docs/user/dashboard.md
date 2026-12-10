# Overview / Přehled

## English

The **Overview** page reads the local Mutagen session inventory. Server groups are derived from endpoint strings; opening the page does not perform DNS lookups or create SSH connections. Double-click a sync session or select it and press Enter to open its details. This clears the Sync page filters so the selected session is visible. Unknown telemetry stays unknown rather than being shown as zero. Monitoring counts are unavailable while either session list is stale or incomplete. Forwarding rates are unavailable until fresh counters can be compared; after startup or a stale or incomplete period, the first fresh counter reading establishes a baseline. CSV blanks preserve unknown values, while a fresh empty session list reports zero. The application can follow an existing local Mutagen log file, but does not stream the remote agent's complete internal debug log.

The history status reports rejected records and the cumulative number of records lost to failed writes or queue pressure.

On the Monitoring page, a missing reading leaves a gap for that metric across its chart interval. If graph history cannot be refreshed, a warning identifies the displayed data as previous data.

If local history cannot be read, the Overview page shows a keyboard-accessible warning above its resource graphs and clears it after a successful refresh.

On the Sync and Forwarding pages, select a session and use **Show details** to focus its details. `Alt+D` also works from the page's search field or table. A blue outline marks the focused detail, where you can select and copy text with the keyboard.

See [screenshots](../screenshots.md), [session health](../session-health.md), and [settings reference](../settings-reference.md).

## Česky

Přehled čte seznam relací z místního Mutagenu. Skupiny serverů se odvozují z řetězců endpointů; otevření stránky neprovádí DNS dotazy ani SSH spojení. Podrobnosti synchronizační relace otevřete dvojklikem nebo klávesou Enter po jejím výběru. Aplikace přitom zruší filtry na stránce Synchronizace, aby byla vybraná relace vidět. Neznámé metriky zůstávají neznámé, nezobrazují se jako nula. Počty v monitoringu nejsou dostupné, pokud je některý seznam relací zastaralý nebo neúplný. Rychlost přesměrování je dostupná až po porovnání čerstvých čítačů; po spuštění nebo zastaralém či neúplném období první čerstvý vzorek pouze nastaví výchozí hodnotu. Prázdná pole CSV zachovávají neznámé hodnoty, zatímco čerstvý prázdný seznam relací znamená nulu. Aplikace může sledovat existující místní log Mutagenu, ale nezobrazuje úplný interní ladicí log vzdáleného agenta.

Stav historie upozorňuje na nepřijatý záznam a uvádí součet záznamů ztracených chybou zápisu nebo kvůli zatížení fronty.

Na stránce Monitoring chybějící měření ponechá pro danou metriku mezeru v příslušném intervalu grafu. Pokud se historii grafu nepodaří obnovit, upozornění označí zobrazená data jako předchozí.

Pokud se místní historii nepodaří načíst, stránka Přehled zobrazí nad grafy prostředků upozornění dostupné klávesnicí a po úspěšné obnově je skryje.

Viz [snímky obrazovky](../screenshots.md), [zdraví relace](../session-health.md) a [přehled nastavení](../settings-reference.md).
