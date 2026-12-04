# Contributing

MutaUI (Mutagen Control) is a desktop client for Mutagen. Keep changes focused and use the current code and workflows to verify documented behavior.

## Development setup

Use Python 3.12 and the current locked environment from the [development setup](docs/developer/build-and-release.md#development-environment).

The offline demo uses synthetic sessions with session operations disabled and a fresh temporary profile. It runs separately from a normal instance and does not migrate or overwrite the normal profile, including when `MUTAGEN_CONTROL_CONFIG_DIR` is set. For normal use, install Mutagen CLI separately and run `uv run --locked python app.py`. On Linux, install the Qt runtime libraries listed in `.github/workflows/ci.yml`; packaging and native GUI checks must run on their target OS.

`uv.lock` is the dependency source of truth. The `requirements*.txt` files are generated pip exports used by the Windows `.cmd` launch/build scripts and security checks. After changing dependencies, run `uv lock` and regenerate them:

```sh
uv export --locked --no-default-groups --no-emit-project --no-hashes --output-file requirements.txt
uv export --locked --no-default-groups --only-group build --only-group test --only-group quality --no-emit-project --no-hashes --output-file requirements-build.txt
uv export --locked --no-default-groups --only-group test --only-group quality --no-emit-project --no-hashes --output-file requirements-quality.txt
uv run --locked python scripts/check_dependency_exports.py
```

## Verification

For routine changes, run the focused pytest cases and relevant static checks. Source checkpoints can preserve unfinished work when identified honestly. Use the full entry points below for cross-cutting changes, full-platform claims or release preparation:

```sh
uv run --locked python scripts/ci/run_static_checks.py
uv run --locked python scripts/ci/run_tests.py
```

The static runner includes Ruff lint and formatting, strict mypy, generated settings documentation, Markdown, strict MkDocs and source validation. Before the full test run, set `QT_QPA_PLATFORM=offscreen` and provide the Mutagen test executable as described in [runtime and integration testing](docs/TESTING.md). CI installs Mutagen 0.18.1; tests use isolated data directories and disposable endpoints. Focused pytest runs verify the stated scope only; they do not certify the full runner's coverage, approved skips or evidence. Release/package/native acceptance remains separate.

For documentation changes, run the applicable checks directly; regenerate settings reference only when the registry or generated content changed:

```sh
uv run --locked python scripts/generate_settings_reference.py --check
uv run --locked python -m pymarkdown --enable-extensions front-matter -d MD013,MD029 scan --recurse README.md AGENTS.md ARCHITECTURE.md CONTRIBUTING.md SECURITY.md SUPPORT.md .local-ai-hub/README.md docs
uv run --locked python -m mkdocs build --strict
```

`docs/settings-reference.md` is generated from `ui/settings_registry.py`, `services/sync_configuration.py`, and `services/forward_configuration.py` under `src/mutaui/`. Change the relevant registry and run `uv run --locked python scripts/generate_settings_reference.py` when its content needs updating; do not hand-edit generated settings rows.

For visible UI changes, keep English and Czech copy aligned, capture the real demo with the [visual QA workflow](docs/ui-visual-qa.md), and inspect the images for clipping, focus and readability. Package checks, live Mutagen tests and manual OS checks establish different kinds of evidence; record what actually ran.

## Documentation and pull requests

For a pull request, use the [template](.github/pull_request_template.md) and briefly explain the change, relevant checks and migration impact, if any. Link an existing issue or plan if useful; a separate plan or duplicate acceptance document is not required for a source checkpoint. Update the current guide that owns the behavior; historical audits and plans describe their original snapshot and are not proof of today's implementation or test results.

Preserve Mutagen as the source of truth for sessions. Schema changes belong in explicit migrations, with current runtime readers using the current format. Keep generated binaries, credentials, real user data and unrelated changes out of the PR. See [architecture](ARCHITECTURE.md) and the [developer guide](docs/developer/index.md) for the implementation map and build procedures.
