# Linux setup / Nastavení Linuxu

## English

1. Download the x86-64 AppImage or amd64 Debian package from [GitHub Releases](https://github.com/Harfusha/MutaUI/releases) and verify it against `SHA256SUMS.txt`. Prebuilt binaries require **glibc 2.39 or newer**. This minimum is not a guarantee for every distribution; Ubuntu 24.04 is the CI target.
2. Mark the AppImage executable (`chmod +x <file>.AppImage`) and launch it, or install the Debian package using `sudo apt install ./<file>.deb` on a system satisfying its dependencies.
3. Install Mutagen CLI separately using the [official guide](https://mutagen.io/documentation/introduction/installation), and verify `mutagen version` in a terminal.
4. Launch MutaUI and follow [First sync](first-sync.md) with temporary local folders.

The AppImage uses the distribution's Fontconfig library (`libfontconfig1` on Ubuntu, `fontconfig` on Fedora). The Debian package installs with its declared Fontconfig dependency. If FUSE is unavailable, start the AppImage in extraction mode using a private temporary directory. Replace the example path with your downloaded file.

```sh
mutaui_tmp="$(mktemp -d)"
TMPDIR="$mutaui_tmp" APPIMAGE_EXTRACT_AND_RUN=1 ./MutagenControl-9.8.0-linux-x86_64.AppImage
rm -rf -- "$mutaui_tmp"
```

The last command removes only the temporary extraction directory after the app exits. Source use on older systems still requires **Python 3.12**, the locked Python packages and Qt system libraries; follow [build and release](../developer/build-and-release.md).

### Upgrade or roll back

Close MutaUI and back up your profile before replacing the package. Upgrade a
DEB installation with `sudo apt install ./<new-file>.deb`. With AppImage, use
the same absolute path if folder actions are configured. For rollback, keep
the previous verified package and a profile backup from that version. See
[backup and recovery](../troubleshooting/backup-and-recovery.md).

### Optional folder actions

AppImage builds can install per-user actions for Nautilus, Dolphin and Nemo without administrator access. Keep the AppImage in a permanent location and use its absolute path. The generated Dolphin folder action uses **Open folder in MutaUI** in English and **Otevřít složku v MutaUI** in Czech.

Opening a folder from its menu shows the requested view without the first-run
Welcome wizard. An ordinary launch can still show the wizard.

```sh
mutaui_appimage="$HOME/Applications/MutagenControl.AppImage"
APPIMAGE="$mutaui_appimage" "$mutaui_appimage" --install-linux-file-manager-integration
```

Use the same invocation with `--remove-linux-file-manager-integration` to remove the actions. Install/migrate requires the packaged app; source-mode installation is rejected. If upgrading an older v2/v3 ownership manifest, run `--migrate-linux-file-manager-integration` at the originally recorded executable path before normal install/removal. See [file-manager integration](../single-instance-cli.md) for the current v4 behavior.

See [installation](../installation.md), the [capability matrix](../capability-matrix.md) and [Troubleshooting](../troubleshooting.md).

## Česky

1. Z [GitHub Releases](https://github.com/Harfusha/MutaUI/releases) stáhněte x86-64 AppImage nebo amd64 balíček Debian a ověřte ho proti `SHA256SUMS.txt`. Předpřipravené binárky vyžadují **glibc 2.39 nebo novější**. Toto minimum nezaručuje podporu všech distribucí; cílem CI je Ubuntu 24.04.
2. Povolte spuštění AppImage (`chmod +x <soubor>.AppImage`) a spusťte jej, nebo nainstalujte balíček pomocí `sudo apt install ./<soubor>.deb` na systému splňujícím jeho závislosti.
3. Mutagen CLI nainstalujte zvlášť podle [oficiálního návodu](https://mutagen.io/documentation/introduction/installation) a v terminálu ověřte `mutagen version`.
4. Spusťte MutaUI a proveďte [první synchronizaci](first-sync.md) nad dočasnými složkami.

AppImage používá systémovou knihovnu Fontconfig (`libfontconfig1` na Ubuntu, `fontconfig` ve Fedoře). Balíček Debian ji uvádí mezi závislostmi. Pokud FUSE není dostupné, použijte příkazy výše pro extrakci AppImage do soukromé dočasné složky. Nahraďte ukázkovou cestu cestou ke staženému souboru. Po ukončení aplikace se odstraní dočasná složka vytvořená pomocí `mktemp -d`. Spuštění ze zdrojů na starších systémech vyžaduje Python 3.12, připnuté Python balíčky a knihovny Qt. [Build a vydání](../developer/build-and-release.md)

### Aktualizace a návrat ke starší verzi

Před výměnou balíčku ukončete MutaUI a zálohujte profil. Instalaci DEB
aktualizujte příkazem `sudo apt install ./<nový-soubor>.deb`. Pokud používáte
akce správce souborů, ponechte AppImage na stejné absolutní cestě. Pro návrat
si ponechte ověřený balíček předchozí verze a zálohu profilu z téže verze.
Podrobnosti najdete v návodu [Záloha a obnova](../troubleshooting/backup-and-recovery.md).

Volitelné akce pro Nautilus, Dolphin a Nemo se instalují pouze aktuálnímu uživateli. V ukázce nastavte `mutaui_appimage` na trvalou absolutní cestu a použijte `--install-linux-file-manager-integration`, případně `--remove-linux-file-manager-integration`. Instalace/migrace ze zdrojového režimu je odmítnuta. Starší manifest v2/v3 nejprve explicitně převeďte příkazem `--migrate-linux-file-manager-integration` na původně zaznamenané cestě k aplikaci. Podrobnosti uvádí [integrace správce souborů](../single-instance-cli.md). Vygenerovaná akce v Dolphinu má název **Otevřít složku v MutaUI**; při jiném jazyce systému se použije anglický název **Open folder in MutaUI**.

Otevření složky z nabídky zobrazí požadovaný pohled bez uvítacího průvodce.
Při běžném spuštění se průvodce může stále zobrazit.

Viz [instalace](../installation.md), [matice schopností](../capability-matrix.md) a [řešení potíží](../troubleshooting.md).
