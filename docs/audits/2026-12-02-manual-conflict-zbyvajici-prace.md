# MutaUI — zbývající práce auditu a bezpečného řešení konfliktů

> Dated evidence only. Current outstanding work is maintained in the [live project plan](../roadmap.md).

**Stav k:** 2. 12. 2026
**Větev:** `master`
**Revize při sepsání:** `c76d440414e2ed661494100e35988fd461df4d8b`
**Rozsah:** aktuální ruční řešení konfliktů, jeho bezpečnostní brány a nedokončené přejímací důkazy. Tento dokument není potvrzením dokončení ani povolením zápisů.

## Stručný stav

Ruční zápis konfliktu je stále správně vypnutý: `src/mutaui/services/conflict_resolver.py` nastavuje `MANUAL_RESOLUTION_ENABLED = False` a obsluha v `diagnostics_controller.py` při vypnuté bráně skončí bez zápisu. Nový Windows instalační kandidát a nízkoúrovňový linuxový žurnál existují, ale kompletní bezpečný tok není připojený k uživatelskému rozhraní ani prokázaný proti souběžnému Mutagen klientovi. Obnova z žurnálu zatím nemá produkční volání z UI.

Největší nedokončené položky:

1. Prokázat a vynutit výlučnost proti všem klientům, kteří mohou během celé operace obnovit nebo změnit přesnou relaci či soubory.
2. Dokončit platformní cestu Windows a Linux od náhledu až po obnovu; rozhodnout a ověřit podporu macOS.
3. Na aktuální revizi projít úplné Windows a POSIX CI včetně coverage bran bez snižování prahů a bez vynechání společného kódu.
4. Získat nativní UI/accessibility důkazy, nezávislou kontrolu soukromí Support Bundle a srovnání Session Doctor se sanitizovaným reálným incidentem.

Dokud nejsou první tři body splněné pro konkrétní platformu, její zápis musí zůstat vypnutý.

## Revize, vlastnictví a čerstvost důkazů

- `master` i místní `origin/master` ukazovaly při kontrole `c76d440414e2ed661494100e35988fd461df4d8b`. Tento commit slučuje `45b543e` s `b8ce219`; pracovní implementace konfliktů je součástí dřívějšího commitu `45b543e`.
- Při poslední kontrole byl jedinou lokální změnou soubor `.local-ai-hub/plans/plan_3633c4195d5e.plan.json`. Není součástí tohoto auditu ani jeho commitu a musí zůstat nedotčený.
- Úplné testy Windows a Docker byly spuštěny během přechodu z dříve pozorované revize `8bb3142a639b69368b227f2b4441a674b4a6c5ba` na současnou `c76d440`. Čas přesunu nebyl svázán s JUnit a coverage artefakty. Tyto běhy proto nejsou důkazem vázaným na `c76d440`.
- Přes aktuální SHA byl následně cíleně spuštěn test checksum baseline a CI runneru: **28 passed**. To ověřuje tuto malou oblast, nikoli celý kandidát.
- Požadavek na commit se vztahuje pouze na tento dokument. Kód, Hub plán, release ani push tím nejsou schválené.

## Co je v kódu a co ještě není produkční cesta

