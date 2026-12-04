# Testing / Testování

## English

During development, run the tests and static checks relevant to the change. A source checkpoint may preserve unfinished work; state what was checked and what remains. The [runtime and integration guide](../TESTING.md) is the reference for full-run prerequisites, coverage, exact platform skips, isolated Mutagen/OpenSSH and packaged acceptance.

Regular CI and tagged releases still verify Windows, Ubuntu 24.04 and both macOS architectures. The test bundle binds JUnit and raw coverage to its exact commit/platform. The release workflow additionally creates the human-readable acceptance report; generate it locally when a consolidated report is actually needed. Full release, native GUI and live-service acceptance remain separate from focused tests.

## Česky

Při vývoji spouštějte testy a statické kontroly relevantní k dané změně. Rozpracovaný commit lze uložit; uveďte, co bylo prověřeno a co zbývá. [Runtime a integrační návod](../TESTING.md) je zdrojem pravidel pro úplnou sadu, pokrytí, povolená přeskočení, izolovaný Mutagen/OpenSSH a akceptaci balíčků.

Běžné CI a vydání nadále ověřují Windows, Ubuntu 24.04 a obě architektury macOS. Balík testů váže JUnit a nezpracované pokrytí na přesný commit/platformu. Release navíc generuje čitelný akceptační report; lokálně ho vytvářejte, pouze pokud je souhrn skutečně potřeba. Úplná release, nativní GUI a živá integrace jsou odděleny od cílených testů.
