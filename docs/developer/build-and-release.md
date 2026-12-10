# Build and release / Build a vydání

## English

### Development environment

Use Python 3.12 and uv 0.13.8. From the repository root:

```sh
python -m pip install uv==0.13.8
uv sync --locked --group build --group test --group quality
uv run --locked python app.py --demo
```

`uv.lock` pins the cross-platform environment; `requirements*.txt` are generated pip exports. The application uses an independently installed Mutagen CLI for real sessions. For source use on Linux, install Qt's system libraries from `.github/workflows/ci.yml`. Source use still requires Python 3.12 even on a distribution whose default Python has another version.

### Checks and local Windows builds

For a distribution build, use the [testing guide](testing.md) and the build scripts. These run source checks, tests, offscreen GUI smoke tests, PyInstaller and the resulting executable's self-test. They stop on failure; an older executable in an output directory is not evidence of a successful new build.

| Windows script | Output | Distribution unit |
| --- | --- | --- |
| `build_fast.cmd` | `dist-fast/MutagenControl/MutagenControl.exe` | The entire `MutagenControl` directory |
| `build_portable_folder.cmd` | Same as `build_fast.cmd` | The entire directory; this is a wrapper |
| `build_exe.cmd` | `dist/MutagenControl.exe` | Single executable |
| `build_debug.cmd` | `dist-debug/MutagenControl-Debug/MutagenControl-Debug.exe` | Entire directory, with a console for diagnostics |

`build_debug.cmd` expects an existing `.venv`; the fast and single-file builders can create it. All builders require build/test dependencies, not just `start.cmd`'s runtime environment. The application version is declared in `pyproject.toml` and `src/mutaui/__init__.py`; Windows file metadata lives in `assets/version_info.txt`.

### Workflow responsibilities

| Workflow | Trigger and targets | Outputs and checks |
| --- | --- | --- |
| `.github/workflows/ci.yml` | PRs and pushes to `master`; Windows, Ubuntu 24.04, macOS ARM64 and Intel | Static/tests, evidence reports, synthetic performance, packaged smoke checks, Windows installer lifecycle, macOS DMGs, Linux packages and loopback OpenSSH acceptance |
| `.github/workflows/release.yml` | `v*` tag pushes, or manual dispatch selecting an existing version tag; Windows, Ubuntu 24.04, `macos-15`, `macos-15-intel` | Checks the resolved tag commit, builds Windows installer/portable ZIP/EXE, Linux AppImage/deb and macOS DMGs, then publishes packages, SBOMs and SHA-256 checksums |
| `.github/workflows/windows-build.yml` | Manual dispatch; Windows | Both EXE layouts, installer, packaged/crash-recovery checks and workflow artifacts; tag-scoped attestations and optional signing when signing credentials are available |

The release workflow resolves the tag to one commit, verifies that the tag, application and project versions agree, and rechecks the tag before publishing. It produces CycloneDX SBOMs for all three OS families. It does **not** sign or notarize release packages or attach release attestations. The separate Windows workflow's conditional signing/attestation steps do not attest packages from the release workflow.

Build on each target OS; the workflows do not cross-compile. Linux packages are built on Ubuntu 24.04 and declare glibc 2.39 as the runtime floor. macOS DMGs are configured for Apple Silicon and Intel. The v9.8.0 release completed the four-platform matrix; the [acceptance record](../acceptance-traceability.md) links its exact commit and run. This hosted result does not replace manual checks of each supported desktop environment.

The AppImage build verifies the SHA-256 of both the build tool and the embedded runtime against `packaging/linux/supply-chain.json`. It passes the verified runtime file to `appimagetool`.

The Windows CI installer check uses a disposable profile. It verifies retained settings, history, and profile data through installation, upgrade, rollback, and uninstall. Upgrade and rollback depend on an earlier stable installer being available.

Installed Windows executable identity is checked from the actual PE version resource: both `FileVersion` and `ProductVersion` strings and all four numeric components of each must match the selected release. The CI Windows build embeds `assets/version_info.txt`, as the release builds already do. The current candidate also runs `--version`, `--help`, and an invalid-option probe with captured stdout/stderr pipes, bounded timeouts, and checked exit codes. Version output must be exactly one expected version line with a single LF or CRLF terminator; extra whitespace or lines are rejected. Historical baseline and rollback executables use PE identity checks because their windowed builds may not expose CLI output; their real process self-tests and profile-preservation checks still run. The verifier reads metadata using [Windows FileVersionInfo](https://learn.microsoft.com/en-us/dotnet/api/system.diagnostics.fileversioninfo), without launching or modifying the executable to obtain its version.

See [installation](../installation.md) and the [capability matrix](../capability-matrix.md). Creating a release tag or publishing is a separate release action, not part of a normal documentation or code PR.

## Česky

Použijte příkazy v sekci výše pro aktuální Python, uv a prostředí z lockfile; soubory `requirements*.txt` jsou generované exporty pro pip. Živé relace vyžadují samostatně nainstalované Mutagen CLI. Spuštění ze zdrojů na Linuxu vyžaduje systémové knihovny Qt a Python 3.12, nikoli libovolný výchozí Python distribuce.

Sestavení AppImage ověří SHA-256 balicího nástroje i přibaleného runtime podle `packaging/linux/supply-chain.json`. Nástroji `appimagetool` předá ověřený soubor runtime.

Windows skripty vytvářejí přenosnou složku, samostatné EXE nebo diagnostickou složku s konzolí podle tabulky. Před sestavením kontrolují zdroje a testy, po sestavení spouštějí self-test balíčku. Starý soubor v `dist*` nedokládá úspěch nového buildu. `build_debug.cmd` potřebuje již vytvořené `.venv`.

Běžné PR workflow i release workflow běží na Windows, Ubuntu 24.04 a macOS Apple Silicon i Intel. Release navíc ověří konkrétní commit tagu i shodu verzí a publikuje Windows instalátor/ZIP/EXE, Linux AppImage/deb, macOS DMG, SBOM pro všechny tři rodiny OS a SHA-256 kontrolní součty. Release balíčky nepodepisuje ani nenotarizuje a nevytváří k nim attestations. Samostatný ruční Windows workflow má podmíněné kroky pro podpis a attestations; ty se nevztahují na balíčky jiného workflow.

Identita nainstalovaného Windows EXE se ověřuje ze skutečných PE metadat: řetězce `FileVersion` a `ProductVersion` i všechny čtyři číselné části obou verzí musí odpovídat vybranému vydání. Windows build v CI vkládá `assets/version_info.txt`, stejně jako release buildy. Nový kandidát navíc spouští `--version`, `--help` a chybný přepínač se zachycenými stdout/stderr, časovým limitem a kontrolou návratového kódu. Výstup verze musí obsahovat právě očekávanou verzi s jedním zakončením LF nebo CRLF; další mezery či řádky se odmítnou. Starší výchozí verze a rollback používají pro identitu PE metadata, protože jejich windowed buildy nemusí poskytovat výstup CLI. Jejich skutečné procesní self-testy a kontroly zachování profilu zůstávají součástí ověření; starší binární soubory se kvůli získání verze neupravují.

Každá platforma se sestavuje na vlastním OS. Linux balíčky mají minimum glibc 2.39. Vydání v9.8.0 dokončilo matici všech čtyř platforem; [přehled akceptace](../acceptance-traceability.md) odkazuje na konkrétní commit a běh. Tento výsledek nenahrazuje ruční testování všech desktopových prostředí. Viz [instalace](../installation.md) a [matice schopností](../capability-matrix.md). Vytvoření release tagu či publikování je samostatný krok, nikoli součást běžného PR.
