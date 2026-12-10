# Performance / Výkon

## English

Run the synthetic performance canary from the locked environment:

```sh
uv run --locked python benchmarks/session_table_benchmark.py --output benchmark-results/session-table.json
```

`benchmarks/session_table_benchmark.py` measures the production session-table model and an offscreen Qt view at 0, 1, 10, 100, 500, 1,000, 5,000 and 10,000 synthetic sessions. It also opens the real demo MainWindow with 1,000 and 10,000 sessions and measures startup plus filtering/rendering through the production controller. The JSON includes p50/p95/max timings, process memory and machine/runtime details. CI uploads that run's result.

The `refresh_cases` section measures unchanged snapshots, a single-row change and small insert/remove changes at 1,000 and 5,000 sessions. It checks that these cases preserve the view without `modelReset`, with the expected `dataChanged`, `rowsInserted` and `rowsRemoved` signals. A signal-contract regression fails the benchmark.

When the user quits MutaUI, the session refresh cancels its pending Mutagen list and version reads. Session changes finish through the existing command flow. Hiding the window to the tray keeps refreshing sessions.

These are synthetic, offscreen measurements. They exclude the native compositor, live Mutagen, network I/O and remote endpoint performance. Compare equivalent workloads on the same OS/hardware; older files under `benchmarks/results/` are dated measurements, not current release guarantees. Reference-hardware acceptance requires a fresh run on that hardware.

### Historical local observation (not acceptance)

On exact source `959b9a553cd47d531b6c0465cf523c8619d8a3e5`, a 30-repetition full benchmark on this Windows 11 host measured MainWindow startup p95 at 995.176 ms for 1,000 sessions and 2,469.529 ms for 10,000; filter/render p95 was 6.797 ms and 32.432 ms, respectively. Process RSS was 58,740,736 bytes before and 121,700,352 bytes after the run; USS was 87,171,072 bytes. A separate 30-repetition 10,000-session run measured startup p95 at 1,922.674 ms and filter/render p95 at 36.431 ms, showing material run-to-run variance. Both measurements used Windows 11, the same AMD64 CPU family, Python 3.12.10 and PySide6 6.8.3.

The 2026-12-04 result on `ab37e9cdd0e8398b2b2f439f8e98fc37cf910c5a` remains a historical observation: startup p95 was 572.536 ms at 1,000 sessions and 1,416.870 ms at 10,000; filter/render p95 was 4.648 ms and 22.063 ms. Its full machine/runtime details are in `benchmarks/results/windows-local-2026-12-04-ab37e9c.json`. The current measurements are not controlled enough to establish a performance regression or acceptance. This host is not designated reference hardware, and no threshold is defined for this synthetic benchmark. The separate packaged-startup budget in `benchmarks/results/windows-packaged-startup-2026-11-14.json` does not apply to this synthetic session-table measurement. Reference-hardware acceptance and extended soak require separate runs.

### Native Windows runtime observation

On `9e76ad3e5012d20ef3d14e6ee24685e423464e25`, a Windows 11 Pro build 26300 host with a Ryzen 7 7800X3D and 32 GiB ran native Qt 6.8.3 with a real, isolated Mutagen 0.18.1 sync session. Each run measured 25 seconds of visible idle, 45 seconds in the Windows tray, and 32 programmatic page switches from the request to the first Qt paint. The standard view measured p95 11.38 ms and used 1.38% of one CPU core while visible and 0.24% in the tray. The Czech compact view ran at 720×627 logical pixels and 187.5% Qt scale. It measured p95 10.32 ms and used 1.31% of one core while visible and 0.14% in the tray. The poll and metric intervals changed from 2/2 seconds to 15/6 seconds in the tray and returned to 2/2 seconds when reopened. SQLite passed `quick_check` in both runs. These short source runs used programmatic navigation on one host. Reference-hardware, physical input-to-display latency, and long-run acceptance remain open.

See [performance tuning](../advanced/performance-tuning.md) and [session health](../session-health.md).

## Česky

Příkaz výše spustí syntetický benchmark `benchmarks/session_table_benchmark.py`. Měří produkční model tabulky a Qt pohled bez obrazovky pro 0 až 10 000 relací. Navíc otevírá skutečné demo MainWindow s 1 000 a 10 000 relacemi a měří start, filtrování a vykreslení přes produkční controller. JSON obsahuje p50/p95/max, paměť procesu a údaje o prostředí; CI ukládá výsledek konkrétního běhu.

