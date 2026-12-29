# Connections / Připojení

## English

In **Connection Profiles**, press Ctrl+F (⌘F on macOS) to search names and tags across all pages. Enter edits the selected row. Changing pages clears the selection. Favorite changes finish saving before the next edit.

MutaUI delegates session transport to Mutagen. Use the New Sync or New Forward wizard to choose local paths, SSH or Docker endpoints, and supported forwarding endpoints. Connection Profiles store reusable endpoint pairs and defaults in a separate local file; selecting a profile applies defaults only to a new session. It does not alter a running session.

If the profile's default settings contain invalid JSON, correct it in the same form. The other fields keep their values. Before creating a session, inspect the endpoint strings and command preview. For SSH aliases and strict host-key checks, see [SSH profiles](ssh.md). For endpoint capabilities, see the [capability matrix](../capability-matrix.md).

In current source builds, choosing a forwarding profile with Unix socket settings reveals those fields even in Basic mode. You can review or change ownership, permissions and overwrite mode before creation. Switching to a plain profile clears its socket settings. Existing sessions are unchanged.

A sync profile can specify its own file detection mode, polling interval and scan mode in the saved defaults. Non-preset combinations are shown as **Saved file detection settings** and included in the command preview. If a profile also contains settings the standalone wizard cannot represent, their exact keys and values are listed before review. Use a native YAML project under Projects to preserve those settings, or explicitly continue using only supported settings. The saved profile itself is not altered.

**Servers** shows what Mutagen last observed. Sync and forwarding lists expire independently after 60 seconds, even when refresh stops. Refresh before acting on a list marked **Last known**.

Use **Endpoints** to find a session by name, status, host, or path and compare both sides. If the latest check could not verify the session, both connection badges show **Connection unverified**. Refresh status to check again. If the selected session disappears, choose another from the list. In demo mode, the **Endpoints** and **Servers** pages show sample sessions, and server bulk actions are disabled.

## Česky

Na stránce **Servery** vidíte poslední stav zjištěný Mutagenem. Po 60 sekundách ztratí údaje platnost i při pozastaveném načítání. Synchronizace a přesměrování se posuzují zvlášť. Před hromadnou akcí obnovte zastaralý seznam.

Ve správci **Profilů připojení** stiskněte Ctrl+F (na macOS ⌘F) pro hledání v názvech a štítcích napříč stránkami. Enter otevře vybraný řádek k úpravě. Přechod na jinou stránku výběr zruší. Po změně oblíbených počkejte před další úpravou na dokončení zápisu.

Přenos dat zajišťuje Mutagen. V průvodci **Nová synchronizace** nebo **Nové přesměrování** vyberte místní cesty, koncové body SSH či Dockeru nebo podporované cíle přesměrování. **Profily připojení** ukládají dvojice koncových bodů a výchozí nastavení do samostatného místního souboru. Vybraný profil předvyplní údaje pro novou relaci.

Chybu v JSON výchozího nastavení opravíte přímo ve formuláři profilu. Ostatní hodnoty zůstanou vyplněné. Před vytvořením relace zkontrolujte koncové body a náhled příkazu. Nastavení aliasů SSH a ověření klíče hostitele popisují [SSH profily](ssh.md). Podporované kombinace uvádí [matice schopností](../capability-matrix.md).

V aktuální zdrojové verzi se po výběru profilu přesměrování s nastavením unixových socketů zobrazí tato pole i v základním režimu. Před vytvořením relace můžete zkontrolovat a upravit vlastnictví, oprávnění i režim přepsání. Při výběru běžného profilu se tato pole vymažou. Stávající relace se nezmění.

Profil synchronizace může obsahovat vlastní režim detekce změn, interval kontrol a režim procházení souborů. Kombinace mimo předvolby se zobrazí jako **Uložené nastavení detekce změn** a promítnou se do náhledu příkazu. Pokud profil obsahuje i hodnoty, které průvodce neumí použít, zobrazí jejich přesné klíče a hodnoty před kontrolou relace. Zvolte nativní projekt YAML v sekci Projekty, chcete-li je zachovat, nebo výslovně pokračujte volbou Použít jen podporovaná nastavení. Uložený profil se tím nemění.

Na stránce **Koncové body** vyhledejte relaci podle názvu, stavu, hostitele nebo cesty a porovnejte obě strany. Když se při poslední kontrole nepodaří relaci ověřit, oba koncové body zobrazí **Neověřené připojení**. Zkuste obnovit stav. Pokud vybraná relace zmizí, vyberte jinou. V demo režimu stránky **Koncové body** a **Servery** zobrazují ukázkové relace a hromadné akce na serverech jsou vypnuté.
