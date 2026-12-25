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
| `build_mcp.cmd` | Console MCP executable in `dist-mcp/MutaUIMCP.exe` |

Build the MCP executable after `uv sync --group mcp --group build`. Configure
the MCP host to launch `MutaUIMCP.exe`; do not launch the windowed GUI executable
for stdio transport.

For a candidate with a separate `--specpath`, keep the entry script, import
path, icon and version resource absolute, rooted at the source snapshot.
PyInstaller resolves the PE version resource relative to the generated spec
file. Absolute inputs keep it independent of the spec/work location. Keep portable notices and license
texts together with the portable folder; the installer includes them separately.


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
| `build_mcp.cmd` | Konzolový MCP program v `dist-mcp/MutaUIMCP.exe` |

Před sestavením MCP programu spusť `uv sync --group mcp --group build`. V MCP
hostiteli nastav `MutaUIMCP.exe`; GUI program v režimu okna stdio transport
neposkytuje.

Při sestavení s odděleným `--specpath` použij absolutní cesty ke vstupnímu
skriptu, importům, ikoně a souboru s verzí, ukotvené ve zdrojovém snapshotu.
PyInstaller vyhodnocuje cestu k prostředku PE relativně k vytvořenému spec
souboru. Absolutní vstupní cesty jsou nezávislé na umístění work/spec složek.
Přenosná složka musí obsahovat licenční texty a
notices; instalátor je přidává samostatně.

