# Overview / Přehled

## English

The **Overview** page reads the local Mutagen session inventory. Switch between **Sync** and **Forwarding** in the **Sessions** card. Double-click a row or select it and press Enter to open the corresponding session and clear filters that might hide it. Server groups use endpoint strings and opening the page performs no DNS lookups or SSH connections.

Activate a session count to choose Sync or Forwarding and open the matching list. Screen readers announce the count button’s category and purpose in the selected language.

Unknown telemetry stays unknown rather than being shown as zero. Monitoring counts are unavailable while either session list is stale or incomplete. Forwarding rates are unavailable until fresh counters can be compared; after startup or a stale or incomplete period, the first fresh counter reading establishes a baseline. CSV blanks preserve unknown values, while a fresh empty session list reports zero. The application can follow an existing local Mutagen log file, but does not stream the remote agent's complete internal debug log.

The refresh status stays on one line below the workspace. Hover over it for the full text or open **Diagnostics** for more details.

An unavailable daemon observation is not a confirmed stop or recovery. Changing the selected Mutagen executable starts a new alert baseline, so a previous client's incidents cannot be attributed to the newly selected one.

The history status reports rejected records and the cumulative number of records lost to failed writes or queue pressure.

In **Action History**, **Clear View** clears the current view. **Delete saved history** immediately removes stored events from the local database. In demo mode, the session lists show sample data, events stay in the demo window, and deleting saved history is unavailable.

On the Monitoring page, a missing reading leaves a gap for that metric across its chart interval. If graph history cannot be refreshed, a warning identifies the displayed data as previous data.

If local history cannot be read, the Overview page shows a keyboard-accessible warning above its resource graphs and clears it after a successful refresh.

On the Sync and Forwarding pages, select a session to see its status, endpoints and controls. Pause, Resume and Sync now are at the top of the detail. Settings, export and termination are below the session information. **Show details** or `Alt+D` brings the information into view. With focus in the session table, `Shift+F10` opens the menu for the selected session.

While a session or daemon command is being prepared or running, its progress stays visible below the page header. Other session and daemon command controls wait until it finishes; reading session details, copying IDs, and navigating remain available. On completion, the status bar reports success or failure.

See [screenshots](../screenshots.md), [session health](../session-health.md), and [settings reference](../settings-reference.md).

## Česky

Přehled čte seznam relací z místního Mutagenu. Na kartě **Relace** přepínejte mezi záložkami **Synchronizace** a **Přesměrování**. Dvojklik nebo Enter otevře vybranou relaci a zruší filtry, které by ji mohly skrývat. Skupiny serverů vycházejí z adres koncových bodů. Otevření stránky neprovádí DNS dotazy ani SSH spojení.

Aktivujte některý z počtů relací a vyberte Synchronizaci nebo Přesměrování. Otevře se odpovídající seznam. Čtečka obrazovky oznámí kategorii a účel tlačítka ve zvoleném jazyce.

Neznámé metriky zůstávají neznámé, nezobrazují se jako nula. Počty v monitoringu nejsou dostupné, pokud je některý seznam relací zastaralý nebo neúplný. Rychlost přesměrování je dostupná až po porovnání čerstvých čítačů; po spuštění nebo zastaralém či neúplném období první čerstvý vzorek pouze nastaví výchozí hodnotu. Prázdná pole CSV zachovávají neznámé hodnoty, zatímco čerstvý prázdný seznam relací znamená nulu. Aplikace může sledovat existující místní log Mutagenu, ale nezobrazuje úplný interní ladicí log vzdáleného agenta.

Stav obnovování je na jednom řádku pod pracovním prostorem. Když nad ním podržíte ukazatel, zobrazí se celý text. Další podrobnosti najdete v **Diagnostice**.

Stav historie upozorňuje na nepřijatý záznam a uvádí součet záznamů ztracených chybou zápisu nebo kvůli zatížení fronty.

V **Historii akcí** volba **Vymazat zobrazení** vyčistí aktuální pohled. Volba **Smazat uloženou historii** ihned odstraní uložené události z místní databáze. V demo režimu seznamy obsahují ukázkové relace, události zůstávají v okně a smazání uložené historie je vypnuté.

Na stránce Monitoring chybějící měření ponechá pro danou metriku mezeru v příslušném intervalu grafu. Pokud se historii grafu nepodaří obnovit, upozornění označí zobrazená data jako předchozí.

Pokud se místní historii nepodaří načíst, stránka Přehled zobrazí nad grafy prostředků upozornění dostupné klávesnicí a po úspěšné obnově je skryje.

Na stránkách Synchronizace a Přesměrování vyberte relaci. Nahoře v detailu jsou tlačítka pro pozastavení, obnovení a u synchronizace okamžité spuštění. Nastavení, export a ukončení najdete pod informacemi o relaci. **Zobrazit detail** nebo `Alt+D` posune informace do zobrazení. Když je fokus v tabulce relací, `Shift+F10` otevře nabídku vybrané relace.

Při přípravě a provádění příkazu relace nebo služby zůstává pod záhlavím stránky viditelný jeho průběh. Ostatní ovládací prvky těchto příkazů počkají na dokončení. Podrobnosti relace, kopírování ID a navigace zůstávají dostupné. Stavový řádek po dokončení oznámí úspěch nebo chybu.

Viz [snímky obrazovky](../screenshots.md), [zdraví relace](../session-health.md) a [přehled nastavení](../settings-reference.md).