| Oblast | Současný stav | Zbývající práce |
| --- | --- | --- |
| `conflict_resolver.py` | Obsahuje plánování, kontroly souborů a platformní nízkoúrovňové operace. Veřejný zápis odmítá, pokud je `MANUAL_RESOLUTION_ENABLED` vypnuté. | Zachovat fail-closed bránu. Nezapínat ji globálně; před povolením vyžadovat samostatný důkaz pro každou platformu. |
| `manual_resolution_windows.py` | Kandidát požaduje souhlas, přesnou frázi `APPLY <session-id>`, žurnál, zálohy, NTFS a pozastavenou přesnou relaci. Je omezen na Windows a sám kontroluje vypnutou veřejnou bránu. | Připojit jej až po dokončení bezpečnostních důkazů; doplnit uživatelskou obnovu a chyby po každém bodu zápisu. Aktuální `diagnostics_controller.resolve_manual_conflict` jej nevolá. |
| `conflict_recovery_windows.py` | Obsahuje Windows žurnál, instalaci přes držené handle a obnovu původního souboru do volného názvu. | Ověřit kompletní UI recovery workflow a scénáře přerušení procesu/OS; kandidátní unit testy nenahrazují nativní přejímku. |
| `conflict_recovery_journal.py` | Obsahuje linuxový žurnál, no-replace přesun, kontrolu identity a funkci obnovy; výpis na Windows deleguje do Windows modulu. | Vytvořit platformní orchestraci v UI pro Linux. Dnes není produkční volání `restore_journaled_original`; obnova je tedy nízkoúrovňové API, nikoli dokončená cesta pro uživatele. |
| `conflict_session_guard.py` | Ověřuje přesné ID, fingerprint, úplný seznam relací, pozastavení a stav před/po operaci. Po operaci ponechává relaci pozastavenou. | Samotné opakované čtení seznamu není atomický zámek proti jinému klientovi. Nahradit nebo doplnit jej vynutitelnou výlučností po celou kritickou sekci. |
| `conflict_inspector_dialog.py` | Při vypnuté bráně skryje/nepovolí zápis; zobrazuje nalezené recovery záznamy. | Přidat bezpečně omezené uživatelské obnovení, potvrzení cílové cesty, stav dokončení a testy anglického i českého toku. |
| `diagnostics_controller.py` | Obsahuje dialogy výběru vítěze, záložního umístění a přesného potvrzení. Při vypnuté bráně se vrací před mutací. | Nahradit generický resolver platformní orchestrací; jasně zobrazit pozastavenou relaci, cestu záloh, následnou kontrolu a obnovu. |
| macOS | Stávající návrh/implementace bezpečného žurnálovaného zápisu není doložen pro macOS. | Buď doplnit nativní bezpečnou implementaci a její testy, nebo platformu explicitně ponechat bez zápisu. Linuxový Docker běh ji nepokrývá. |

## Zbývající práce — pořadí a kritéria

### P0 — výlučnost a ochrana před souběžnými klienty

