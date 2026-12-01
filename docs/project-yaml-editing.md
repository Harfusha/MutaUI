# Native Mutagen projects and YAML editing

Open **Settings → Native Mutagen Projects → Manage Native Projects…** to add an
existing `mutagen.yml`/`mutagen.yaml` or create a new project. Creating a project
never overwrites an existing file. The viewer shows syncs, forwards, merged
configuration, hooks, custom commands, and external source changes.

## Edit the project file

The in-place editor validates the proposed project structure and shows a unified
diff. The YAML adapter retains comments and unknown values. Choose **Validate
and preview diff**, review the change, check the consent control, then choose
**Apply with backup** and confirm the write. The writer checks the source hash,
keeps a backup, and records a local JSONL audit event.

Saving YAML does not recreate sessions or run project hooks. After saving, the
viewer reloads the file. Review a separate native project action when you want
Mutagen to apply the project workflow; editing a file does not change sessions
that were already created from it.

## External edits

The project viewer watches the source and shows external changes. The project
editor binds its preview to the loaded hash; a concurrent change causes preview
or apply to fail without overwriting the external version. Preserve any draft
you need, close the editor, reload the project, and review a fresh edit.

The reload/compare/manual-merge choices in the
[global Mutagen YAML editor](advanced/mutagen-global-config.md) are a separate
workflow. They are not offered by the project YAML dialog.

## Project actions and hooks

Pause, resume, flush, reset, start, terminate, and named custom commands use the
selected project's exact file identity. The action preview shows native CLI
arguments and applicable hooks. Start, terminate, and custom commands use typed
high-risk confirmation; hooks and custom commands also require explicit shell
consent. A changed source hash invalidates the reviewed action.

Hooks and custom commands can execute arbitrary shell code with the user's
permissions. Inspect them before confirming an action. Project-owned sessions
stay associated with their native project; they cannot use detached-session
replacement. See [projects and hooks](advanced/projects-and-hooks.md),
[action planning](action-planner.md), and [runtime testing](TESTING.md).
