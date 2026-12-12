# Conflict Inspector / Inspektor konfliktů

## English

Open **Diagnostics → Conflict Inspector** to review conflicts from the latest
successful native `sync list` snapshot. The view groups them by session and
relative path, supports text and session filters, and shows the exact session
ID and reported ALPHA/BETA changes. When Mutagen truncates a large list, MutaUI
shows its excluded count.

On Linux and Windows the inspector shows unfinished manual-resolution data
found in system temporary folders, along with recovery records left by older
experimental builds. Review the affected session, conflict path and retained
file locations. The app does not restore files automatically. Keep affected
sessions paused while reviewing retained recovery data. Manual resolution is
available only for supported local/local conflicts; transaction data stays
outside both sync roots.

Change kinds come from native `old`/`new` fields. Missing values stay unknown.
The conflict list uses loaded metadata and never chooses a winning copy. Remote
contents are read only when you explicitly choose **Fetch ALPHA…** or
**Fetch BETA…**. A stale snapshot or one without a successful observation time
shows no current conflict rows. Refresh native status before acting.

### Actions

- **Open ALPHA / Open BETA** opens an existing local path inside that
  endpoint root. Paths that escape the root through traversal or symlinks are
  refused.
- **Fetch ALPHA… / Fetch BETA…** reads one selected conflict file over SFTP.
  Choose a private key; host-key verification uses `~/.ssh/known_hosts`.
  Fetch starts after key selection, reads at most 2 MiB, keeps the copy in a
  temporary folder until this window closes, and does not change remote files.
  See [remote inspection](remote-inspection.md).
- **Compare…** compares the inspected remote copy with the local endpoint using
  a diff program you select. Its accessible name is “Compare with local copy”.
  See [copy comparison](conflict-diff.md).
- **Advice rules…** opens the optional exact-path
  [recommendations](conflict-recommendations.md). Its accessible name is
  “Manage advice rules”. Advice never applies a choice automatically.

Remote inspection and comparison are read-only. Manual resolution replaces the
losing local copy, then asks Mutagen to converge the exact session. Close other
Mutagen clients that can change the paths first; the daemon does not expose a
global lock for independent clients. Remote endpoints remain read-only. See
[manual conflict resolution](manual-conflict-resolution.md).

## Česky

Otevřete **Diagnostika → Inspektor konfliktů** a prohlédněte konflikty z
posledního úspěšného nativního výpisu `sync list`. Seznam seskupuje konflikty
podle relace a relativní cesty, podporuje filtrování textem a relací a ukazuje
přesné ID relace i nahlášené změny ALPHA/BETA. Pokud Mutagen velký seznam
zkrátí, MutaUI zobrazí počet vynechaných položek.

Na Linuxu a Windows inspektor zobrazí nedokončená data ručního řešení nalezená
v systémových dočasných složkách i záznamy o obnově ze starších experimentálních
sestavení. Prohlédněte relaci, cestu konfliktu a umístění zachovaných souborů.
Aplikace soubory automaticky neobnovuje. Dotčené relace ponechte při kontrole
pozastavené. Ruční řešení je dostupné jen pro podporované místní/místní konflikty;
transakční data zůstávají mimo oba kořeny synchronizace.

Druhy změn vycházejí z nativních polí `old`/`new`. Chybějící hodnoty zůstávají
neznámé. Seznam konfliktů používá načtená metadata a nikdy nevybírá vítěznou
kopii. Obsah vzdáleného souboru načte až po výslovné volbě **Načíst ALPHA…**
nebo **Načíst BETA…**. U zastaralého snímku nebo bez úspěšného času pozorování
nezobrazí aktuální konflikty. Před akcí obnovte nativní stav.

### Akce

- **Otevřít ALPHA / Otevřít BETA** otevře existující místní cestu
  uvnitř kořene endpointu. Cesty mimo kořen přes průchod nadřazenými složkami
  nebo symbolické odkazy odmítne.
- **Načíst ALPHA… / Načíst BETA…** přečte vybraný konfliktní soubor přes SFTP.
  Vyberte soukromý klíč; hostitelský klíč ověří podle `~/.ssh/known_hosts`.
  Načítání začne po výběru klíče, přečte nejvýše 2 MiB, ponechá kopii v
  dočasné složce do zavření okna a vzdálené soubory nezmění. Podrobnosti viz
  [vzdálená kontrola](remote-inspection.md).
- **Porovnat…** porovná načtenou vzdálenou kopii s místním endpointem pomocí
  zvoleného programu pro rozdíly. Přístupný název je „Porovnat s místní kopií“.
  Viz [porovnání kopií](conflict-diff.md).
- **Pravidla doporučení…** otevře volitelná
  [doporučení pro přesné cesty](conflict-recommendations.md). Přístupný název je
  „Spravovat pravidla doporučení“. Doporučení nikdy nevybírá kopii automaticky.

Vzdálená kontrola i porovnání jsou pouze pro čtení. Než změny použijete na
endpointu, pracujte se samostatnou kopií. Ruční řešení nahradí prohrávající
místní kopii a požádá Mutagen o sjednocení přesné relace. Nejdřív zavřete ostatní
klienty Mutagenu, které mohou tyto cesty měnit; daemon neposkytuje globální
zámek pro nezávislé klienty. Vzdálené koncové body zůstávají pouze pro čtení.
Viz [ruční řešení konfliktů](manual-conflict-resolution.md).
