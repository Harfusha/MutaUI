# Agent control through MCP / Ovládání agenty přes MCP

## English

`list_connection_profiles` and `manage_connection_profile` expose validated MutaUI connection-profile inventory and create/update/duplicate/delete operations. URL passwords are redacted from inventory. `list_ignore_presets` and `manage_ignore_preset` expose validated preset inventory and create/update/delete operations. `preview_ignore_conversion` reviews the supported subset of `.gitignore` or `.dockerignore`; `save_converted_ignore_preset` stores only selected supported rows after approval. `explain_ignore_match` gives an explicitly approximate ordered explanation for a sync-root-relative path. Every write uses approval; deletes require exact-ID typing.

`export_portable_bundle` writes a new `.json` file only, validates all local stores first, redacts local paths by default, excludes credential fields, and asks for approval. Including machine paths requires an additional typed checksum phrase. Existing destinations are never overwritten.

`inspect_portable_bundle` validates an exact bundle and previews each choice. `import_portable_bundle` requires explicit choice for every imported profile, preset, and project bookmark, selected preferences, the reviewed bundle checksum, approval, and typed confirmation. Project imports add bookmarks only; they do not edit project files or run hooks. A filesystem failure can leave a partial import, which the tool reports for review.

`inspect_conflict_recovery` reads exact journal paths after approval. It does not replay or modify recovery records; manual recovery remains an operator-reviewed action.

`get_diagnostics` collects a fresh native session snapshot, offline Session Doctor findings and remedies, and local checks for application path, settings directory, event database integrity, Python, and Mutagen. `get_session_details` returns one exact fresh native record after approval and warns that it may include private endpoints, usernames, labels, and paths. `get_resource_history` reads persisted GUI CPU/RAM and Mutagen process metrics through a read-only database connection after approval; it returns at most 1,000 sampled points over 48 hours and is historical, not a live process query.

Diagnostic recommendations are guidance. MCP does not run arbitrary operating-system commands from remedy text; supported MutaUI session, daemon, project, settings, and conflict actions each use their own confirmation and exact-target checks.

MutaUI includes a local Model Context Protocol (MCP) server. It uses **stdio**: the MCP host starts a child process and exchanges protocol messages through its pipes. MutaUI opens no network listener.

### Setup from a source checkout

Use Python 3.12 and install the project environment with `uv sync --group mcp`. That enables the optional SDK without adding it to the regular GUI runtime. Add a server entry to the MCP host configuration; exact configuration file location depends on the host:

```json
{
  "mcpServers": {
    "mutaui": {
      "command": "C:\\Ostatní\\MutagenApp\\.venv\\Scripts\\python.exe",
      "args": ["C:\\Ostatní\\MutagenApp\\scripts\\mcp_server.py"]
    }
  }
}
```

