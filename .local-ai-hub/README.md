# Local AI Hub Project Workspace

This directory contains repository-owned project plans and their recorded evidence.

- `plans/`: Versioned `.plan.json` task records, including historical completed work and dated acceptance receipts.
- `local/`: Machine-local cache, durable intents, and runtime session bindings (keep out of commits).

Start current work with [AGENTS.md](../AGENTS.md) and [CONTRIBUTING.md](../CONTRIBUTING.md). The [implementation map](../docs/implementation-inventory.md), [verification evidence](../docs/acceptance-traceability.md), and current source/workflows describe the checkout.

A plan's `active` lifecycle does not make every nested note current. Completed tasks keep their original SHA, release, and environment; blocked tasks may describe a different scope or superseded release policy. Reconcile them before continuing that task. Preserve historical receipts rather than replacing their old commit IDs with today's HEAD. Do not infer new authorization to release, run native acceptance, or change platform gates from a historical handoff.
