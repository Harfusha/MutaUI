# Optional diagnostics / Volitelná diagnostika

## English

Tests and static checks are optional developer tools. There is no required
suite, coverage target, hash receipt or quality gate for a local change. Use
the smallest command that helps answer a specific question. Examples:

```sh
uv run python -m pytest -q tests/
uv run python scripts/ci/run_static_checks.py
uv run python scripts/ci/run_tests.py
```

The full runner needs the Mutagen CLI and creates disposable data. Skip it
unless the issue you are investigating needs real Mutagen behavior. Demo mode
uses synthetic sessions and a temporary profile.

## Česky

Testy a statické kontroly jsou dobrovolné nástroje vývojáře. Pro místní změnu
není povinná sada, hranice pokrytí, hash report ani kvalitativní brána. Spusťte
jen nejmenší příkaz, který pomůže vyřešit konkrétní otázku:

```sh
uv run python -m pytest -q tests/
uv run python scripts/ci/run_static_checks.py
uv run python scripts/ci/run_tests.py
```

Úplná sada potřebuje Mutagen CLI a vytváří dočasná data. Spouštějte ji jen při
řešení problému, který vyžaduje skutečné chování Mutagenu. Demo používá
syntetické relace a dočasný profil.
