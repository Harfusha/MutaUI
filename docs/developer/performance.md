# Performance / Výkon

## English

Run the synthetic performance canary from the locked environment:

```sh
uv run --locked python benchmarks/session_table_benchmark.py --output benchmark-results/session-table.json
```

`benchmarks/session_table_benchmark.py` measures the production session-table model and an offscreen Qt view at 0, 1, 10, 100, 500, 1,000, 5,000 and 10,000 synthetic sessions. It also opens the real demo MainWindow with 1,000 and 10,000 sessions and measures startup plus filtering/rendering through the production controller. The JSON includes p50/p95/max timings, process memory and machine/runtime details. CI uploads that run's result.

The `refresh_cases` section measures unchanged snapshots, a single-row change and small insert/remove changes at 1,000 and 5,000 sessions. It checks that these cases preserve the view without `modelReset`, with the expected `dataChanged`, `rowsInserted` and `rowsRemoved` signals. A signal-contract regression fails the benchmark.

These are synthetic, offscreen measurements. They exclude the native compositor, live Mutagen, network I/O and remote endpoint performance. Compare equivalent workloads on the same OS/hardware; older files under `benchmarks/results/` are dated measurements, not current release guarantees. Reference-hardware acceptance requires a fresh run on that hardware.

See [performance tuning](../advanced/performance-tuning.md) and [session health](../session-health.md).

## Česky

Příkaz výše spustí syntetický benchmark `benchmarks/session_table_benchmark.py`. Měří produkční model tabulky a Qt pohled bez obrazovky pro 0 až 10 000 relací. Navíc otevírá skutečné demo MainWindow s 1 000 a 10 000 relacemi a měří start, filtrování a vykreslení přes produkční controller. JSON obsahuje p50/p95/max, paměť procesu a údaje o prostředí; CI ukládá výsledek konkrétního běhu.

Část `refresh_cases` měří nezměněný snapshot, změnu jednoho řádku a malé vložení/odebrání řádků pro 1 000 a 5 000 relací. Ověřuje zachování pohledu bez `modelReset` a správné signály `dataChanged`, `rowsInserted` a `rowsRemoved`; porušení tohoto kontraktu benchmark ukončí chybou.

Měření nepokrývá nativní compositor, živý Mutagen, síť ani vzdálené endpointy. Porovnávejte stejné zátěže na stejném OS/hardwaru. Starší soubory v `benchmarks/results/` jsou datované výsledky; akceptace referenčního hardwaru vyžaduje nové měření na daném zařízení.

Viz [ladění výkonu](../advanced/performance-tuning.md) a [zdraví relace](../session-health.md).
