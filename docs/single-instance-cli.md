# Single instance and launch commands

MutaUI has a small launch CLI implemented in `src/mutaui/services/command_line.py`. From a source checkout, prefix an option below with `uv run --locked python app.py`; for a package, use its executable. The options are mutually exclusive.

| Option | Behavior |
| --- | --- |
| No option | Start or focus the user's MutaUI instance |
| `--open-session EXACT_ID` | Focus the exact current session |
| `--open-folder LOCAL_PATH` | Find sync roots overlapping an existing local path; present all matches |
| `--open-project PROJECT_FILE` | Open the selected native Mutagen project |
| `--doctor` | Open Session Doctor |
| `--demo` | Start with synthetic data and session operations disabled |
| `--self-test` | Run the isolated packaged/demo smoke check and exit |
| `--version` | Print the application version and exit |
| `--install-linux-file-manager-integration` | Install per-user folder actions for a packaged Linux app |
| `--remove-linux-file-manager-integration` | Remove unchanged folder actions recorded in the ownership manifest |
| `--migrate-linux-file-manager-integration` | Explicitly migrate a supported older ownership manifest |

## Instance routing

A second ordinary GUI launch sends one bounded JSON request to the first instance and exits after acknowledgement. The local socket is scoped to the OS user. `--version`, `--self-test` and file-manager maintenance are handled before the GUI instance broker. A `--demo` launch shares the GUI socket and will focus an already running instance; close that instance before starting a new demo.

If the socket exists but cannot be reached, the broker attempts to remove the stale socket and listen again. Failure is reported instead of silently opening another instance. The implementation is in `src/mutaui/services/instance_lifecycle.py`.

Folder matching uses the latest non-stale sync snapshot and local paths. Missing IDs, remote paths and stale snapshots do not silently select another session. Multiple overlapping roots remain explicit choices.

`Ctrl+K` searches pages, current session names/IDs and commands to focus a sync/forward, open a native project or open Doctor. Flush is offered only for current unpaused syncs and still uses the action planner and exact session ID.

## File-manager integration

The Windows installer offers an unchecked, per-user Explorer **Send To** shortcut. It passes one selected path to `--open-folder`, needs no elevation and is removed on uninstall. To remove the installed shortcut through the installer, uninstall and reinstall without selecting the option.

Linux packages support opt-in Nautilus, Dolphin and Nemo hooks. [Linux setup](getting-started/linux.md) shows the AppImage commands. Installation requires an absolute, persistent packaged executable; transient extraction paths and source-mode installation are rejected. The current ownership manifest is v4. Explicit migration accepts verified v2/v3 manifests at the originally recorded executable path; ordinary install and removal use v4 only.

The installer verifies owned files before changing or removing them. Reinstalling at the same path is idempotent; if another valid executable still owns the hooks, remove them before registering a new path. Files modified outside MutaUI cause a conflict instead of being silently overwritten.

macOS Finder/Services folder integration is not implemented.