Část `refresh_cases` měří nezměněný snapshot, změnu jednoho řádku a malé vložení/odebrání řádků pro 1 000 a 5 000 relací. Ověřuje zachování pohledu bez `modelReset` a správné signály `dataChanged`, `rowsInserted` a `rowsRemoved`; porušení tohoto kontraktu benchmark ukončí chybou.

Při ukončení MutaUI se zruší probíhající načítání seznamu relací a verze Mutagenu. Rozpracované změny relací se dokončí běžným způsobem. Po skrytí okna do oznamovací oblasti se přehled dál obnovuje.

Měření nepokrývá nativní compositor, živý Mutagen, síť ani vzdálené endpointy. Porovnávejte stejné zátěže na stejném OS/hardwaru. Starší soubory v `benchmarks/results/` jsou datované výsledky; akceptace referenčního hardwaru vyžaduje nové měření na daném zařízení.

### Aktuální lokální pozorování (nejde o akceptaci)

Na přesném zdroji `959b9a553cd47d531b6c0465cf523c8619d8a3e5` měření celého benchmarku s 30 opakováními na tomto hostu Windows 11 naměřilo p95 startu MainWindow 995,176 ms pro 1 000 relací a 2 469,529 ms pro 10 000; p95 filtrování/vykreslení bylo 6,797 ms a 32,432 ms. RSS procesu před během bylo 58 740 736 bajtů a po něm 121 700 352 bajtů; USS bylo 87 171 072 bajtů. Samostatné měření pouze pro 10 000 relací s 30 opakováními naměřilo p95 startu 1 922,674 ms a p95 filtrování/vykreslení 36,431 ms, tedy významný rozptyl mezi běhy. Obě měření proběhla na Windows 11 se stejnou rodinou AMD64 CPU, Pythonem 3.12.10 a PySide6 6.8.3.

Výsledek z 4. 12. 2026 pro `ab37e9cdd0e8398b2b2f439f8e98fc37cf910c5a` zůstává historickým pozorováním: p95 startu bylo 572,536 ms pro 1 000 relací a 1 416,870 ms pro 10 000; p95 filtrování/vykreslení bylo 4,648 ms a 22,063 ms. Úplné údaje jsou v `benchmarks/results/windows-local-2026-12-04-ab37e9c.json`. Současná měření nejsou dostatečně kontrolovaná pro závěr o regresi ani pro přijetí. Tento host není potvrzený referenční hardware a pro tento syntetický benchmark není určen limit. Samostatný limit zabaleného startu v `benchmarks/results/windows-packaged-startup-2026-11-14.json` se na toto syntetické měření tabulky relací nevztahuje. Akceptace na referenčním hardwaru a dlouhodobá zátěž vyžadují samostatná měření.

### Nativní měření ve Windows

Na `9e76ad3e5012d20ef3d14e6ee24685e423464e25` běželo nativní Qt 6.8.3 na Windows 11 Pro build 26300 s procesorem Ryzen 7 7800X3D, 32 GiB RAM a jednou skutečnou izolovanou synchronizací Mutagen 0.18.1. Každý běh měřil 25 sekund klidu v okně, 45 sekund v oznamovací oblasti a 32 programových přepnutí od požadavku do prvního vykreslení v Qt. Standardní okno dosáhlo p95 11,38 ms a v klidu využilo 1,38 % jednoho jádra v okně a 0,24 % v liště. České kompaktní okno mělo 720×627 logických pixelů při měřítku Qt 187,5 %. Dosáhlo p95 10,32 ms a 1,31 % jednoho jádra v okně a 0,14 % v liště. Intervaly načítání a sběru metrik se v liště změnily ze 2/2 na 15/6 sekund a po otevření se vrátily na 2/2 sekundy. SQLite prošla kontrolou `quick_check` v obou bězích. Jde o krátká měření na jednom hostu. Akceptace na referenčním hardwaru, měření od fyzického vstupu až po obraz a dlouhodobá zátěž zůstávají otevřené.

Viz [ladění výkonu](../advanced/performance-tuning.md) a [zdraví relace](../session-health.md).
