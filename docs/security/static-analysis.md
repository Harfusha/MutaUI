# Static and security checks

The current static entry point is `scripts/ci/run_static_checks.py`. The regular Checks workflow and tagged-release builds invoke this runner. From the repository root, after the locked development setup in `CONTRIBUTING.md`, run:

```sh
uv run --locked python scripts/ci/run_static_checks.py
```

## Shared static gate

The runner stops on the first failure and executes:

1. Ruff lint over the repository: `python -m ruff check .`.
2. Ruff formatting over the repository: `python -m ruff format --check .`.
3. Mypy with the strict configuration and file scope in `pyproject.toml`: `python -m mypy`.
4. Generated settings-reference freshness: `python scripts/generate_settings_reference.py --check`.
5. Recursive PyMarkdown over `docs/` plus README, agent/contributor instructions, architecture, support/security policies, and the Hub workspace README. YAML front matter is supported; MD013 and MD029 remain disabled for long tables/prose and the repository's list style.
6. The strict MkDocs build, including broken link-anchor warnings.
7. Repository source checks in `scripts/ci/verify_source.py`.

Formatting is no longer limited to an extracted package or a subset of tests. Mypy covers `app.py`, `src/mutaui`, and the configured benchmark/capture/source-check scripts. Its `follow_imports = "skip"` setting and the explicit AppKit/Foundation/psutil typing overrides remain in `pyproject.toml`; strict mode does not mean every third-party implementation is analyzed.

## Dependency, workflow, and secret gates

The regular CI and tagged-release security jobs verify the committed pip exports, audit `requirements.txt`, `requirements-build.txt`, and `requirements-quality.txt` with `pip-audit`, lint workflow YAML, and run the pinned/checksummed actionlint installer. They also verify that the synthetic-token fixture is detected, then scan tracked files against `.secrets.baseline`.

Local equivalents for the Python tools are:

```sh
uv run --locked python scripts/check_dependency_exports.py
uv run --locked python -m pip_audit -r requirements.txt -r requirements-build.txt -r requirements-quality.txt
uv run --locked python -m yamllint -s .github/workflows .yamllint
uv run --locked python scripts/ci/verify_secret_detection.py
```

On a POSIX shell, with the synchronized environment available:

```sh
git ls-files -z -- ':!.secrets.baseline' | xargs -0 uv run --locked detect-secrets-hook --baseline .secrets.baseline
```

Dependency auditing needs network access to its advisory source. Use `scripts/ci/install_actionlint.sh` and the invocation in `.github/workflows/ci.yml` for the pinned actionlint setup. Do not replace a failed tool run with a claim that no vulnerabilities or secrets exist.

The baseline records reviewed synthetic values and non-secret checksums in tests, plans, benchmark receipts, and tooling. Inspect the actual entries instead of relying on an old documented count. New scanner findings require review; do not silently regenerate the baseline to make CI pass.

The separately dispatched `.github/workflows/windows-build.yml` has its own lint/source checks and test/package steps; it does not invoke the entire shared static/security gate. A pass there is not evidence that the regular Checks workflow ran.

## Reviewed exceptions

`pyproject.toml` is the authoritative list of per-file Ruff exceptions:

- `adapters/mutagen_client.py` suppresses S603 for reviewed subprocess argument lists, `shell=False`, allowlisted verbs, bounded execution, and explicit target IDs.
- `scripts/run_self_test.py` suppresses S603 for launching the selected packaged executable with the fixed `--self-test` argument.
- `scripts/check_dependency_exports.py` suppresses S603 for fixed `uv export` commands and repository-owned groups/filenames.
- `scripts/ci/*` and `tests/*` suppress S603 for their test/tool subprocesses; this is not a production-wide exemption.
- `services/monitoring.py` and `services/async_recorder.py` suppress S608 where SQL identifiers come from fixed column tuples and values remain bound parameters.
- `app.py` permits F401 because it imports symbols consumed by the GUI test suite.

`services/ssh_profiles.py` has a local S603 annotation on its bounded OpenSSH invocation, rather than a per-file exception. It validates the executable and alias, uses argument lists with `shell=False`, and forces batch mode and strict host-key checking for connection tests. Re-review any exception when its command/data source changes.

These checks supplement functional tests and review. They do not establish platform acceptance, authorize project hooks, prove the absence of secrets, or resolve third-party redistribution obligations. See [testing](../developer/testing.md), [acceptance evidence](../acceptance-traceability.md), and the repository's `NOTICE.md`.