The MCP process uses the same Windows account and configured Mutagen binary as MutaUI. Current tools provide paged session inventory, `list_projects`, `add_project_reference`, `remove_project_reference`, `control_project`, `list_connection_profiles`, `manage_connection_profile`, `list_ignore_presets`, `manage_ignore_preset`, `preview_ignore_conversion`, `save_converted_ignore_preset`, `explain_ignore_match`, `export_portable_bundle`, `inspect_portable_bundle`, `import_portable_bundle`, `inspect_conflict_recovery`, `list_ssh_profiles`, `resolve_ssh_profile`, `test_ssh_profile`, `get_diagnostics`, `get_session_details`, `get_resource_history`, `get_event_history`, `read_log_file`, `get_recovery_status`, `recover_interrupted_replacement`, `recover_project_action`, `get_app_settings`, `update_app_settings`, `read_mutagen_yaml`, `edit_mutagen_yaml`, `inspect_session_conflicts`, `inspect_remote_conflict`, `resolve_session_conflict`, `get_daemon_status`, `control_daemon`, `create_session`, `control_session`, and `control_sessions`. Session actions target exact IDs; bulk control requires an explicit list of at most 50 IDs. Supported actions: pause, resume, flush, reset, terminate (sync); pause, resume, terminate (forward). Daemon status reads registration and session availability without starting the daemon; start, stop, register, and unregister require confirmation. Session creation displays exact native arguments, requires consent, then verifies the new ID and endpoints. Project tools list and run one exact native project action; hooks and custom shell commands require separate approval and are written to the local project-action audit. Interrupted project action recovery reconciles only the registered project's native lock and private receipts; it never re-runs hooks and requires a typed exact project reference. YAML tools read or replace one exact global/project file; project edits get project-schema validation, all writes require elicitation, display the full bounded diff, make no backup, and verify current bytes afterward. Event history reads SQLite in read-only mode; raw message text is omitted unless explicitly requested. `read_log_file` reads one exact local `.log` or `.txt` path only after approval and returns a bounded snapshot. Recovery status reads pending replacement, project, and conflict recovery records. Interrupted session replacement recovery requires review of exact IDs and command arguments, typed confirmation, and fresh native state; ambiguous creation outcomes remain blocked. SSH config listing is read-only. Option resolution requires approval because OpenSSH may run configured `Match exec` commands. Connection tests require approval and preserve strict host-key checking. `inspect_remote_conflict` reads one exact conflict file from an SSH endpoint only after approval; it requires an explicit private key, uses `~/.ssh/known_hosts` with unknown hosts rejected, audits the remote access locally, rejects path escapes/symlinks and caps each side at 2 MiB. With one local endpoint, the same approval also reads the exact local counterpart into a temporary copy so the agent can compare both contents. Conflict metadata inspection requires one exact, freshly listed sync ID. Manual resolution is limited to supported local/local sync modes, requires the exact winner and typed session ID, backs up both files outside sync roots, pauses and checks isolation from overlapping sessions, then verifies native convergence. Recovery backups are returned for review and retained by MCP.

Every state-changing tool call asks the user for approval through MCP elicitation. Log access also asks approval because log contents may contain private data. Reset, terminate, daemon stop, elevated creation modes, destructive bulk actions, high-risk project actions, replacement recovery, project recovery, and conflict resolution also require typing an exact target phrase. Settings changes cover current-schema MutaUI preferences only, are validated and shown before approval, and are written without a recovery copy; close MutaUI first, then restart MutaUI and the MCP process to reload settings. Automatic conflict-recovery journal replay remains unavailable because recovery requires operator review of affected files. If the MCP host cannot show user approval forms, the action is refused.

MutaUI still uses the native Mutagen CLI as the source of truth. This MCP process is a separate Mutagen client; independent clients are not globally locked. Avoid simultaneous actions from another MutaUI window or Mutagen client. A changed preflight cancels the request. Pause, resume, and terminate get native post-checks; flush is only requested and reset verifies session presence, not reset history.

This source-checkout setup is for a Python 3.12 environment. To build a dedicated release transport, run `uv sync --group mcp --group build`, then `build_mcp.cmd`; configure the MCP host to launch `dist-mcp/MutaUIMCP.exe`. The windowed GUI executable does not provide stdio pipes.

## Česky

`list_connection_profiles` a `manage_connection_profile` zpřístupňují validovaný výpis a správu profilů připojení MutaUI. Hesla v URL se ve výpisu redigují. `list_ignore_presets` a `manage_ignore_preset` zpřístupňují validovaný výpis a správu presetů ignorování. `preview_ignore_conversion` ukáže podporovanou část syntaxe `.gitignore` nebo `.dockerignore`; `save_converted_ignore_preset` uloží pouze vybrané podporované řádky a vyžádá souhlas. `explain_ignore_match` nabídne výslovně přibližné vysvětlení pořadí pravidel pro relativní cestu. Každý zápis vyžaduje souhlas; mazání navíc přesné potvrzení ID.

`export_portable_bundle` uloží pouze nový soubor `.json`, předem ověří místní úložiště, standardně rediguje lokální cesty, vynechá přihlašovací údaje a vyžádá souhlas. Zahrnutí cest z počítače vyžaduje další potvrzení kontrolním kódem. Existující soubor nikdy nepřepíše.

