# Package compatibility / Kompatibilita balíčků

## English

- **Windows x64:** per-user installer, portable ZIP, or single-file EXE.
- **macOS:** separate Apple Silicon (`arm64`) and Intel (`x86_64`) DMGs. Builds
  are unsigned and unnotarized; macOS may show its own warning.
- **Linux x86-64:** AppImage or Debian package. Published binaries need glibc
  2.39 or newer. AppImage needs FUSE or the extraction fallback.

Choose a package for your OS and CPU. Other distributions, desktop environments,
and display setups may need different runtime libraries. Source use needs Python
3.12 and the platform's Qt libraries.

## Česky

- **Windows x64:** instalátor pro uživatele, přenosný ZIP nebo samostatné EXE.
- **macOS:** samostatné DMG pro Apple Silicon (`arm64`) a Intel (`x86_64`).
  Vydání nejsou podepsaná ani notarizovaná; macOS může zobrazit vlastní
  upozornění.
- **Linux x86-64:** AppImage nebo balíček Debian. Vydané binárky potřebují glibc
  2.39 nebo novější. AppImage potřebuje FUSE nebo postup rozbalení.

Vyberte balíček pro svůj OS a procesor. Jiné distribuce, desktopová prostředí
a zobrazovací systémy mohou vyžadovat odlišné knihovny. Spuštění ze zdrojů
potřebuje Python 3.12 a knihovny Qt dané platformy.
