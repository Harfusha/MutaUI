# Reviewing secret-scanner findings

The repository's source-security job runs `detect-secrets-hook --baseline .secrets.baseline` against tracked files. The baseline records individually reviewed findings; it must not silently approve new credentials or exclude entire documentation/source paths.

Existing reviewed findings include public Git commit IDs, archive/binary SHA-256 digests, benchmark fingerprints, and fictional test-fixture values. A baseline record is specific to its source path and hashed value. Its line number can move when documentation or code is edited. The [2026-11-15 triage](secret-triage-2026-11-15.md) is historical evidence for that scan, not an inventory of every current entry.

## Review a failure

1. Inspect the reported source location. Treat an unknown token as a potential credential until its origin is established; keep real secret values out of logs and review comments.
2. Remove and rotate genuine credentials. Do not add them to the baseline.
3. For a verified public checksum, Git revision, or synthetic fixture, retain only the corresponding individual finding and document why it is not a credential. Preserve existing per-finding review decisions when refreshing moved locations. Do not disable a detector or suppress a whole path to make the scan pass.
4. Run `python scripts/ci/verify_secret_detection.py` and `tests/test_secret_baseline_consistency.py`, then repeat the tracked-file scan used by `.github/workflows/ci.yml`. The synthetic probe must still fail detection as intended, and the real repository scan must pass.

`tests/test_secret_baseline_consistency.py` checks that reviewed hex findings point to existing source hashes; it does not decide whether a value is safe. A line match or a clean scan cannot replace review of new content. `detect-secrets audit .secrets.baseline` is available for interactive review.
