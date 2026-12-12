# Local development and package builds / Lokální vývoj a sestavení balíčků

## English

### Run the app

Use Python 3.12. Install the project dependencies once, then start the isolated
demo:

```sh
uv sync
uv run python app.py --demo
```

The demo uses synthetic sessions and a temporary profile. For real sessions,
install Mutagen CLI separately and run `uv run python app.py`. Linux may need
Qt system libraries from the distribution package manager.

### Optional Windows packages

Build only when you need an installer or portable copy. The scripts use the
existing Python environment and write output under ignored `dist*` folders:

| Script | Output |
| --- | --- |
| `build_fast.cmd` | Portable `dist-fast/MutagenControl/` folder |
| `build_portable_folder.cmd` | Same portable folder |
| `build_exe.cmd` | Single executable in `dist/` |
| `build_debug.cmd` | Diagnostic folder in `dist-debug/` |

CI and release workflows are manual. They do not run on local changes and do
not gate ordinary development. The optional CI workflow runs the full matrix;
the Windows workflow builds packages when dispatched manually.

## Česky

### Spuštění aplikace

Použij Python 3.12. Jednou nainstaluj závislosti projektu a spusť izolované
demo:

```sh
uv sync
uv run python app.py --demo
```

Demo používá syntetické relace a dočasný profil. Pro skutečné relace nainstaluj
Mutagen CLI zvlášť a spusť `uv run python app.py`. Linux může potřebovat
systémové Qt knihovny z balíčkovacího systému distribuce.

### Volitelné Windows balíčky

Sestavuj jen tehdy, když potřebuješ instalátor nebo přenosnou kopii. Skripty
použijí stávající Python prostředí a ukládají výstup do ignorovaných složek
`dist*`:

| Skript | Výstup |
| --- | --- |
| `build_fast.cmd` | Přenosná složka `dist-fast/MutagenControl/` |
| `build_portable_folder.cmd` | Stejná přenosná složka |
| `build_exe.cmd` | Samostatný program v `dist/` |
| `build_debug.cmd` | Diagnostická složka v `dist-debug/` |

CI a release workflow se spouštějí ručně. Nereagují na místní změny a
neblokují běžný vývoj. Volitelné CI spustí celou matici; ručně spuštěný
Windows workflow sestaví balíčky.
