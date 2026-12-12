# Optional checks / Volitelné kontroly

## English

Checks are optional. For a quick local check, run only the command that helps
answer your current question:

```sh
uv run python -m pytest -q tests/
uv run python scripts/ci/run_static_checks.py
```

CI is manual and does not gate local work. No coverage target, report, pinned
test binary or approval is required to save or use a local change.

## Česky

Kontroly jsou dobrovolné. Spusťte jen příkaz, který pomůže vyřešit konkrétní
otázku:

```sh
uv run python -m pytest -q tests/
uv run python scripts/ci/run_static_checks.py
```

CI se spouští ručně a neblokuje lokální práci. K uložení nebo použití místní
změny není potřeba pokrytí, report, připnutý testovací program ani schválení.
