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
| `--help` | Print launch-command help and exit |
| `--install-linux-file-manager-integration` | Install per-user folder actions for a packaged Linux app |
| `--remove-linux-file-manager-integration` | Remove unchanged folder actions recorded in the ownership manifest |
| `--migrate-linux-file-manager-integration` | Explicitly migrate a supported older ownership manifest |

`--version` and `--help` write to standard output before starting the GUI. On
Windows, the graphical package also supports redirected output through an
inherited pipe or file handle when Python's usual output stream is unavailable.
These commands do not create a console window. Use a shell pipeline or process
capture when querying the Windows package; the application does not attach to
the parent console. A failed or unavailable output destination returns a nonzero
exit status. Invalid arguments go to standard error and return status 2 when the
diagnostic is written successfully.

## Výstup příkazů

Volby `--version` a `--help` vypíšou verzi nebo nápovědu před spuštěním GUI.
Grafický balíček pro Windows podporuje také přesměrování do roury nebo souboru,
i když Python nemá běžný výstupní proud. Příkazy nevytvářejí konzolové okno
a nepřipojují se ke konzoli rodičovského procesu; použijte rouru shellu nebo
zachycení výstupu spuštěného procesu. Nedostupný výstup nebo chyba zápisu vrátí
nenulový návratový kód. Neplatné argumenty se vypisují na standardní chybový
výstup a při úspěšném zápisu diagnostiky vracejí kód 2.

## Instance routing

A second ordinary GUI launch sends one bounded JSON request to the first instance and exits after acknowledgement. The local socket is scoped to the OS user and the normalized profile directory. Independent profiles do not route commands to each other. `--version`, `--self-test` and file-manager maintenance are handled before the GUI instance broker. Demo launches use an isolated temporary profile and do not route to the normal instance.

On a new profile, opening a folder, session, project, or Session Doctor from
the command line shows the requested view without the automatic Welcome
wizard. The next ordinary launch can still show the wizard.

The primary instance holds a separate per-user process lock for its lifetime.
A connection failure never authorizes removal while another live process owns
that lock. Only after acquiring it, and observing a refused or missing socket,
can a new process remove an abandoned socket and listen again. Connection
timeouts preserve the socket. Dead-owner detection can reclaim a lock after a
crash; a long-running or suspended process does not lose ownership just because
time has passed.

Requests and replies are newline-framed, limited to 4 KiB, and share an exact
request identifier. The acknowledgement means that the validated navigation
request was delivered to the running application's request signal, not that a
Mutagen action completed. Incomplete clients expire after three seconds; the
broker limits simultaneous clients and releases sockets after disconnect.
The implementation is in `src/mutaui/services/instance_lifecycle.py`.

Folder matching uses the latest non-stale sync snapshot and local paths. Missing IDs, remote paths and stale snapshots do not silently select another session. Multiple overlapping roots remain explicit choices.

`Ctrl+K` searches pages, current session names/IDs and commands to focus a sync/forward, open a native project or open Doctor. Flush is offered only for current unpaused syncs and still uses the action planner and exact session ID.

## File-manager integration

The Windows installer offers an unchecked, per-user **Send To → Mutagen Control** shortcut. It passes one selected path to `--open-folder`, needs no elevation and is removed on uninstall. An upgrade with this option selected replaces the old shortcut with a doubled extension when it points to the same installation. Existing shortcuts with other targets or arguments are preserved. To remove the installed shortcut through the installer, uninstall and reinstall without selecting the option.

Linux packages support opt-in Nautilus, Dolphin and Nemo hooks. [Linux setup](getting-started/linux.md) shows the AppImage commands. Installation requires an absolute, persistent packaged executable; transient extraction paths and source-mode installation are rejected. The current ownership manifest is v4. Explicit migration accepts verified v2/v3 manifests at the originally recorded executable path; ordinary install and removal use v4 only.

The installer verifies owned files before changing or removing them. Reinstalling at the same path is idempotent; if another valid executable still owns the hooks, remove them before registering a new path. Files modified outside MutaUI cause a conflict instead of being silently overwritten.

The Dolphin action accepts one folder. To update an action installed by an
older build, remove the existing MutaUI hooks and install them again using the
updated AppImage. This picks up the single-folder limit and support for special
characters in the AppImage path.

macOS Finder/Services folder integration is not implemented.
