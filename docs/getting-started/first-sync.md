# First sync / První synchronizace

## English

Closed the setup guide or installed Mutagen later? In current source builds, open **Settings → Mutagen CLI → Open Mutagen setup**. Opening it does not start the service or create a session.

1. Install Mutagen CLI separately and confirm `mutagen version` works. Read the official [Getting Started guide](https://mutagen.io/documentation/introduction/getting-started). If the service is stopped or both session lists report a daemon connection timeout, choose **Start Mutagen daemon** on **Overview** and confirm the command. If the status is unknown, open **Diagnostics**.
2. Create two disposable local folders with a few sample files. Do not use valuable or sole copies of data for a first run.
3. Launch MutaUI, choose **New Sync**, select the folders, and inspect mode, direction, endpoint paths, and the complete operation preview.
4. Start only when the preview matches your intent. Change a sample file on one side, refresh the session, and inspect the other side. Mutagen can propagate modifications and deletions.
5. Select the disposable session and use **Terminate Session** when done. This removes the session from Mutagen; the test folders remain for you to delete. See [Basic vs Advanced](basic-vs-advanced.md) and [Troubleshooting](../troubleshooting.md) before connecting important data.

For SSH, read [SSH profiles](../ssh-profiles.md) and the official [SSH transport guide](https://mutagen.io/documentation/transports/ssh). Unknown or changed host keys must be verified through a trusted channel; never bypass strict checking.

Creation and daemon checks run in the background before confirmation. If the
selected CLI, command options, or creation configuration changes during this
check, review a new preview. Cancelling or failing before submission releases the
unused action plans so you can retry immediately.

Each confirmation authorizes one execution. A cancelled, expired, or completed
preview must be reviewed again; retrying an old preview cannot run it twice or
interrupt an operation that already started.

Work already requested from the setup wizard continues after you close it.
Results belong to that wizard and selected CLI; reopening the wizard starts with
fresh status and does not display an earlier pending result. Selecting another
executable also clears the displayed local daemon/test status; run the check
again for that executable if needed.

## Česky

Zavřeli jste průvodce nebo jste Mutagen doinstalovali později? V aktuální zdrojové verzi zvolte **Nastavení → Mutagen CLI → Otevřít průvodce nastavením Mutagenu**. Samotné otevření nespustí službu ani nevytvoří relaci.

1. Samostatně nainstalujte Mutagen CLI a ověřte příkaz `mutagen version`. Přečtěte si oficiální [Začínáme](https://mutagen.io/documentation/introduction/getting-started). Pokud je služba zastavená nebo u obou seznamů relací vyprší čas na připojení ke službě, na stránce **Přehled** zvolte **Spustit službu Mutagen** a potvrďte příkaz. Při neznámém stavu otevřete **Diagnostiku**.
2. Vytvořte dvě dočasné místní složky s několika ukázkovými soubory. Při prvním pokusu nepoužívejte důležitá data ani jejich jedinou kopii.
3. Spusťte MutaUI, zvolte **New Sync**, vyberte složky a zkontrolujte režim, směr, cesty endpointů i celý náhled operace.
4. Spusťte synchronizaci jen tehdy, když náhled odpovídá záměru. Upravte vzorový soubor na jedné straně, obnovte relaci a zkontrolujte druhou stranu. Mutagen může přenášet změny i mazání.
5. Po testu vyberte dočasnou relaci a použijte **Ukončit relaci** (**Terminate Session**). Tím se odstraní relace z Mutagenu; testovací složky zůstanou a můžete je smazat. Před připojením důležitých dat si přečtěte [Základní a pokročilý režim](basic-vs-advanced.md) a [řešení potíží](../troubleshooting.md).

Pro SSH si přečtěte [SSH profily](../ssh-profiles.md) a oficiální [dokumentaci SSH transportu](https://mutagen.io/documentation/transports/ssh). Neznámé nebo změněné host klíče ověřte důvěryhodným kanálem; nikdy neobcházejte striktní kontrolu.

Kontroly vytvoření relace a démona probíhají před potvrzením na pozadí. Pokud se
mezitím změní vybraný CLI, parametry příkazu nebo konfigurace vytvoření relace,
zkontrolujte nový náhled. Zrušení nebo chyba před odesláním uvolní nepoužité plány
akcí, takže můžete hned zopakovat kontrolu.

Každé potvrzení opravňuje k jednomu spuštění. Zrušený, vypršený nebo dokončený
náhled je nutné znovu zkontrolovat a potvrdit; opakování starého náhledu nespustí
akci podruhé ani nepřeruší už zahájenou operaci.

Práce už vyžádaná v průvodci pokračuje i po jeho zavření. Výsledky patří tomu
průvodci a vybranému CLI; znovu otevřený průvodce začíná s novým stavem a
nezobrazuje výsledek dřívější rozpracované kontroly. Výběr jiného
spustitelného souboru také vymaže zobrazený stav démona a místního testu;
podle potřeby proveďte kontrolu znovu pro nově vybraný soubor.
