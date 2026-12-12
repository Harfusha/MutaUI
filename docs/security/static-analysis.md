# Optional diagnostics / Volitelné kontroly

No test, lint, coverage, security scan, report, or CI result is required to edit,
save, commit, or run this private local app. Use a check only when it helps answer
a specific question.

```sh
uv run python scripts/ci/run_static_checks.py
uv run python -m pytest -q tests/
```

The first command groups lint, type, documentation, and source checks. The
second runs the tests. Both are optional. GitHub CI, Windows builds, and release
workflows start only through manual dispatch; none gates local work on `master`.
Release checks matter only when deliberately preparing a distribution.

---

K úpravám, uložení, commitu ani spuštění této soukromé místní aplikace není
potřeba test, lint, pokrytí, bezpečnostní sken, report ani výsledek CI. Kontrolu
spusťte jen tehdy, když pomůže vyřešit konkrétní otázku.

První příkaz sdružuje lint, kontrolu typů, dokumentace a zdrojového kódu. Druhý
spustí testy. Oba jsou volitelné. GitHub CI, sestavení Windows a release
workflow se spouštějí pouze ručně; žádný neblokuje místní práci na `master`.
Kontroly distribuce jsou potřeba jen při vědomé přípravě balíčku pro ostatní.
