# Platform and version capability policy

| Capability | Windows | macOS | Linux | Evidence policy |
|---|---|---|---|---|
| GUI runtime | CI packaged self-test passed; clean-user install/upgrade not verified | No package in current workflow; native GUI acceptance unverified | Ubuntu 24.04 x86-64 runner pinned to keep GLIBC at the declared 2.39 floor; hosted verification pending | CI evidence is not a clean-user support guarantee |
| Mutagen CLI | Discover installed binary and query `version`/`--help` | Same | Same | Runtime capability detection; do not infer from OS |
| Daemon registration / app auto-start | Windows HKCU Run (`mutagen daemon register`) | MutaUI-managed launchd user agent; upstream Mutagen CLI registration unsupported | MutaUI-managed systemd --user or XDG autostart; upstream Mutagen CLI registration unsupported | Keep MutaUI auto-start distinct from Mutagen daemon registration |
| Forward transports | Capability-gate TCP/npipe | Capability-gate TCP/Unix | Capability-gate TCP/Unix | Exact installed CLI help is authoritative |
| Packaging | Portable and single-file workflow; packaged self-test passed in CI | Release workflow is configured to build and smoke-check unsigned ARM64 and Intel DMGs; next hosted run remains unverified | AppImage and DEB CI/release build target pinned to Ubuntu 24.04; Ubuntu 26.04 candidate audit found GLIBC 2.43 dependencies | Clean-user install and supported-distro matrix remain required |

## Linux package and file-manager smoke (updated 2026-11-30)

| Distribution | Package and install evidence | File-manager evidence | Limits |
|---|---|---|---|
| Ubuntu 24.04 x86-64 | Final 9.3.0 DEB installed; packaged UI self-test passed; uninstall removed the executable and retained user settings | Nautilus, Dolphin, and Nemo menu actions passed | Container/Xvfb validation |
| Fedora 40 x86-64 | Final 9.3.0 AppImage self-test and per-user hook install, v3-to-v4 upgrade, and removal passed | Nemo Scripts menu launched the app with a selected path containing spaces | Container/Xvfb; `/dev/fuse` unavailable, so the hook's extraction fallback ran |
| Arch x86-64 | Final 9.3.0 AppImage self-test and per-user hook install, v3-to-v4 upgrade, and removal passed | Nemo Scripts menu launched the app with a selected path containing spaces | Container/Xvfb; `/dev/fuse` unavailable, so the hook's extraction fallback ran |
| Fedora 45 WSLg (source `b0b5e51`) | 45 integration tests and packaged self-tests passed; per-user AppImage install/run/removal passed and user data remained; DEB built but not installed | Test-user Nautilus/Nemo hooks invoked; Dolphin KService parsed and generated command launched | WSLg only; visible menu click failed with host `GetCursorPos` access denied; no physical Fedora or native DEB acceptance |
| Other distributions | Not acceptance-tested | Not acceptance-tested | GLIBC compatibility floor alone does not establish distro support |

Container and WSLg checks do not establish physical Fedora, native-host FUSE, accessibility, DPI, soak, or native installed-user acceptance. Current exact master CI run #156 passed on `ddb1f45886917892ef1dcb95e038848d4eb6806e`; run #121 remains historical.

## Candidate Mutagen CLI matrix (updated 2026-11-30)

The official stable release list identifies v0.18.1 as latest and v0.18.0 as the immediately preceding stable release. These are the candidate test pair only; this table does not claim either version is supported by MutaUI.

| Candidate | Role | CLI / daemon smoke | Sync and forwarding integration | Result |
|---|---|---|---|---|
| v0.18.1 | Latest stable | Pinned CLI install and isolated daemon integration passed in exact-SHA CI run #156 on Windows and Ubuntu; `daemon register --help` available | Isolated two-way-safe local-folder sync passed on Windows and Ubuntu; Mutagen forwarding and external SSH/SFTP scenarios remain untested | SHA256SUMS matched `76f8223d5e6b607efdd9516473669ae5492e4f142887352d59bc6934d1f07a2d`; Authenticode `NotSigned` |
| v0.18.0 | Previous stable | Windows x64 version/help and isolated daemon checks passed; official Windows amd64 tarball SHA256 verified | Windows x64 `tests/test_mutagen_integration.py`: 14 passed in 18.44s using temporary daemon and local folders; no SSH/SFTP or forwarding | ZIP hash `438405c73c26078120472612613ad97d9dc8e318a0656ab88eb71ff4b0ca4eee`; tar.gz hash `511e20ae47c9873c95f4db7742a2a0e3da423fcad38318481d16a775e5f97f91`; Authenticode `NotSigned` |

The release `SHA256SUMS` manifests were downloaded over HTTPS and matched; their GPG signatures were not verified because GPG is not installed. Targeted help comparison found identical long-option sets for v0.18.1/v0.18.0: 46 `sync create`, 18 `forward create`, and 1 `daemon register`; all help commands exited 0. Integration tests exercise isolated local-folder sync only. No Mutagen forwarding session, live external SSH/SFTP endpoint, or previous-version macOS/Linux integration was verified. Acceptance remains open for those scenarios and supported-OS coverage. Mutagen documents that the daemon must be restarted after upgrades because its command API is not stable.

Sources: [v0.18.1 release](https://github.com/mutagen-io/mutagen/releases/tag/v0.18.1), [v0.18.0 release](https://github.com/mutagen-io/mutagen/releases/tag/v0.18.0), [daemon upgrade guidance](https://mutagen.io/documentation/introduction/daemon/).

## Version strategy

- Keep dependency declarations in `pyproject.toml`, update `uv.lock`, and regenerate the pinned `requirements*.txt` compatibility exports. Review upgrades only after clean package smoke.
- PySide6 Essentials 6.8.3 is the current repository pin. `docs/TESTING.md` records later Qt pins that failed frozen import on the tested host.
- Do not pin Mutagen behavior to a remembered “latest” version. Discover installed version and supported commands/options at runtime.
- Establish a tested Mutagen compatibility matrix with current and previous supported releases before advertising compatibility.
- Unknown future native keys remain visible and preserved; unsupported actions fail closed with a reason.