`inspect_portable_bundle` ověří přesný balíček a ukáže možnosti importu. `import_portable_bundle` vyžaduje explicitní volbu pro každý profil, preset a projektový záznam, výběr preferencí, kontrolní součet náhledu, souhlas a přesné potvrzení. Import projektů přidává pouze záložky; nemění projektové soubory ani nespouští hooky. Selhání souborového systému může zanechat částečný import; nástroj to oznámí k ruční kontrole.

`inspect_conflict_recovery` po souhlasu přečte přesné cesty z lokálního žurnálu. Záznamy nemění ani automaticky nepřehrává; ruční obnovu musí uživatel přezkoumat.

`read_log_file` po souhlasu čte omezený snímek jednoho přesného místního souboru `.log` nebo `.txt`. `recover_project_action` obnoví přerušený projektový zámek pouze pro přesnou registrovanou cestu; hooky nespouští a vyžaduje potvrzovací frázi.

`get_diagnostics` sbírá čerstvý nativní snímek relací, offline nálezy a doporučení Session Doctoru a místní kontroly cesty aplikace, adresáře nastavení, integrity databáze událostí, Pythonu a Mutagenu. `get_session_details` po souhlasu vrátí jeden přesný čerstvý nativní záznam; může obsahovat soukromé endpointy, uživatelská jména, štítky a cesty. `get_resource_history` po souhlasu čte uložená měření CPU/RAM a procesů Mutagenu přes databázi pouze pro čtení; vrací nejvýše 1 000 vzorkovaných bodů za 48 hodin, nejde o živý dotaz na procesy.

Doporučení diagnostiky jsou návod. MCP nespouští libovolné systémové příkazy z textu doporučení; podporované akce relací, démona, projektů, nastavení a konfliktů mají vlastní potvrzení a kontrolu přesného cíle.

MutaUI obsahuje místní MCP server. Používá **stdio**: MCP hostitel spustí podřízený proces a vyměňuje si s ním zprávy přes standardní vstup a výstup. MutaUI neotevírá síťový port.

### Nastavení ze zdrojového checkoutu

Použijte Python 3.12 a připravte prostředí projektu příkazem `uv sync --group mcp`. Volitelný SDK se tak přidá pouze pro MCP server, ne do běžného GUI runtime. Do konfigurace MCP hostitele přidejte server; umístění konfiguračního souboru závisí na hostiteli:

```json
{
  "mcpServers": {
    "mutaui": {
      "command": "C:\\Ostatní\\MutagenApp\\.venv\\Scripts\\python.exe",
      "args": ["C:\\Ostatní\\MutagenApp\\scripts\\mcp_server.py"]
    }
  }
}
```

