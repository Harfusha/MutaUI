# Contributing

MutaUI (Mutagen Control) is a desktop client for Mutagen. Work directly on
`master`; keep edits local and focused. [AGENTS.md](AGENTS.md) lists the product
boundaries.

## Run the app

Use Python 3.12 and install the app dependencies with `uv sync`:

```sh
uv run python app.py --demo
```

Demo mode uses synthetic sessions and a temporary profile. It does not modify
the normal profile or call Mutagen. For real sessions, install Mutagen CLI
separately and run `uv run python app.py`. Linux may need the Qt system
libraries listed in [build commands](docs/developer/build-and-release.md).

Keep English and Czech UI copy aligned. Settings help is generated from its
registry. See [architecture](ARCHITECTURE.md) for the module map.

## Keep local work lightweight

Routine changes need no test run, lint, coverage target, audit, checklist,
approval, backup, hash pin, report, or CI run. Run a check only when it answers
a concrete question. Optional package and release workflows stay separate from
everyday local development.
