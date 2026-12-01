# Testing / Testování

## English

Use `uv run --locked python scripts/ci/run_static_checks.py` for the configured static checks and `uv run --locked python scripts/ci/run_tests.py` for the full test suite. The [runtime and integration guide](../TESTING.md) covers prerequisites, headless Qt, the isolated Mutagen daemon, OpenSSH fixtures and packaged self-tests.

The test runner checks JUnit results against the exact platform skip allowlist in `scripts/ci/validate_junit.py`. It rejects unexpected skips; it does not require every platform to run Windows-only tests. `pyproject.toml` requires 95% combined coverage, while the runner separately requires branch coverage of 95% on Windows and 94.8% on POSIX. Do not lower these gates to make a run pass.

Regular PR checks target Windows and Ubuntu 24.04. Tagged release checks also include Apple Silicon and Intel macOS. Test reports belong to their commit and platform: CI generates `test-results/evidence.json` and `test-results/acceptance.md` from that run's JUnit and coverage output. Dated [coverage reports](../reports/coverage-2026-11-14.md) are historical records, not current coverage measurements.

Focused tests, packaged GUI self-tests, real local Mutagen, real SSH and manual desktop walkthroughs answer different questions. State which checks ran and any missing prerequisites in the PR.

## Česky

Nakonfigurované statické kontroly spustíte pomocí `uv run --locked python scripts/ci/run_static_checks.py`, úplnou testovací sadu pomocí `uv run --locked python scripts/ci/run_tests.py`. [Runtime a integrační návod](../TESTING.md) popisuje závislosti, Qt bez obrazovky, izolovaný daemon Mutagenu, OpenSSH fixture a self-test zabalené aplikace.

Test runner porovnává JUnit s přesným seznamem povolených přeskočení pro platformu v `scripts/ci/validate_junit.py`. Neočekávaná přeskočení odmítá; testy určené pouze pro Windows nevyžaduje na všech platformách. `pyproject.toml` vyžaduje 95% kombinované pokrytí, runner samostatně ověřuje pokrytí větví alespoň 95 % na Windows a 94,8 % na POSIX. Kvůli úspěšnému běhu tyto limity nesnižujte.

Běžné PR kontroly běží na Windows a Ubuntu 24.04. Kontroly vydání přidávají macOS pro Apple Silicon a Intel. Reporty patří konkrétnímu commitu a platformě: CI z JUnit a coverage vytváří `test-results/evidence.json` a `test-results/acceptance.md`. Datované [reporty pokrytí](../reports/coverage-2026-11-14.md) jsou historické záznamy.

Cílené testy, self-test balíčku, skutečný místní Mutagen, SSH a ruční průchod desktopem ověřují různé věci. V PR uveďte skutečně spuštěné kontroly a případné chybějící závislosti.
