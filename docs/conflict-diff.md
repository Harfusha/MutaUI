# Compare conflict copies

The Conflict Inspector can compare one explicitly fetched SSH conflict file with
the corresponding local file when the opposite endpoint is local.

1. Open **Diagnostics → Conflict Inspector** and select a conflict.
2. Choose **Inspect ALPHA remote copy…** or **Inspect BETA remote copy…** for the
   SSH side, select the authentication key, and confirm the read.
3. Choose **Compare with local copy…** and select an installed diff executable
   that accepts two file paths. The files are passed in ALPHA/BETA order.

Both inputs are copies in the inspection's private temporary directory. The GUI
limits each copy to 2 MiB. The local copy is checked for a stable file snapshot,
hashed, and marked read-only; the original local file is never passed to the
diff tool. The process receives exactly two file arguments through Qt's process
API, without shell parsing or a user-provided command string.

Copies remain available while the inspector and diff process need them; closing
the inspector waits for the diff process before cleanup. Comparing two remote
endpoints is not exposed. This comparison does not write to either endpoint or
clear native conflicts. Windows local/local file resolution is a separate
[manual resolution](manual-conflict-resolution.md) workflow.