- Navrhnout mechanismus, který během **celé** operace od prvního ověření přes žurnál, zálohu, přesun, instalaci a ověření až po recovery zabrání jinému klientovi změnit nebo obnovit relaci a cílové soubory.
- Zahrnout druhý Mutagen CLI/proces, nezávislý klient stejného daemonu, novou překrývající se relaci a klienta, který se pokusí obnovit původní relaci. Posuzovat i jiného OS uživatele, pokud může zapisovat do stejných kořenů.
- Ověřit, že selhání pause/list/lock, ztráta procesu, timeout, restart daemonu a chyba po každém pohybu souboru skončí bez tichého přepsání a s obnovitelnými daty.
- Mutagen daemon je per-user, příkazy mohou daemon automaticky spustit a pause trvá do resume. Jiný klient proto může pause/resume změnit; opakovaný seznam relací tuto změnu nezamkne. Viz [daemon lifecycle](https://mutagen.io/documentation/introduction/daemon/) a [pause/resume](https://mutagen.io/documentation/introduction/getting-started/).
- Pokud nelze výlučnost technicky vynutit, ponechat ruční zápis vypnutý a uživateli vysvětlit, že musí konflikt vyřešit mimo MutaUI.

### P0 — dokončit Windows cestu od UI až po recovery

- Propojit přesný vybraný `ConflictRecord` s `install_paused_windows_plan`; nepoužívat zobrazovaný název místo ID relace.
- Před pauzou znovu načíst úplný seznam, ověřit fingerprint, stav konfliktu a obě kopie; po consentu odmítnout změněný plán.
- Zabezpečit žurnál a obě zálohy mimo sync kořeny. Před instalací potvrdit identitu adresářů a souborů, stejné NTFS volume, metadata a oprávnění.
- Připojit `list_windows_recovery_records` a `restore_windows_journaled_original` k ovladatelnému recovery dialogu. Záznam musí zůstat viditelný po restartu; obnova nesmí přepsat už existující cíl.
- Otestovat výpadek po každém trvalém kroku, konflikt původní/záložní cesty, poškozený nebo neúplný záznam, odmítnutí ACL/ADS, přemístěný adresář a souběžnou změnu přes nezávislý proces.
- Teprve poté provést kompletní nativní Windows GUI a Mutagen acceptance na přesném kandidátovi.

### P0 — dokončit Linux cestu a rozhodnout macOS

- Použít linuxový no-follow/no-replace žurnál a descriptor-bound operace přes high-level orchestraci; nyní existují nízkoúrovňové funkce, ale UI je nevolá.
- Doplnit preview, typed consent, ověření exact session, pauzu, isolation, zálohy obou kopii, fsync/žurnál, instalaci a recovery UI. Změny xattr, vlastníka, módů, hardlinků a identity adresářů musí odmítnout nebo bezpečně zachovat.
- Na Linuxu ověřit chování na podporovaných souborových systémech a skutečném izolovaném Mutagen daemonu. Docker výsledek je POSIX regresní test, ne nativní desktopová přejímka.
- Pro macOS udělat explicitní návrh přípustných operací (metadata, rename/replace, power events). Bez implementace a macOS testů se platforma nesmí zahrnout do tvrzení o podpoře ručního zápisu.

### P0 — recovery, UI a lokalizace

- Zajistit obnovu jak původního, tak navrženého souboru podle fáze transakce; neodstraňovat žurnál ani jedinou platnou kopii, dokud není obnova ověřená.
- Doplnit UI stavy: brána vypnutá, plán zastaral, relace pozastavená, operace přerušena, recovery vyžaduje zásah, obnova proběhla/selhala. Nesmí se zaměnit nativní konflikt za úspěšně vyřešený.
- Zachovat anglické a české texty a klávesnicové ovládání. Offscreen test ani generovaný screenshot sám neprokazuje přístupnost nativní aplikace.

### P1 — coverage, skip allowlist a úplné CI

- Zůstat u aktuálních prahů: kombinovaný coverage **95 %**, Windows branch **95 %**, POSIX branch **94,8 %**. Žádné snižování prahů, plošné `omit`, `no cover` nebo maskování sdíleného kódu.
- Rozlišit skutečně platformní implementace od společného plánování a validace. Preferovat oddělení platformního kódu a testování každé implementace v jejím nativním CI; případné výjimky musí být úzké, zdůvodněné a ověřené na obou platformách.
- Windows běh před změnou checkoutu: `2,206 passed`, `49 skipped`, `1 failed`; selhal `test_reviewed_hash_entries_still_point_to_hashes`, protože vložený test posunul kontrolní hash na řádku 207. Test byl přesunut na konec a sada `tests/test_secret_baseline_consistency.py tests/test_ci_runner.py` pak dala **28 passed**. Úplný Windows běh po opravě a na `c76d440` chybí.
- Ve stejném Windows reportu bylo `4,912/5,372` větví (**91,44 %**) a kombinované pokrytí **94,66 %** proti 95% bráně. Samotné řádky byly 95,62 %; to nenahrazuje branch gate.
- Docker POSIX běh: `2,182 passed`, `75 skipped`, `1 warning`; pytest skončil coverage chybou `total of 93 is less than fail-under=95`. Proto neběžel následný JUnit/branch acceptance krok runneru. Artefakt reportu z tohoto jednorázového kontejneru nebyl uchován. Dřívější report nad předchozím během uváděl `16,736/17,932` řádků (**93,33 %**) a `4,848/5,372` větví (**90,25 %**); nepřiřazovat jej současnému SHA.
- Dvě konkrétní Windows-only parametrizace race testů byly přidány do Linux/macOS skip allowlistu; samostatný test hlídá, že se na Windows nepřeskakují. Na aktuálním SHA je cílený runner test součástí sady 28 passed.
- Spustit na `c76d440` Windows `scripts/ci/run_tests.py`, POSIX Docker `scripts/ci/run_tests.py` s JUnit/coverage artefakty mimo zdrojový checkout, a ověřit každý JUnit skip proti přesné platformní allowlist. Uložit reporty a evidence manifest svázané s SHA.

### P1 — candidate-bound kontroly a nativní přejímka

- Na přesném `c76d440` a poté na každém kandidátu spustit `uv run --locked python scripts/ci/run_static_checks.py` a plné Windows/POSIX gates. Dřívější úspěšný static run patřil předchozímu pracovnímu stavu.
- Aktuální GitHub konektor pro `c76d440` vrátil prázdný seznam PR-triggered workflow runs; tento endpoint nepokrývá push/merge běhy, takže CI stav commitu zůstává **NOT VERIFIED**.
- Pro Windows spustit nativní aplikaci a zkontrolovat skutečné disabled/enabled stavy, dialogy, recovery, klávesnici, screen reader a české texty. Výsledek offscreen testu je regresní, nikoli nativní acceptance.
- Pro macOS ověřit Intel i Apple Silicon, power interruption a accessibility; hosted package test není fyzický desktop důkaz. Pro Linux pokrýt cílové distribuce a Nautilus/Dolphin/Nemo, nejen Ubuntu CI.
- Získat testy plánovaných Mutagen verzí, endpoint kombinací a reálných síťových selhání. Ověřit SSH/SFTP proti operátorské topologii, latenci a platformám.
- Provést měření na referenčním stroji: viditelné okno, refresh/responsiveness, tray idle a soak; každé číslo svázat s kandidátním SHA.

### P1 — nezávislá diagnostika a soukromí

- Nezávislý reviewer musí projít přesný Support Bundle export (allowlist, citlivá data, logy, preview/consent a limity) a zaznamenat nálezy proti aktuálnímu SHA. Implementační testy nenahrazují nezávislou kontrolu exportovaných dat.
- Pro Session Doctor porovnat nálezy se sanitizovaným skutečným incidentem. Záznam musí uvést odstraněná osobní data, co model/heuristika rozpoznala a přehlédla a zda žádné tvrzení nepřekročilo dostupný důkaz.
- Tyto kroky vyžadují nezávislého člověka a incidentní podklady; v tomto běhu nebyly poskytnuty a žádný externí reviewer nebyl kontaktován.

## Důkazy z tohoto pokračování

| Ověření | Výsledek | Omezení |
| --- | --- | --- |
| Windows kompletní runner | `2,206 passed`, `49 skipped`, `1 failed`; coverage 94,66 %, branch 91,44 %. | Běh před obnovením checkoutu; selhal checksum-line anchor. Nejde o úspěšný gate. |
| Cílené checksum/runner testy | `28 passed` na aktuálním checkoutu `c76d440`. | Nejde o kompletní suite ani platformní CI. |
| POSIX Docker kompletní runner | `2,182 passed`, `75 skipped`, `1 warning`; coverage fail-under 95. | JUnit/branch gate nedoběhl; coverage artefakt z kontejneru nebyl uložen a SHA nebylo svázáno. |
| GitHub PR workflow runs pro `c76d440` | Konektor vrátil `workflow_runs: []`. | Endpoint vrací pouze PR-triggered běhy; push/merge CI tím není zkontrolováno. |
| Recovery UI | `rg` potvrzuje výpis záznamů, ale žádné produkční volání `restore_journaled_original` v `src/mutaui`. | Recovery obnovu z UI nelze považovat za hotovou. |

## Hranice aktuálního produktu — nepovažovat automaticky za nedodělky tohoto auditu

Podle aktuálního [roadmapu](../roadmap.md) zůstává remote inspection pouze pro čtení, konfliktová doporučení jsou poradní, Linux daemon registruje správce mimo MutaUI a Finder/Services integrace není dodaná. Distribuce je záměrně unsigned; podpis a notarizace nejsou aktuální release podmínkou. Tyto hranice se nemají měnit bez samostatného zadání.

## Podmínky pro uzavření tohoto auditu

- [ ] Ruční zápis je pro každou povolenou platformu vynutitelně izolovaný proti souběžným klientům; adversariální race testy prošly na nativním OS.
- [ ] Preview, exact consent, pause, zálohy, žurnál, instalace, ověření a uživatelská obnova tvoří kompletní UI cestu; při každém selhání zůstává obnovitelná kopie.
- [ ] Neimplementované platformy zůstávají explicitně vypnuté; žádné globální zapnutí brány.
- [ ] Windows a POSIX full runners projdou na stejném SHA, všechny skipy jsou přesné a coverage překročí stávající prahy.
- [ ] Static checks, UI/accessibility a platformní přejímací testy jsou candidate-bound a mají uložené autentické reporty.
- [ ] Nezávislá privacy review Support Bundle a Session Doctor srovnání se sanitizovaným reálným incidentem mají zaznamenaný výsledek.
- [ ] Agent OS completion/plan verification proběhne až po splnění všech kritérií; tento dokument ani jeho commit není completion receipt.
