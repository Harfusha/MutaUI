# Performance / Výkon

## English

Run the synthetic performance canary from the locked environment:

```sh
uv run --locked python benchmarks/session_table_benchmark.py --output benchmark-results/session-table.json
```

`benchmarks/session_table_benchmark.py` measures the production session-table model and an offscreen Qt view at 0, 1, 10, 100, 500, 1,000, 5,000 and 10,000 synthetic sessions. It also opens the real demo MainWindow with 1,000 and 10,000 sessions and measures startup plus filtering/rendering through the production controller. The JSON includes p50/p95/max timings, process memory and machine/runtime details. CI uploads that run's result.

The `refresh_cases` section measures unchanged snapshots, a single-row change and small insert/remove changes at 1,000 and 5,000 sessions. It checks that these cases preserve the view without `modelReset`, with the expected `dataChanged`, `rowsInserted` and `rowsRemoved` signals. A signal-contract regression fails the benchmark.

These are synthetic, offscreen measurements. They exclude the native compositor, live Mutagen, network I/O and remote endpoint performance. Compare equivalent workloads on the same OS/hardware; older files under `benchmarks/results/` are dated measurements, not current release guarantees. Reference-hardware acceptance requires a fresh run on that hardware.

### Current local observation (not acceptance)

On candidate `ab37e9cdd0e8398b2b2f439f8e98fc37cf910c5a`, a 30-repetition run on this Windows 11 host measured MainWindow startup p95 at 572.536 ms for 1,000 sessions and 1,416.870 ms for 10,000; filter/render p95 was 4.648 ms and 22.063 ms, respectively. Process RSS was 60,366,848 bytes before and 140,603,392 bytes after the run. Full machine/runtime details are in `benchmarks/results/windows-local-2026-12-04-ab37e9c.json`.

This host has not been designated reference hardware, and no acceptance thresholds are defined. The 2026-11-13 Windows result predates changes to this benchmark and is not a direct comparison baseline. Native responsiveness, tray idle usage, live Mutagen, and soak remain open.

See [performance tuning](../advanced/performance-tuning.md) and [session health](../session-health.md).

## Česky

Příkaz výše spustí syntetický benchmark `benchmarks/session_table_benchmark.py`. Měří produkční model tabulky a Qt pohled bez obrazovky pro 0 až 10 000 relací. Navíc otevírá skutečné demo MainWindow s 1 000 a 10 000 relacemi a měří start, filtrování a vykreslení přes produkční controller. JSON obsahuje p50/p95/max, paměť procesu a údaje o prostředí; CI ukládá výsledek konkrétního běhu.

Část `refresh_cases` měří nezměněný snapshot, změnu jednoho řádku a malé vložení/odebrání řádků pro 1 000 a 5 000 relací. Ověřuje zachování pohledu bez `modelReset` a správné signály `dataChanged`, `rowsInserted` a `rowsRemoved`; porušení tohoto kontraktu benchmark ukončí chybou.

Měření nepokrývá nativní compositor, živý Mutagen, síť ani vzdálené endpointy. Porovnávejte stejné zátěže na stejném OS/hardwaru. Starší soubory v `benchmarks/results/` jsou datované výsledky; akceptace referenčního hardwaru vyžaduje nové měření na daném zařízení.

### Aktuální lokální pozorování (nejde o akceptaci)

Na kandidátu `ab37e9cdd0e8398b2b2f439f8e98fc37cf910c5a` měření s 30 opakováními na tomto hostu Windows 11 naměřilo p95 startu MainWindow 572,536 ms pro 1 000 relací a 1 416,870 ms pro 10 000; p95 filtrování/vykreslení bylo 4,648 ms a 22,063 ms. RSS procesu před během bylo 60 366 848 bajtů a po něm 140 603 392 bajtů. Úplné údaje o stroji a běhu jsou v `benchmarks/results/windows-local-2026-12-04-ab37e9c.json`.

Tento host není potvrzený referenční hardware a nejsou stanoveny limity přijetí. Výsledek Windows z 13. 11. předchází změně benchmarku, proto nejde o přímou srovnávací základnu. Nativní odezva, klidová zátěž tray, živý Mutagen a soak zůstávají otevřené.

Viz [ladění výkonu](../advanced/performance-tuning.md) a [zdraví relace](../session-health.md).
