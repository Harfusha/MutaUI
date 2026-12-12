# Mutagen Control — historický stav a tehdejší přejímací brány

> Dated evidence only. Current outstanding work is maintained in the [live project plan](../roadmap.md).

**Stav k 2026-12-02.** Tento dokument sjednocuje tehdejší plány, specifikace, audity, handoffy a release záznamy. Původní reporty zůstávají dostupné v historii Gitu; deset výslovně nahrazených souborů z `docs/reports/` bylo 2026-12-07 odstraněno z pracovní dokumentace. Jejich staré TODO ani stavové štítky samy o sobě neurčují dnešní stav.

> Tento soubor zachycuje stav před vydáním v9.8.0. Jeho testovací, CI, coverage a platformní checklisty jsou dobové mezery v důkazech, ne brány místního vývoje. Aktuální produktová práce je v [roadmapě](../roadmap.md); ruční zápis konfliktů zůstává vypnutý kvůli nechráněnému souběhu klientů. Nativní omezení níže popisují neověřená prostředí, ne úkoly pro běžné změny zdroje.

## Jak číst stav

- **HOTOVO** — požadovaná práce má v aktuálním zdroji nebo datovaném důkazu doložený výsledek.
- **ČÁSTEČNĚ HOTOVO** — implementace nebo část přejímky existuje, ale zbývá uvedená ověřovací brána.
- **NAHRAZENO / HISTORICKÉ** — starý návrh či report už není aktivním zadáním; související dnešní práci uvádí aktuální brána níže.

Stav runtime a zdrojového kódu vztahuji k `c76d440`. `e5e75f0` je navazující dokumentační commit. Aktuální záznam v [přejímací stopě](../acceptance-traceability.md) potvrzuje vydání v9.6.0 na SHA `1dd72baff4d80a7a7205d5be80b6ed96cc7bbfc8`; tento release důkaz nepřenáším na pozdější kandidát.

## HOTOVO

