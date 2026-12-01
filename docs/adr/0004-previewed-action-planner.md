# ADR-0004: Mutations use previewed action plans

Status: accepted.

Native session, daemon, creation, and project actions use the shared planner for typed targets, risk classification, preview/consent, fresh preflight, bounded execution, and post-checks. High-risk operations have additional exact-target and recovery requirements. Unknown preconditions block execution.

Local YAML/settings edits use their own validated preview, stale-write, atomic-write, and backup paths; they are not all executed by `ActionPlanner`. The current boundaries are described in [Action planner](../action-planner.md) and [controlled replacement](../controlled-replacement.md).
