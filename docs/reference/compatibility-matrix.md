# Package compatibility / Kompatibilita balíčků

## English

The tagged-release workflow builds the following artifacts. The v9.8.0 release completed all four build targets; see [acceptance traceability](../acceptance-traceability.md) for its source SHA, run, and assets. Check the actual release assets when downloading another version.

| Platform | Architecture and artifacts | Build/runtime boundary | Signing and acceptance |
| --- | --- | --- | --- |
| Windows | x64: Inno Setup installer, portable ZIP, single-file EXE | Built on `windows-latest`; source runs require Python 3.12 | No signing step in the release workflow. Installer and packaged tests exercise their runner; they do not establish a minimum supported Windows build |
| macOS | ARM64 and Intel: `.dmg` containing the application bundle | Built on `macos-15` and `macos-15-intel`; the plist patch declares a macOS 12.0 baseline | No signing/notarization step. Successful hosted builds do not establish manual GUI acceptance on every declared OS version |
| Linux | x86-64: AppImage and `.deb` | Built on Ubuntu 24.04; native-library audit rejects GLIBC requirements above 2.39 | SHA-256 release manifest; desktop libraries, display server, permissions, and distribution behavior still need verification |

For the published Linux binaries, treat GLIBC 2.39 as the distribution baseline. Older systems such as Ubuntu 22.04 or Debian 12 need a separately verified source environment or a build for that system; installing the prebuilt archive does not lower its native-library requirements. Source use still needs Python 3.12, the locked dependencies, and the platform's Qt runtime libraries.

AppImage execution needs FUSE or the documented extraction fallback. A GLIBC check alone does not establish support for every Linux distribution, X11/Wayland setup, file manager, accessibility configuration, or DPI setting. Refer to the [Linux setup guide](../getting-started/linux.md).

Checksums detect a changed download but are not a code-signing identity. Package creation, automated self-tests, clean-user installation, and manual desktop acceptance are different evidence. Keep them separate when reporting compatibility.

Mutagen is an external dependency. The [capability matrix](../capability-matrix.md) describes daemon registration, file-manager integration, and CLI checks; [CLI and capabilities](cli-and-capabilities.md) distinguishes local launch flags from Mutagen commands.

## Česky

Workflow vydání vytváří Windows x64 instalátor, přenosný ZIP a samostatné EXE; macOS ARM64 a Intel DMG; a Linux x86-64 AppImage a DEB. Vydání v9.8.0 dokončilo všechny čtyři build cíle. Konkrétní SHA, běh a balíčky jsou v [přehledu akceptace](../acceptance-traceability.md); u jiné verze ověřte její skutečně publikované soubory.

Windows build běží na `windows-latest`, ale neurčuje tím nejstarší podporovaný build Windows. macOS používá `macos-15` a `macos-15-intel`; metadata deklarují minimum macOS 12.0, které samo o sobě nedokládá ruční ověření všech těchto verzí. Workflow neobsahuje podepisování Windows ani podepisování/notarizaci macOS.

Linuxové balíčky vznikají na Ubuntu 24.04 a audit odmítne knihovny vyžadující GLIBC novější než 2.39. Pro publikované binárky počítejte s GLIBC 2.39. Starší distribuce, například Ubuntu 22.04 a Debian 12, vyžadují samostatně ověřené spuštění ze zdrojů nebo vlastní build; i ten potřebuje Python 3.12, uzamčené závislosti a knihovny Qt. AppImage vyžaduje FUSE nebo popsaný postup rozbalení.

SHA-256 ověřuje obsah souboru, nenahrazuje podpis vydavatele. Vytvoření balíčku, automatický self-test, instalace u čistého uživatele a ruční ověření desktopu jsou různé důkazy. Samotná verze GLIBC nezaručuje podporu všech distribucí, X11/Wayland prostředí, správců souborů, přístupnosti ani DPI. Podrobnosti jsou v [matici schopností](../capability-matrix.md) a [instalaci Linuxu](../getting-started/linux.md).
