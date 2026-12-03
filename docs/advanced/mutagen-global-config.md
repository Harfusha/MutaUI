# Global Mutagen configuration / Globální konfigurace Mutagenu

## English

The global `~/.mutagen.yml` file is Mutagen-owned configuration. MutaUI's editor uses bounded UTF-8 input and a round-trip YAML adapter that preserves comments and unknown keys. It rejects duplicate keys and a non-mapping root. The current file is backed by its original bytes and hash; if an external edit occurs while the editor is open, reload, merge when available, or cancel instead of overwriting it blindly.

The editor reads and validates in the background. Files over 4 MiB cannot be edited; their complete contents and hash are not loaded. If the source text cannot be loaded, the editor keeps any existing draft read-only and labels it as a draft, not the loaded source. Comparison is unavailable until source text can be read. Inspect the original file in an external editor.

Saving takes the same advisory directory lock as other MutaUI writes, creates a private backup, and rechecks the source after backup IO immediately before replacement. On POSIX, a permissions change since preview also stops the write. The lock coordinates MutaUI; external editors may ignore it. The final pathname replacement is not an identity-conditional compare-and-swap, so close external writers while applying an edit and retain the backup until the result is checked.

The effective configuration preview distinguishes known defaults, global values, session overrides, and unknown provenance. A global change affects new sessions only. Existing sessions require an explicit reviewed replacement. See [settings reference](../settings-reference.md), [reconfiguration preview](../reconfiguration-preview.md), and [architecture decisions](../architecture.md).

Configuration previews and creation fingerprints read at most 4 MiB from a regular, non-symlink, non-reparse file and reject a file changed during reading. Pipes, devices, oversized files and sharing/permission errors produce an unavailable configuration result; they are never treated as an absent configuration. Session creation is blocked while its global configuration fingerprint cannot be verified. These reads preserve the source file and do not open a FIFO waiting for a writer.

## Česky

Globální soubor `~/.mutagen.yml` vlastní Mutagen. Editor MutaUI používá omezený UTF-8 vstup a round-trip YAML adaptér, který zachová komentáře a neznámé klíče. Odmítá duplicitní klíče a kořen, který není mapou. Původní bajty a hash chrání před přepsáním; zjistí-li editor souběžnou vnější změnu, zvolte načtení, dostupné sloučení nebo zrušení.

Editor načítá a ověřuje soubor na pozadí. Soubory větší než 4 MiB nelze upravovat; jejich úplný obsah ani hash se nenačítají. Pokud nelze načíst text zdroje, editor zachová existující návrh pouze ke čtení a označí jej jako návrh, nikoli načtený zdroj. Porovnání není dostupné, dokud nelze text zdroje přečíst. Původní soubor otevřete v externím editoru.

Uložení získá poradní zámek adresáře sdílený se zápisy MutaUI, vytvoří soukromou zálohu a po jejím zápisu znovu ověří zdroj těsně před náhradou. Na POSIX zastaví zápis také změna oprávnění od vytvoření náhledu. Externí editor nemusí zámek respektovat a náhrada cesty není podmíněná identitou souboru. Při použití změny proto zastavte externí zápisy a zálohu ponechte do kontroly výsledku.

Náhled výsledné konfigurace rozlišuje známé výchozí hodnoty, globální hodnoty, přepsání relace a neznámý původ hodnoty. Globální změna platí jen pro nové relace. Existující relace vyžaduje výslovně potvrzené nahrazení. Viz [přehled nastavení](../settings-reference.md), [náhled změny](../reconfiguration-preview.md) a [architekturu](../architecture.md).

Náhledy konfigurace a kontrolní otisky pro vytvoření relace čtou nejvýše 4 MiB z běžného souboru bez symbolického odkazu či reparse pointu a odmítnou soubor změněný během čtení. Roury, zařízení, příliš velké soubory a chyby sdílení nebo oprávnění znamenají nedostupnou konfiguraci; nepovažují se za chybějící soubor. Dokud nelze ověřit otisk globální konfigurace, vytvoření relace je zablokované. Čtení zachovává zdrojový soubor a nečeká na zapisovače do FIFO.
