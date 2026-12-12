# Contributing

MutaUI (Mutagen Control) is a desktop client for Mutagen. Work directly on
`master`; keep edits local and focused. [AGENTS.md](AGENTS.md) has the few
project-specific boundaries.

## Run the app

Use Python 3.12 and install the app dependencies with `uv sync`:

```sh
uv run python app.py --demo
```

Demo mode uses synthetic sessions and a temporary profile. It does not modify
the normal profile or call Mutagen. For real sessions, install Mutagen CLI
separately and run `uv run python app.py`. Linux may need the Qt system
libraries listed in [build commands](docs/developer/build-and-release.md).

Windows launch and package scripts use `requirements*.txt`. When changing a
dependency, update `pyproject.toml`; refresh exports only if a Windows script
needs the changed package:

```sh
uv lock
uv export --no-default-groups --no-emit-project --no-hashes --output-file requirements.txt
uv export --no-default-groups --only-group build --only-group test --only-group quality --no-emit-project --no-hashes --output-file requirements-build.txt
uv export --no-default-groups --only-group test --only-group quality --no-emit-project --no-hashes --output-file requirements-quality.txt
```

## Optional checks

You do not need tests or quality checks to save a change. When a bug is unclear,
run only the relevant diagnostic. The commands below are optional:

```sh
uv run python scripts/ci/run_static_checks.py
uv run python scripts/ci/run_tests.py
```

The full test runner needs Mutagen CLI and creates disposable data. Skip it
unless the issue needs real Mutagen behavior. Keep English and Czech UI copy
aligned. Settings help is generated from its registry.

See [architecture](ARCHITECTURE.md) for the module map and [optional checks](docs/developer/testing.md) for more commands. No plan, report, screenshot, backup, pinned hash or approval is required for routine local work.
