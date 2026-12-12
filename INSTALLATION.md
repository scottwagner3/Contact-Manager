# Contact Manager development installation

Use synthetic contacts with these development builds. Download the artifact matching your system from the **Artifacts** section of the GitHub Actions run linked in the Milestone 8B pull request. A GitHub sign-in may be required. Unzip the artifact before opening the installer. It includes the installer, SHA-256 manifest, software bill of materials, build information, test report and third-party notices.

| Artifact | Development target | Installer |
| --- | --- | --- |
| `contact-manager-development-windows-x64` | Windows 11 x64 | `…-windows-x64-setup.exe` |
| `contact-manager-development-macos-intel` | macOS 15 or later on an Intel Mac | `…-macos-intel.pkg` |
| `contact-manager-development-macos-arm64` | macOS 15 or later on a Mac with Apple silicon | `…-macos-arm64.pkg` |

Check **About This Mac** for **Processor** (Intel) or **Chip** (Apple silicon). The architecture-specific packages support native execution. You need a system browser. The installer supplies Python, the compiled frontend and the required native dependencies. Installation and regular workspace actions can run offline after downloading and extracting the artifact.

## Verify and install

Use the artifact from the expected commit and Actions run. Compare the installer digest against its line in `SHA256SUMS`. A matching digest verifies the downloaded bytes against this manifest. Production publisher verification requires a separate trusted signature.

- On Windows PowerShell, run `Get-FileHash -Algorithm SHA256 .\<installer-name>.exe` from the extracted folder.
- On macOS Terminal, run `shasum -a 256 <installer-name>.pkg` from the extracted folder. The application itself uses a graphical launcher.

**Windows.** Open the unsigned Setup program. Windows may show SmartScreen or an unknown publisher prompt. Continue only after verifying the artifact and only if local policy allows unsigned development installers. Setup installs for the current user in `%LOCALAPPDATA%\Programs\Contact Manager` and registers Start menu and uninstall entries. Open **Contact Manager** from Start. Windows x64 is the supported development target.

**macOS.** Open the unsigned PKG in Installer. It places **Contact Manager.app** in **Applications**. Installation into Applications may require an administrator. The bundled app has an ad-hoc signature for native loading, and the package has no Developer ID or notarization. If macOS blocks the PKG, use the per-item **Open Anyway** option in **System Settings → Privacy & Security** when local policy permits it and the digest matches. Leave Gatekeeper enabled. Open **Contact Manager** from Applications. If a managed device prevents the exception, use a test device authorized for development artifacts.

## First launch, credentials and recovery

1. Open **Contact Manager** and choose **Create encrypted vault**. The launcher generates a 256-bit recovery code. Store it in a protected location separate from the vault, then re-enter it in the confirmation dialog.
2. Allow Windows Credential Manager or macOS Keychain to save the verified key when prompted by the OS. The app opens its workspace in your default browser. If the credential store is unavailable, keep the saved code and use **Unlock with recovery code** on the next launch.
3. The desktop window controls the local service. **Open workspace in browser** reopens it. **Restart workspace** finishes active requests and starts a new private browser session. Save or discard browser drafts before restarting or quitting. **Quit Contact Manager** stops the service. Closing only the browser keeps the launcher available.
4. To recover access, open **Unlock with recovery code** and enter the saved code. The existing encrypted catalog must verify before you can save a replacement OS credential. On macOS, a new development build may prompt for Keychain access again. Grant access only to the verified development application you started.
5. If the catalog is damaged, use **Recover a verified original** with the saved code. Select an encrypted archive and save the verified plaintext vCard to a private location. This restores the exact original file. Working edits and history require the encrypted catalog. Preserve the damaged vault separately before setting up a fresh one.

The browser connects only to the same computer, using a per-launch private address. Keep that address private. The app does not connect to contact-provider accounts, poll for updates or send telemetry.

## Data locations, upgrades and removal

| System | Encrypted vault |
| --- | --- |
| Windows | `%LOCALAPPDATA%\Contact Manager\Vault` |
| macOS | `~/Library/Application Support/Contact Manager/Vault` |

Keep the vault separate from the installed program directory. Quit the launcher before copying the complete encrypted vault, or before installing another build. If you used the development CLI, copy the entire closed vault into the matching default **Vault** directory on the same machine, leaving the existing copy in place. Do this before initializing a new desktop vault. Use the saved recovery code to verify the copied vault and enroll the key for the new path. Keep both the recovery code and your verified backup until you have checked the migrated working sessions.

Reinstalling or upgrading replaces the app files. Windows removal through **Settings → Apps → Installed apps** removes the application and its shortcuts. On macOS, quit the app and move **Contact Manager.app** from Applications to the Trash. These steps retain the encrypted vault and the OS credential. Remove working sessions or detached originals explicitly through the workspace storage controls when you intend to delete them. Exported vCards and spreadsheets remain in the locations you chose.

## Build and verification scope

The foundation workflow hashes and verifies the patched native sources, builds the web assets, freezes the app and runs the existing tests. The three native package jobs verify a clean install, launcher initialization, native encryption, credential enrollment and recovery, synthetic import, editing, independently verified export, restart, reinstall and program removal. The smoke report accompanies each artifact. OS trust prompts, interactive vault setup, disconnected real-device checks, actual Excel/provider interoperability and production release approval are manual gates. [Release checklist](RELEASE_READINESS.md)

Windows trusted distribution needs an approved Authenticode publisher, signing certificate or supported public-trust signing service, protected signing access and trusted timestamping. macOS trusted distribution needs Developer ID Application and Installer identities, protected signing and notarization credentials, signing of nested code with the necessary hardened runtime configuration, Apple notarization and stapling, and clean Gatekeeper checks on both architectures. The development pipeline creates no accounts or signing credentials and publishes no production release. [Signing prerequisites](RELEASE_READINESS.md#production-signing-prerequisites)