MCP proces používá stejný účet Windows a Mutagen binárku nakonfigurovanou v MutaUI. Aktuální nástroje poskytují stránkovaný výpis relací, `list_projects`, `add_project_reference`, `remove_project_reference`, `control_project`, `list_connection_profiles`, `manage_connection_profile`, `list_ignore_presets`, `manage_ignore_preset`, `preview_ignore_conversion`, `save_converted_ignore_preset`, `explain_ignore_match`, `export_portable_bundle`, `inspect_portable_bundle`, `import_portable_bundle`, `inspect_conflict_recovery`, `list_ssh_profiles`, `resolve_ssh_profile`, `test_ssh_profile`, `get_diagnostics`, `get_session_details`, `get_resource_history`, `get_event_history`, `read_log_file`, `get_recovery_status`, `recover_interrupted_replacement`, `recover_project_action`, `get_app_settings`, `update_app_settings`, `read_mutagen_yaml`, `edit_mutagen_yaml`, `inspect_session_conflicts`, `inspect_remote_conflict`, `resolve_session_conflict`, `get_daemon_status`, `control_daemon`, `create_session`, `control_session` a `control_sessions`. Akce relace cílí na přesná ID; hromadné ovládání přijímá explicitní seznam nejvýše 50 ID. Podporované akce: pozastavit, obnovit, vyžádat synchronizaci, resetovat historii, ukončit (sync); pozastavit, obnovit, ukončit (forward). Stav démona čte registraci a dostupnost relací, aniž by démona spouštěl; start, stop, registrace a její odebrání vyžadují potvrzení. Vytvoření relace zobrazí přesné nativní argumenty, vyžádá souhlas a ověří nové ID i endpointy. Projektové nástroje umožňují vypsat nebo spustit jednu přesnou nativní akci; skripty hooků a vlastní příkazy vyžadují samostatný souhlas a zapisují se do místního auditu. YAML nástroje čtou či nahrazují jeden přesný globální/projektový soubor; projekty validují nativním projektovým validátorem, každá změna vyžaduje potvrzení, ukáže celý omezený diff, nevytvoří zálohu a po zápisu ověří aktuální obsah. Historie událostí se čte pouze pro čtení; text zpráv se vrací jen na vyžádání. Stav obnovy čte přerušená nahrazení, projektové akce a konfliktní obnovy. Obnova přerušené náhrady relace ukáže přesná ID a příkazy, vyžaduje zadat potvrzovací frázi a znovu kontroluje nativní stav; nejednoznačný výsledek vytvoření zůstává zablokovaný. OpenSSH profily se vypíšou bez změn. Rozlišení efektivních možností vyžaduje souhlas, protože OpenSSH může spustit příkazy `Match exec`. Test připojení vyžaduje souhlas a zachovává přísné ověření klíče hostitele. `inspect_remote_conflict` po souhlasu přečte jeden přesný soubor z SSH strany konfliktu; vyžaduje výslovnou cestu k privátnímu klíči, ověřuje `~/.ssh/known_hosts`, odmítá neznámé hostitele, zapisuje místní audit vzdáleného čtení, odmítá únik z kořene/symbolické odkazy a omezuje každou stranu na 2 MiB. Pokud druhý endpoint leží lokálně, stejný souhlas přečte přesný protějšek do dočasné kopie, aby agent mohl porovnat oba obsahy. Metadata konfliktu se čtou pro jedno přesné, čerstvě ověřené sync ID. Ruční řešení je omezeno na podporované lokální/lokální režimy; vyžaduje výběr vítězné strany a zadání přesného ID, zálohu obou souborů mimo kořeny synchronizace, izolaci překrývajících relací a ověření konvergence. MCP vrátí cestu k zálohám a ponechá je k ruční kontrole.

Každá změna stavu vyžaduje potvrzení uživatele přes MCP elicitation. Čtení logu také vyžaduje souhlas, protože může obsahovat soukromá data. Reset, ukončení relace, zastavení démona, rizikovější režimy vytvoření, destruktivní hromadné akce, rizikové projektové akce a obnovy vyžadují navíc přesnou potvrzovací frázi cíle. Obnova přerušené projektové akce srovná pouze nativní zámek a soukromé záznamy; hooky znovu nespouští. Změny nastavení pokrývají pouze preference MutaUI aktuálního schématu; validují se, zobrazí před potvrzením a uloží bez obnovovací kopie. Před změnou zavřete MutaUI, po změně restartujte MutaUI i MCP proces. Automatické přehrání konfliktního žurnálu zůstává vypnuté; obnova vyžaduje ruční kontrolu dotčených souborů. Pokud hostitel neumí zobrazit potvrzovací formulář, změna se odmítne.

Zdroj pravdy zůstává nativní Mutagen CLI. MCP proces je samostatný klient Mutagenu; nezávislí klienti nemají globální zámek. Nespouštějte souběžné akce v jiném okně MutaUI nebo klientovi Mutagenu. Změna stavu při čekání na potvrzení požadavek zruší. Pozastavení, obnovení a ukončení ověřují nativní výsledek; synchronizace se pouze vyžádá a reset ověří přítomnost relace, nikoli reset historie.

Toto nastavení ze zdrojového checkoutu vyžaduje prostředí Pythonu 3.12. Samostatný konzolový transport sestavíte příkazy `uv sync --group mcp --group build` a `build_mcp.cmd`; MCP hostiteli nastavte `dist-mcp/MutaUIMCP.exe`. GUI aplikace stdio roury neposkytuje.
