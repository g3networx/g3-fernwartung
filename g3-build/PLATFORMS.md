# g3 macOS and Linux FullClients

## Reproducible build

1. Check out the exact source commit with submodules (`git clone --recursive`).
2. Run the **g3 macOS and Linux clients** workflow on that commit; choose `macos`, `linux`, or `all`.
3. Native runner pairs are macOS Intel / Apple Silicon and Ubuntu x86_64 / ARM64. Rust, Flutter, vcpkg and Actions revisions are pinned in the workflow.
4. A completed build triggers **g3 platform package validation**. It downloads only architecture-matching artifacts, verifies their recorded SHA-256 digests and source run, corrects g3 package metadata, and runs native package/launch smoke checks. It does not rebuild the Rust client.
5. Keep the package together with `validation.json`, `SHA256SUMS`, logs and GUI preview. Publish only the packages whose validation job passed. A successful launch is not an end-to-end remote-session acceptance test.

## macOS

`g3Fernwartung.app` uses bundle ID `de.g3networx.fernwartung` and registers the `g3fernwartung:` URI scheme used by the web address book. The Swift runner calls the existing `rustdesk_core_main` entry point through the small native header `g3_bridge.h`; the committed generated Dart/Rust FFI ABI remains unchanged. Validation checks the exported Rust wire symbols and recompiles the menu with the g3 Swift module name.

The configured deployment targets are 10.14 for Intel and 12.3 for Apple Silicon. These build settings are not proof of operation on all older macOS versions. Report actual tested systems separately.

The Apple Silicon build workflow produces an ad-hoc lab artifact. From the same commit, run **g3 OpsLinX RustDesk 1.5.3 Linux and macOS lab packages** with `build_scope=notarize_macos_arm64` and the successful `macos_notary_build_run` ID. The signing workflow consumes only the exact ARM64 artifact and uploads the verified DMG, corresponding source and notarization receipts. It signs and staples both the app and final DMG, and checks them with Gatekeeper. The signing runner does not launch the application. Neither workflow updates a download selector or deploys to an OpsLinX server.

Configure the `macos-notarization` GitHub environment:

| Type | Name | Value |
| --- | --- | --- |
| Variable | `OPSLINX_MACOS_SIGNING_IDENTITY` | Exact certificate name, `Developer ID Application: Name (TEAMID)` |
| Secret | `MACOS_P12_BASE64` | Base64 of the password-protected `.p12` export containing the certificate and matching private key |
| Secret | `MACOS_P12_PASSWORD` | Password for the `.p12` export |
| Secret | `OPSLINX_MACOS_NOTARY_API_KEY` | Full contents of the dedicated App Store Connect team API key `.p8` |
| Secret | `OPSLINX_MACOS_NOTARY_KEY_ID` | Key ID for that API key |
| Secret | `OPSLINX_MACOS_NOTARY_ISSUER` | The App Store Connect Issuer ID for the same key |

Moving from an ad-hoc preview to the Developer ID app requires manual installation and a fresh grant of macOS Screen Recording and Accessibility. For subsequent updates, the installed and candidate bundles must satisfy each other's designated requirements and have the same Apple Developer ID team and bundle identifier. Before adding `macos_in_app_update_verified: true` to a platform release, verify a real update between two such signed builds on the MacBook and test both permissions without granting either again.

For acceptance, build two successive `macos_build_number` values with `build_scope=macos_arm64`. Set `macos_lab_update_base` only on the baseline, using an HTTPS fixture that serves `/macos_arm64/update.json` and `/macos_arm64` under that base. Leave the input empty on the successor so it has the production update origin. Sign both with the same Developer ID. Install the baseline and grant both permissions, then offer the notarized successor only on the lab feed. From the baseline's Updates dialog, install the successor and check its footer, live screen and remote mouse control without altering macOS privacy permissions. Record the signed DMG digest and test result before publishing that same file and its source archive.

## Linux

The Debian package is named `g3fernwartung`, version `1.5.0-g3.17` for the corrected Linux UI build. The service, launcher, desktop files, protocol handler and application files use a g3 namespace. The existing upstream shared-library filename is retained for the generated FFI loader. Repackaging preserves program binary contents and sets the g3 maintainer, homepage and package version explicitly.

Architectures are `amd64` / x86_64 and `arm64` / aarch64. The validation workflow installs each native package in an isolated Ubuntu 22.04 container, checks the executable version, and starts its GUI in a virtual display. Customer hosts and the runner host package database are not used for installation tests.

## Updates and disclosure

These are FullClients. macOS uses the platform-specific feed at `/client/platform/<kind>/update.json` and the existing verified DMG installer. Linux directs users to the platform download page. A source/build provenance record accompanies every package. Keep customer enrollment tokens, credentials and private signing keys out of the source, artifacts and release manifests.

## Native-library preserving UI rebuild and session acceptance

`g3-linux-ui.yml` rebuilds Flutter/package layers using the verified native library from run 39380639746. It verifies the exact package digest and rejects changes to native source/build inputs before reusing that library. The source record includes the native source separately from the current UI source.

`g3-linux-session.yml` accepts a successful package-validation run as input. Two disposable containers obtain distinct identities, use a random masked password, and establish a real remote session. The viewer must receive two changed target desktop colors, each covering more than 12% of the viewport. Matching package SHA-256, architecture, observed fractions and final result are recorded; no credentials or raw UI screenshots are published. Container cleanup runs even on failure.

The g3.17 correction catches failures of the optional Linux screen-saver/keep-awake integration; a desktop without org.freedesktop.ScreenSaver must not lose its session. Installation/GUI smoke checks alone did not detect that issue, so g3.16 preview downloads were held pending the real-session retest. Promotion must match both package validation and successful session evidence to the exact package SHA-256.
