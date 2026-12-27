# Debugging safely / Bezpečné ladění

## English

Record the application release, OS/architecture, Mutagen version, endpoint type, exact affected session ID, and a minimal reproduction. Prefer a disposable local setup. Capture the command preview and sanitized error/status text; do not collect private-key contents or full production session data. MutaUI can follow an existing local log file, but Mutagen does not expose a complete persistent stream of remote-agent debug logs through the standard CLI.

Before sharing, remove credentials, URL passwords, private paths, hostnames, account names, tokens, and personal data. The repository-root `SUPPORT.md` lists report fields; use its security policy for vulnerability reports.

Safe Diagnostics Report JSON uses schema `mutagen-control-safe-diagnostics-v2`. Read `observation.daemon_state` and the separate `observation.sync` and `observation.forward` states before interpreting the data. A null `daemon_running` or `known_count` means unverified, not stopped or zero. `partial_current` and `partial_last_known` count only known rows, not a complete list; last-known rows are historical and demo data is simulated. The v2 report omits session rows when the corresponding observation is unknown. Update consumers of v1 rather than treating an empty array as proof of no sessions.

## Česky

Zaznamenejte vydání aplikace, OS/architekturu, verzi Mutagenu, typ endpointu, přesné ID relace a nejmenší reprodukci. Upřednostněte dočasné místní prostředí. Přiložte náhled příkazu a očištěný text chyby/stavu; nesbírejte obsah soukromých klíčů ani úplná produkční data relace. MutaUI umí sledovat existující místní log, ale Mutagen přes standardní CLI neposkytuje úplný trvalý proud ladicích logů vzdáleného agenta.

Před sdílením odstraňte přihlašovací údaje, hesla URL, soukromé cesty, hostitele, účty, tokeny a osobní data. Pole hlášení popisuje kořenový soubor `SUPPORT.md`; postup pro bezpečnostní chyby uvádí jeho bezpečnostní politika.

Bezpečný diagnostický report JSON používá schéma `mutagen-control-safe-diagnostics-v2`. Před interpretací dat zkontrolujte `observation.daemon_state` a samostatné stavy `observation.sync` a `observation.forward`. Hodnota null v `daemon_running` nebo `known_count` znamená neověřený stav, nikoli zastavení nebo nulu. `partial_current` a `partial_last_known` uvádějí pouze známé položky, nikoli úplný seznam; poslední známé údaje jsou historické a data dema simulovaná. Report v2 nezahrnuje relace, jejichž příslušný stav není známý. Upravte zpracování formátu v1, aby prázdné pole nebylo považováno za důkaz, že žádné relace neexistují.
