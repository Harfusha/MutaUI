# Basic and Advanced / Základní a pokročilý režim

## English

The selector at the top of the window changes navigation and the options shown
in new-session dialogs. Both modes use the same Mutagen backend, session state,
and action checks. Changing the mode does not save settings or modify sessions;
the application starts in Basic on its next run.

| Area | Basic | Advanced |
| --- | --- | --- |
| Sidebar | Overview, Sync, Forwarding, Settings, Diagnostics | Also Action History, Daemon, Monitoring, Alerts, Endpoints, Servers |
| New Sync | `two-way-safe`, `one-way-safe` | Also `two-way-resolved`, `one-way-replica` |
| New Forward | Endpoint and basic creation options | Also source/destination socket options |
| Sync Session Settings | Native values and proposal editing | Also Performance Tuning Assistant |

The selector is not an access-control boundary. Quick navigation (**Ctrl+K**),
shortcuts, and related-tool buttons can open pages omitted from the Basic
sidebar. If you switch back to Basic while an Advanced-only page is open, the
view returns to Overview.

Review endpoint direction and the exact command before creating a session.
Resolved mode prefers ALPHA during conflicts. Replica mode can delete BETA-only
content. Both modes show a warning with **No** selected. Replica also requires
the exact confirmation phrase. Check that you can restore BETA before proceeding.
MutaUI does not back up the destination. Profiles apply to new sessions. Existing sessions need the
separate [replacement workflow](../controlled-replacement.md).

## Česky

Přepínač v horní části okna mění navigaci a volby v průvodcích novou relací. Oba
režimy používají stejný backend Mutagenu, stav relací a kontroly akcí. Přepnutí
neukládá nastavení ani nemění relace; při příštím spuštění aplikace začíná v
základním režimu.

| Oblast | Základní | Pokročilý |
| --- | --- | --- |
| Postranní nabídka | Přehled, Synchronizace, Přesměrování, Nastavení, Diagnostika | Navíc Historie akcí, Služba Mutagen, Monitorování, Upozornění, Koncové body, Servery |
| Nová synchronizace | `two-way-safe`, `one-way-safe` | Navíc `two-way-resolved`, `one-way-replica` |
| Nové přesměrování | Endpointy a základní volby vytvoření | Navíc volby socketů zdroje a cíle |
| Nastavení synchronizační relace | Nativní hodnoty a úpravy návrhu | Navíc asistent ladění výkonu |

Přepínač neomezuje oprávnění. Rychlá navigace (**Ctrl+K**), zkratky a odkazy na
související nástroje otevřou i stránky skryté v základní nabídce. Přepnutí na
základní režim při otevřené stránce pouze pro pokročilé vrátí zobrazení na Přehled.

Před vytvořením zkontrolujte směr endpointů a přesný příkaz. Režim resolved při
konfliktu upřednostňuje ALPHA. Replica může smazat soubory, které jsou jen na BETA.
Oba režimy zobrazí varování s předvolenou odpovědí **Ne**. Replica navíc vyžaduje
přesnou potvrzovací frázi. Nejdřív ověřte, že dokážete obsah BETA obnovit.
MutaUI zálohu cíle nevytváří. Profily
platí pro nové relace; existující relace vyžaduje samostatné
[řízené nahrazení](../controlled-replacement.md).