| Oblast | Doložený výsledek | Rozsah důkazu |
| --- | --- | --- |
| Vydání v9.6.0 | Tag, přesný kandidát, Windows/Ubuntu/macOS ARM64/macOS Intel release workflow a publikované balíčky byly ověřeny 2026-11-30. | Pouze SHA `1dd72baff4d80a7a7205d5be80b6ed96cc7bbfc8`; vydání je záměrně unsigned. [Přejímací stopa](../acceptance-traceability.md) |
| Windows instalace a rollback | CI ověřilo instalaci kandidáta, upgrade, zachování profilu, odinstalaci a návrat na předchozí verzi. | Důkaz z běhu CI #152 pro konkrétní SHA; nejde o instalaci na tomto počítači. Zdroj: `.local-ai-hub/plans/plan_3633c4195d5e.plan.json`. |
| Auditní opravy z 2026-11-29/30 | Zdokumentované lokální opravy, cílené regresní kontroly a místní quality gates jsou v odpovídajících plánech označené hotové. | Hosted CI, živé Mutagen/SSH a fyzická přejímka se tím neuzavírají. Zdroje: [historical 2026-11-29-mutagenapp-followup-audit.md](https://github.com/Harfusha/MutaUI/blob/6c9f2a0135003c6f15497b3cea03438abefb8564/docs/superpowers/plans/2026-11-29-mutagenapp-followup-audit.md), [historical 2026-11-30-mutagenapp-audit-remediation.md](https://github.com/Harfusha/MutaUI/blob/6c9f2a0135003c6f15497b3cea03438abefb8564/docs/superpowers/plans/2026-11-30-mutagenapp-audit-remediation.md). |
| UI redesign 2026-12-01 | Osm kroků plánu dokončeno; konsolidovaný ledger zachovává výsledky Qt demo captures, regresní kontroly a acceptance hranice. | Zachycení se týká demo aplikace na Windows; nenahrazuje fyzickou přístupnost na všech platformách. Zdroje: [historical 2026-12-01-mutagenapp-ui-redesign.md](https://github.com/Harfusha/MutaUI/blob/6c9f2a0135003c6f15497b3cea03438abefb8564/docs/superpowers/plans/2026-12-01-mutagenapp-ui-redesign.md), [GUI acceptance ledger](2026-12-04-gui-acceptance-ledger.md). |
| Support Bundle a Performance Tuning Assistant | Původní implementační plány jsou odškrtnuté jako dokončené. | Nezávislá kontrola skutečného exportu a provozní měření zůstávají otevřená níže. Zdroje: [historical 2026-11-14-e20-support-bundle.md](https://github.com/Harfusha/MutaUI/blob/6c9f2a0135003c6f15497b3cea03438abefb8564/docs/superpowers/plans/2026-11-14-e20-support-bundle.md), `docs/superpowers/plans/2026-11-14-e22-performance-tuning-assistant.md`. |
| Secret baseline / dřívější F3 CI | Staré handoffy dokládají úspěšné běhy a opravy na tehdejších SHA. | Historické výsledky, nikoli potvrzení dnešního kandidáta. [F3 handoff](F3_REMAINING_WORK_2026-11-17.md) |

## ČÁSTEČNĚ HOTOVO — otevřené brány

### P0 — ruční řešení konfliktů

Ruční zápis zůstává bezpečně vypnutý na všech platformách. Existují resolver, žurnálové a recovery stavební prvky a regresní testy; úplná ochrana proti souběžnému Mutagen klientovi ani uživatelská obnova od UI po soubor zatím doložené nejsou. Bránu nezapínat globálně.

| Brána | Zbývá |
| --- | --- |
| Výlučnost | Prokázat vynutitelnou ochranu celé transakce proti druhému CLI/procesu, klientovi stejného daemonu, překrývající relaci i souběžné obnově. Pokud to platforma neumí zaručit, zápis ponechat vypnutý. |
| Windows | Dokončit nativní protokol pro změny souborů a relace, přesné ID/fingerprint, bezpečný žurnál a zálohy, UI obnovu bez přepsání existujícího cíle a adversariální race/fault acceptance. |
| Linux | Napojit existující nízkoúrovňové no-follow/no-replace operace na transakční UI/recovery cestu; nativně ověřit podporované souborové systémy a Mutagen daemon. Docker test není desktopová přejímka. |
| macOS | Doložit bezpečný protokol, metadata a power-failure chování, nebo platformu explicitně ponechat bez zápisu. |
| Obnova a UI | Dokončit preview, přesný souhlas, pause, žurnál, obnovitelné kopie, pravdivé stavy a český/anglický recovery dialog. Žurnál ani jedinou platnou kopii nemaž před ověřenou obnovou. |
| Přejímka | Nativní adversariální závody, přerušení po jednotlivých krocích, změny cíle, poškozený žurnál a přístupnost UI na přesném kandidátu. |

Zdroje: [audit zbývající práce 2026-12-02](2026-12-02-manual-conflict-zbyvajici-prace.md), [historical 2026-12-01-manual-conflict-safety.md](https://github.com/Harfusha/MutaUI/blob/6c9f2a0135003c6f15497b3cea03438abefb8564/docs/superpowers/plans/2026-12-01-manual-conflict-safety.md), `docs/superpowers/specs/2026-12-01-manual-conflict-safety-design.md`.

### P1 — CI a coverage na jednom kandidátu

Stávající prahy: kombinovaný coverage 95 %, Windows branch coverage 95 %, POSIX branch coverage 94,8 %. Aktuální audit uvádí:

- Windows úplný běh před obnovením checkoutu: 2 206 passed, 49 skipped, 1 failed; branch 91,44 %, celkem 94,66 %. Neprošel.
- Opravené cílené checksum/runner testy na `c76d440`: 28 passed. Cílená sada není úplný gate.
- POSIX Docker: 2 182 passed, 75 skipped, 1 warning; běh skončil na coverage podmínce `total of 93 is less than fail-under=95`. Následný JUnit/branch krok nedoběhl a artefakt nebyl zachován.
- Úspěšný v9.6.0 CI běh se vztahuje k release SHA, nikoli automaticky k `c76d440`.

**Zbývá:** spustit Windows a POSIX `scripts/ci/run_tests.py` na stejném aktuálním kandidátu, ověřit každý skip proti úzkému platformnímu allowlistu, dosáhnout prahů a uložit SHA-bound JUnit, coverage i evidence manifest. Na stejném kandidátu spustit `uv run --locked python scripts/ci/run_static_checks.py`. Prahy nesnižovat a společný kód nevylučovat z coverage.

Zdroj: [audit zbývající práce](2026-12-02-manual-conflict-zbyvajici-prace.md), [aktuální testovací pravidla](../TESTING.md), [release evidence](../acceptance-traceability.md).

### P1 — externí runtime, UI a diagnostická přejímka

| Oblast | Zbývající důkaz |
| --- | --- |
| Linux instalace | Nativní Ubuntu/Fedora desktop: instalace uživatelem, launcher, upgrade/zachování dat, interakce a Nautilus/Dolphin/Nemo. Docker/Ubuntu CI je doplňkový důkaz. |
| macOS | Nativní Intel i Apple Silicon: UI, power/sleep-wake a přístupnost. Hosted balíček není fyzická přejímka. |
| Mutagen, SSH/SFTP | Zamýšlené Mutagen verze, endpointy, host-key rotace, reconnect, TCP/Unix forwarding, chyba sítě, symlink/path containment a operátorská topologie na příslušných OS. |
| Přístupnost a výkon | Skutečná aplikace a balíček na cílovém DPI/monitorech, klávesnice a screen reader, nezávislí uživatelé, referenční hardware, tray idle, odezva a 8/24/72hodinový soak s výsledky svázanými s SHA. Offscreen test ani WSLg toto nenahrazují. |
| Support Bundle | Nezávisle zkontrolovat přesný export: allowlist, citlivá data, logy, preview/souhlas a limity; nálezy zaznamenat proti kandidátu. |
| Session Doctor | Porovnat výstup s jedním skutečným, sanitizovaným incidentem; uvést odstraněná osobní data, správné i přehlédnuté závěry a limity důkazů. Syntetická fixture není skutečný incident. |

Tyto brány jsou z velké části závislé na nativních OS, operátorské topologii, hardwaru nebo nezávislém reviewerovi. Jejich absence neznamená automaticky chybějící produktovou implementaci.

Zdroj: [roadmap validace](../roadmap.md), [audit zbývající práce](2026-12-02-manual-conflict-zbyvajici-prace.md), [GUI acceptance ledger](2026-12-04-gui-acceptance-ledger.md).

## HOTOVO / ČÁSTEČNĚ HOTOVO podle původních plánů

| Zdroj | Sjednocený stav |
| --- | --- |
| `2026-11-12-mutaui-review-remediation.md` | **ČÁSTEČNĚ HOTOVO / NAHRAZENO.** Původní checklist má 28 nezaškrtnutých řádků, ale je starý návrh. Již dodané UI, settings, tabulky, CI a exportní chování jsou popsány v aktuální mapě implementace; chybějící systémové a acceptance brány jsou vypsány výše. Neobnovovat starý seznam jako 28 aktuálních úkolů. |
| `2026-11-14-e20-support-bundle.md` | **HOTOVO** implementační plán; privacy review exportu je **ČÁSTEČNĚ HOTOVO**. |
| `2026-11-14-e22-performance-tuning-assistant.md` | **HOTOVO** implementační plán; referenční hardware a soak jsou **ČÁSTEČNĚ HOTOVO**. |
| `2026-11-22-intuitive-ui-and-diagnostics.md` | **HOTOVO / NAHRAZENO.** Starý checklist nahradil dokončený redesign 2026-12-01 a jeho UI/UX audit. |
| `2026-11-27-nemo-file-manager-integration.md` | **HOTOVO** pro doložený implementační rozsah; nativní distro a file-manager matice zůstává **ČÁSTEČNĚ HOTOVO**. |
| `2026-11-29-mutagenapp-followup-audit.md` | **HOTOVO** pro lokální audit a zaznamenanou verifikaci. Pozdější CI, runtime a externí důkazy zůstávají oddělené. |
| `2026-11-30-mutagenapp-audit-remediation.md` | **HOTOVO** pro lokální remediation podle plánu; **ČÁSTEČNĚ HOTOVO** pro hosted CI, živý Mutagen, platformy a externí acceptance. |
| `2026-12-01-manual-conflict-safety.md` | **ČÁSTEČNĚ HOTOVO.** Pět otevřených skupin práce zůstává; ruční zápis je vypnutý. |
| `2026-12-01-mutagenapp-ui-redesign.md` | **HOTOVO** v rozsahu plánu a doložených Windows demo captures; platformní přístupnost je samostatná otevřená brána. |

Zdroje jsou pod `docs/superpowers/plans/`. Starší nezaškrtnuté položky se nepovažují za aktuální, pokud jejich současný stav neuvádí některá z otevřených bran.

## Specifikace

| Specifikace | Sjednocený stav |
| --- | --- |
| `2026-11-12-mutagenapp-quality-gates.md` | **ČÁSTEČNĚ HOTOVO.** Quality gate implementace existuje; aktuální coverage/full-suite důkaz chybí. |
| `2026-11-12-mutaui-integration-adoption.md` | **HOTOVO / NAHRAZENO** novější architekturou, zdrojovou mapou a dokončenými follow-up audity; žádný samostatný aktuální rollout nevyplývá. |
| `2026-11-12-mutaui-review-remediation.md` | **ČÁSTEČNĚ HOTOVO / NAHRAZENO**; otevřený stav je konsolidován výše, nikoli převzat ze starého checklistu. |
| `2026-11-14-e22-performance-tuning-assistant.md` | **HOTOVO** implementací; **ČÁSTEČNĚ HOTOVO** měřením na referenčním stroji a soakem. |
| `2026-11-29-mutagenapp-followup-audit.md` | **HOTOVO** pro lokální nálezy; externí acceptance zůstává výše. |
| `2026-11-30-mutagenapp-audit-remediation.md` | **HOTOVO** pro lokální remediation; ostatní acceptance **ČÁSTEČNĚ HOTOVO**. |
| `2026-12-01-manual-conflict-safety-design.md` | **ČÁSTEČNĚ HOTOVO**; P0 bezpečnostní a recovery brány otevřené. |
| `mutagenapp-ui-redesign-design.md` | **HOTOVO** pro redesign podle plánu a auditu. |

Všechny cesty jsou pod `docs/superpowers/specs/`. Specifikace starších produktových návrhů nejsou nové změnové požadavky.

## Ostatní handoffy a reporty

| Zdroj | Sjednocený stav |
| --- | --- |
| [F3 remaining-work handoff](F3_REMAINING_WORK_2026-11-17.md) a [F3 agent continuation](F3_AGENT_REMAINING.md) | **ČÁSTEČNĚ HOTOVO / HISTORICKÉ.** Jejich dílčí CI a implementační výsledky jsou historické; relevantní dlouhé soak, nativní chování, dokumentační reconcile a externí gates jsou promítnuty výše. Staré release/policy úkoly znovu neotevírat bez aktuálního důvodu. |
| [Audit fixes 2026-11-24](../MutaUI-audit-fixes-2026-11-24.md) | **HOTOVO / HISTORICKÉ** jako záznam oprav; aktuální úplné přijetí se řídí novějšími plány a branami výše. |
| [Secret triage 2026-11-15](../security/secret-triage-2026-11-15.md) | **HOTOVO / HISTORICKÉ** pro tehdejší nálezy; dnešní baseline ověřit jen v aktuálním kandidátu CI. |
| `docs/reports/phase-0.md` až `phase-4.md`, `coverage-2026-11-13.md`, `coverage-2026-11-14.md`, `release-candidate.md`, `release-candidate-2026-11-15.md` | **NAHRAZENO / HISTORICKÉ; ODSTRANĚNO Z PRACOVNÍ DOKUMENTACE 2026-12-07.** Důkazy patří starším SHA; obsah zůstává v historii Gitu a neurčuje dnešní acceptance. |
| `docs/reports/acceptance-latest.md` | **NAHRAZENO / HISTORICKÉ; ODSTRANĚNO Z PRACOVNÍ DOKUMENTACE 2026-12-07.** Šlo o dirty stav z 2026-11-15, ne aktuální kandidát; původní obsah zůstává v historii Gitu. |
| [GUI acceptance ledger](2026-12-04-gui-acceptance-ledger.md) | **HOTOVO** v rozsahu zdokumentované vizuální lokální kontroly; širší nativní přístupnost/performance **ČÁSTEČNĚ HOTOVO**. |
| [Roadmap](../roadmap.md), [matice schopností](../capability-matrix.md), [release notes](../acceptance-traceability.md) | **AKTUÁLNÍ ZDROJE.** Roadmapa uvádí produktovou hranici, matice popisuje implementované funkce a release notes nahrazují starou acceptance stopu. Tento snapshot není seznam dnešních bran. |

## Hub plány a stavové záznamy

- `.local-ai-hub/plans/plan_3633c4195d5e.plan.json`: **ČÁSTEČNĚ HOTOVO** — jediný aktivní plán. Záznam uvádí hotový release, většinu implementačních úloh, otevřený auditní crosswalk, Linux nativní acceptance, živý Mutagen/SSH a fyzickou UX/accessibility.
- `.local-ai-hub/plans/plan_af94bba41219.plan.json` a `plan_c16d3c0122a2.plan.json`: **HOTOVO** podle jejich uzavřených úkolů; historické výsledky nepřenášet na dnešní CI.
- `.local-ai-hub/plans/plan_b28f8c2ac8d5.plan.json`: **HOTOVO / HISTORICKÉ** — Hub lifecycle je `completed`; současný stav a nové brány jsou v navazujícím plánu a roadmapě.
- `.local-ai-hub/agent-os/tasks/task_mutaui_v96_audit_fix.json`: **ČÁSTEČNĚ HOTOVO** — lokální Docker/regresní fáze je zaznamenána; platformní/native blokace zůstávají.
- `.local-ai-hub/agent-os/tasks/task_release_v9_6_0.json`: **ČÁSTEČNĚ HOTOVO** — release je publikovaný a ověřený; Hub completion receipt chybí. Dokončení release v GitHubu a uzavření Agent OS úlohy jsou odlišná tvrzení.

Živá rozhraní Local AI Hub pro `plan_list`, task checkpoint a ověření completion nebyla v této relaci vystavena. Stavové JSON soubory proto nebyly měněny a tento dokument se nevydává za Hub receipt.

## Hranice produktu, nikoli nedodělky

- Ruční zápis konfliktu zůstává vypnutý, dokud není bezpečný protokol doložen.
- Remote inspection zůstává jen pro čtení; konfliktová doporučení jsou poradní.
- Linux daemon registruje správce mimo aplikaci; Finder/Services integrace není součástí aktuální podpory.
- Distribuce je unsigned; podpis a notarizace nejsou aktuální release bránou.
- Nový release/tag vyžaduje samostatné zadání a nový candidate-bound důkaz.

Tyto hranice odpovídají aktuálnímu [roadmapu](../roadmap.md) a [matici kompatibility](../reference/compatibility-matrix.md). Měnit je lze jen samostatným produktovým rozhodnutím.
