# Native Mutagen projects and YAML editing

Open **Settings → Native Mutagen Projects → Manage Native Projects…** to add an
existing `mutagen.yml`/`mutagen.yaml` or create a new project. Creating a project
never overwrites an existing file and does not require an audit path or approval.
Previewing a new file is optional. If a preview fails, correct the path or YAML
or run the preview again after resolving the problem. Creation always validates
the file before writing. Removing a local reference requires confirmation and
leaves the project file and native sessions unchanged.
The viewer shows syncs, forwards, merged
configuration, hooks, custom commands, and external source changes.

## Edit the project file

The in-place editor validates the proposed project structure when saving. The
YAML adapter retains comments and unknown values. **Preview diff** is optional;
choose **Save project YAML** to save directly. There is no extra approval dialog
or automatic backup. Validation and saving run in the background; once saving
starts, wait for it to finish before closing the editor.

Náhled změn je volitelný. Uložení před zápisem ověří strukturu YAML a běží na
pozadí. Po jeho zahájení vyčkejte na dokončení, než editor zavřete.
Náhled před vytvořením souboru je volitelný. Při chybě opravte cestu nebo YAML,
případně po odstranění problému zopakujte náhled. Před zápisem se soubor vždy
ověří. Odebrání místní reference vyžaduje potvrzení. Soubor projektu i nativní
relace zůstanou beze změny.

Saving YAML does not recreate sessions or run project hooks. After saving, the
viewer reloads the file. Review a separate native project action when you want
Mutagen to apply the project workflow; editing a file does not change sessions
that were already created from it.

## External edits

The project viewer watches the source and shows external changes. The project
viewer rechecks the file after monitoring starts. If real-time monitoring is
unavailable, it warns and periodically checks instead; changes may appear with
a delay. A failed read does not establish that the displayed snapshot is current.
Prohlížeč po zahájení sledování soubor znovu načte. Není-li sledování v reálném
čase dostupné, upozorní a provádí pravidelné kontroly; změny se mohou objevit se
zpožděním. Neúspěšné načtení nepotvrzuje aktuálnost zobrazeného stavu.

The project editor checks that the file has not changed since it was loaded. If
it detects an intervening change, reload the project before saving. Application
writers coordinate through a lock, but external editors can ignore it. Avoid
editing the same file in another application while saving. Saves replace the
file without keeping a backup.

The reload/compare/manual-merge choices in the
[global Mutagen YAML editor](advanced/mutagen-global-config.md) are a separate
workflow. They are not offered by the project YAML dialog.

## Project actions and hooks

Pause, resume, flush, reset, start, terminate, and named custom commands use the
selected project's exact file identity. The action preview shows native CLI
arguments and applicable hooks. Start, terminate, and custom commands use typed
high-risk confirmation; hooks and custom commands also require explicit shell
consent. A change to the project file invalidates the action preview.

Enter the exact token shown in the second confirmation dialog. **Cancel** closes
the confirmation without running the action.

Action previews load the current project in the background. Wait for the preview
to finish, review it and grant consent again after any refresh. If recovery
finishes but the subsequent reload fails, the warning distinguishes these steps.
When an action finishes and the follow-up check confirms the expected project
state, the result dialog says **Project state verified**. A verification failure
appears alongside the action result.

Náhled akce načítá aktuální projekt na pozadí. Počkejte na dokončení náhledu;
po každém obnovení jej znovu zkontrolujte a potvrďte. Upozornění rozlišuje
dokončenou obnovu od následné chyby při načítání.
Ve druhém potvrzení opište zobrazený kód přesně. Tlačítko **Zrušit** zavře
potvrzení bez spuštění akce.
Po dokončení akce dialog zobrazí **Stav projektu byl ověřen**, pokud následná
kontrola potvrdí očekávaný stav. Případná chyba ověření se zobrazí u výsledku akce.

Hooks and custom commands can execute arbitrary shell code with the user's
permissions. Inspect them before confirming an action. Project-owned sessions
stay associated with their native project; they cannot use detached-session
replacement. See [projects and hooks](advanced/projects-and-hooks.md) and
[action planning](action-planner.md).

## Approved source and native project ownership

Mutating actions use a private copy of the exact reviewed YAML in the same project
directory. Relative endpoints and the working directory of hooks therefore stay
unchanged when an external editor changes the source after approval. The source
file is never temporarily replaced. MutaUI holds the original native project
lock while Mutagen reads the approved copy, then publishes the resulting native
project identifier before releasing the lock.
Lock metadata must describe a regular file with one link and no reparse attribute;
rejected locks release both the descriptor and the application mutex.

Verification uses `io.mutagen.project` and exact native session identifiers.
Unrelated sessions with the same display names do not affect the result. Pause
and resume also check the actual `paused` state. Start checks declared membership
and endpoints; flush and reset confirm command completion and stable exact scope,
which is not a guarantee of remote file convergence.

An interrupted action preserves its approved copy and a private recovery receipt
in the project directory. Further mutations are blocked until **Recover interrupted
project action…** is reviewed and confirmed in the action dialog. Recovery reconciles
native project bookkeeping without rerunning hooks or changing sessions. It
refuses an active native process, replaced lock, changed project identity, or an
unknown start result. Keep the receipt and inspect native sessions when recovery
reports uncertainty. External editors do not participate in MutaUI's locks; the
approved copy protects this action from edits to the original source, not from
other programs deliberately modifying its private execution artifacts.
Recovery receipts require the exact supported integer schema version and a string
source path. Invalid evidence is retained for inspection before any native mutation.

A start without a verified native project ID remains pending even when the CLI
returns success. Closing the action dialog during execution requires confirmation,
including the Cancel button and Escape key; closing the dialog does not stop the
native operation. Approved work continues even if it is still queued, including
verification, durable execution evidence, and action-plan finalization. Later
results are not delivered to a closed dialog.

### Česky: přerušená akce projektu

Akce používá přesnou schválenou kopii YAML ve složce projektu. Relativní cesty i
pracovní složka hooků zůstávají stejné. Původní zdrojový soubor se nepřepisuje a
ověření pracuje s ID projektu a přesnými ID relací.
Zámek musí být běžný soubor s jediným odkazem bez příznaku reparse; při odmítnutí
se uvolní jeho descriptor i aplikační zámek.

Po přerušení zůstane uložený záznam obnovy. V dialogu akcí zvolte **Obnovit
přerušenou akci projektu…** a potvrďte kontrolu uloženého stavu. Obnova opraví
evidenci projektu, ale znovu nespouští hooky ani nemění relace. Pokud běží původní
proces, změnilo se ID projektu nebo není znám výsledek vytvoření, obnova se
zastaví a uchová podklady ke kontrole.
Záznam obnovy vyžaduje přesnou podporovanou celočíselnou verzi schématu a zdrojovou
cestu jako řetězec. Neplatné podklady zůstanou zachované a zastaví nativní změny.

Vytvoření bez ověřeného nativního ID projektu zůstane nedokončené i po úspěšném
návratu CLI. Zavření dialogu během akce vyžaduje potvrzení také při použití tlačítka
Zrušit nebo klávesy Escape. Schválená operace po zavření dialogu pokračuje, i když
teprve čeká ve frontě, včetně ověření, trvalé evidence a uzavření plánu akce.
Zavřený dialog už nezobrazuje pozdější výsledky.
