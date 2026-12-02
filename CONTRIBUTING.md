# Contributing

MutaUI (Mutagen Control) is a desktop client for Mutagen. Keep changes focused and use the current code and workflows to verify documented behavior.

## Development setup

Use **Python 3.12**; `pyproject.toml` requires `>=3.12,<3.13`. From the repository root:

```sh
python -m pip install uv==0.13.8
uv sync --locked --group build --group test --group quality
uv run --locked python app.py --demo
```

The offline demo uses synthetic sessions with session operations disabled and a fresh temporary profile. It runs separately from a normal instance and does not migrate or overwrite the normal profile, including when `MUTAGEN_CONTROL_CONFIG_DIR` is set. For normal use, install Mutagen CLI separately and run `uv run --locked python app.py`. On Linux, install the Qt runtime libraries listed in `.github/workflows/ci.yml`; packaging and native GUI checks must run on their target OS.

`uv.lock` is the dependency source of truth. The `requirements*.txt` files are generated pip exports used by the Windows `.cmd` launch/build scripts and security checks. After changing dependencies, run `uv lock` and regenerate them:

```sh
uv export --locked --no-default-groups --no-emit-project --no-hashes --output-file requirements.txt
uv export --locked --no-default-groups --only-group build --only-group test --only-group quality --no-emit-project --no-hashes --output-file requirements-build.txt
uv export --locked --no-default-groups --only-group test --only-group quality --no-emit-project --no-hashes --output-file requirements-quality.txt
uv run --locked python scripts/check_dependency_exports.py
```

## Verification

Use the same entry points as CI:

```sh
uv run --locked python scripts/ci/run_static_checks.py
uv run --locked python scripts/ci/run_tests.py
```

The static runner includes Ruff lint and formatting, strict mypy, generated settings documentation, Markdown, strict MkDocs and source validation. Before the full test run, set `QT_QPA_PLATFORM=offscreen` and provide the Mutagen test executable as described in [runtime and integration testing](docs/TESTING.md). CI installs Mutagen 0.18.1; tests use isolated data directories and disposable endpoints. A direct focused pytest run is useful during development, but does not replace the full runner's coverage, platform skip policy and evidence validation.

For documentation changes, run the relevant checks directly:

```sh
uv run --locked python scripts/generate_settings_reference.py --check
uv run --locked python -m pymarkdown --enable-extensions front-matter -d MD013,MD029 scan --recurse README.md AGENTS.md ARCHITECTURE.md CONTRIBUTING.md SECURITY.md SUPPORT.md .local-ai-hub/README.md docs
uv run --locked python -m mkdocs build --strict
```

`docs/settings-reference.md` is generated from `ui/settings_registry.py`, `services/sync_configuration.py`, and `services/forward_configuration.py` under `src/mutaui/`. Change the relevant registry and run `uv run --locked python scripts/generate_settings_reference.py` when its content needs updating; do not hand-edit generated settings rows.

For visible UI changes, keep English and Czech copy aligned, capture the real demo with the [visual QA workflow](docs/ui-visual-qa.md), and inspect the images for clipping, focus and readability. Package checks, live Mutagen tests and manual OS checks establish different kinds of evidence; record what actually ran.

## Documentation and pull requests

Use the [pull request template](.github/pull_request_template.md). Explain the problem, resulting behavior, relevant verification and any migration impact. Link an existing issue or plan when it applies. Update the current guide that owns the behavior; historical audits and plans describe their original snapshot and are not proof of today's implementation or test results.

Preserve Mutagen as the source of truth for sessions. Schema changes belong in explicit migrations, with current runtime readers using the current format. Keep generated binaries, credentials, real user data and unrelated changes out of the PR. See [architecture](ARCHITECTURE.md) and the [developer guide](docs/developer/index.md) for the implementation map and build procedures.
