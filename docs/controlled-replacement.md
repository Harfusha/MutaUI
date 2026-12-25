# Controlled session replacement

MutaUI can apply saved configuration proposals to eligible **sync and forwarding
sessions** by recreating one exact session. This is a separate action from saving
a draft. The old session ID is retired, and a verified replacement receives a new
native ID.

## Review and apply a saved proposal

1. Open the selected session's **Session Settings**, edit **Proposed value**, and
   save the draft. Current native values stay read-only.
2. Reopen the settings and choose **Review saved replacement proposal…** for sync
   or **Review saved forwarding replacement…** for forwarding.
3. Review the current/proposed diff, exact session ID, native command, and impact.
   Sync replacement clears history and rescans; forwarding replacement
   interrupts the listener.
4. Confirm the reviewed replacement. Execution runs off the UI thread and checks
   the source fingerprint again before terminating the old exact ID.

## Eligibility and limits

- The native snapshot must be current, complete, and reproducible. Unknown
  configuration fields and flags absent from the installed CLI help block the
  action.
- MutaUI needs verified local creation provenance for that exact session ID in
  `session-provenance.json`. Sessions created externally, interrupted creates,
  and sessions whose provenance could not be saved cannot be replaced through
  this flow. Provenance is excluded from portable exports.
- Sessions carrying `io.mutagen.project` belong to their native project. Use the
  [project YAML editor and project actions](project-yaml-editing.md) instead.
- Sync proposals use the supported field registry and CLI renderer. The
  replacement flow refuses `one-way-replica`; creating a replica has its own
  higher-risk confirmation.
- Forwarding proposals cover source/destination socket overwrite mode, owner,
  group, and permissions. CLI flag checks are not proof that a remote endpoint or
  filesystem supports the resulting socket configuration.

## Verification and recovery

The coordinator requires a consented R2 `sync_reconfigure` or
`forward_reconfigure` action plan for one locked session ID. It preserves the
observed settings in reviewed restore arguments, disables changed global
configuration through `--no-global-configuration`, and creates the replacement
with `--paused`. It checks the new native configuration before resuming a
previously running session; a previously paused session stays paused.

If creation or verification fails, an identified replacement is terminated by
its exact ID before a best-effort restore. An unknown creation outcome or
uncertain cleanup prevents blind replay that could produce another active
session. A restored session has a new ID; restoration does not restore the old
sync history or undo file changes already propagated by Mutagen.

Before termination, a private `replacement-journal` record saves the reviewed
restore command, expected configurations, exact IDs, and current phase. Each
native step updates that record durably. A termination timeout is reconciled
inside the coordinator; it cannot bypass recovery. A newly created session is
owned only when its exact ID was returned by the native create command. A new
session with a matching name or endpoints is insufficient evidence for cleanup.

After an interrupted process, Diagnostics offers **Interrupted replacements**.
Review the saved IDs and commands and give fresh consent. The review stays open
if consent is declined, another command is running, or recovery could not be
submitted. The displayed uncertainty describes the saved record, not a fresh
native check. Recovery checks the current native configuration, resumes a
verified known replacement when the original was running, or recreates the
original only when a previous create
cannot still be outstanding. Lost create responses and an uncertain termination
that still shows the original stay pending for manual inspection; recovery does
not guess an ID or issue a duplicate create. A changed recovery record invalidates
the displayed review. Completed native receipts are retained with a bound of 32;
unfinished receipts are preserved. Verified creation provenance and an idempotent
migration of local preferences/favorites are saved before the receipt closes.
Existing values on the new ID take precedence over migrated values. A failure
keeps the verified native session and a pending record. Freshly verified metadata
recovery never recreates or resumes an already completed native operation.

The receipt distinguishes the original, replacement, and restored IDs, verified
success, restore attempts, and uncertain recovery. The GUI writes phase events
to `session-replacement-audit.jsonl`. The replacement service records verified
creation provenance and moves local preferences/favorites to the new ID before
closing the receipt. The GUI reloads the committed metadata without rewriting
its previous in-memory settings. An audit or local-preference write failure is
reported separately from native success.

### Česky: dokončení přerušené náhrady

V **Diagnostice → Přerušená nahrazení relací** zkontrolujte uložená ID a příkazy
a potvrďte obnovu. Pokud potvrzení odmítnete, běží jiný příkaz nebo se obnovu
nepodaří spustit, kontrola zůstane otevřená. Zobrazená nejistota popisuje uložený
záznam, nikoli nově ověřený stav. Pokud není znám výsledek vytvoření, aplikace
nebude hádat nové ID ani vytvářet další relaci. Záznam zůstane uložený k ruční
kontrole.

Ověřený nativní výsledek se uzavře až po uložení původu relace, místních předvoleb
a oblíbených položek. Při chybě zápisu ověřená relace zůstane zachována a záznam
čeká na dokončení. Opakování zápisu metadat nejprve znovu ověří přesné ID, ale
relaci znovu nevytváří ani nespouští. Novější předvolby nového ID mají přednost.

The implementation is in `mutaui.services.replacement`,
`mutaui.services.replacement_journal`,
`mutaui.services.replacement_command`,
`mutaui.services.forward_configuration`, and the session actions controller.
Behavior depends on the installed Mutagen CLI and selected endpoint.
