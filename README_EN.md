# BAML v1.5.0 | Blue Archive Mod Launcher

Windows 10/11 x64 · English and Simplified Chinese · Preset deployment for the Japanese PC client 1.75.0

BAML manages a local collection of mods and saves your selections as presets. This release can temporarily deploy the verified portrait and Memorial Lobby bundles for **Mika (CH0069)** and **Kisaki (CH0139)**.

**Already set up?** Open `BAML.exe`, choose **Mod library**, check the characters you want, then click **Launch with preset** in the lower right. Check the character list and game folder in the confirmation dialog before you proceed.

> **Shared installation warning**  
> Preset launch temporarily changes files in the game installation. Other launchers can see those changes. Use it only where modifications are permitted. Online use may put your account at risk. Avoid updates, other launchers and other resource tools until restoration finishes.

## What the ZIP includes

The archive contains the Windows application, its runtime dependencies, text documentation and a SHA-256 file list. You do not need to install Python or the Unity Editor to run this build.

The ZIP excludes game files, mods, converted bundles, backups, user settings, session records, logs and screenshots. A fresh installation can manage a library. **To launch with mods, you also need matching original mod packages and the verified PC conversions for this release.** A package name alone does not establish compatibility.

## First launch

1. Extract the entire ZIP to a writable local folder outside the game installation. Keep `_internal` and `BAML-PC` beside `BAML.exe`. Launch `BAML.exe` and check that the top left shows **v1.5.0**.
2. If the interface opens in Chinese, select **English** under **界面语言** (Interface language), then click **保存设置** (Save settings).
3. For **Game installation folder**, select the folder containing both `BlueArchive.exe` and `BlueArchive_Data`.
4. For **Official launcher path**, select `BlueArchive_JP_Gamelauncher.exe` for that installation. Leave launch arguments blank unless you need them. Never enter passwords or tokens.
5. Click **Save settings**. Verify the data folder shown in the window before importing anything.

BAML looks for `BAML-Data` beside the application folder. For example, if you open `E:\BAML\BAML-1.5.0-win-x64-Clean\BAML.exe`, the data folder is `E:\BAML\BAML-Data`. If your library appears empty after an upgrade, check for an extra folder created during extraction.

## Run a preset

1. Close the game and the official launcher, including its tray icon. Leave BAML open.
2. Open **Mod library**. Use **Import folder** or **Import ZIP** for trusted packages. New imports start disabled. Choose a preset and tick the boxes in the **Enabled** column. Highlighting a row only selects it for editing.
3. Check the enabled count and use **Verify all**. Resolve missing files, conflicts and dependency warnings. Disable unsupported packages before launching.
4. Click **Launch with preset**. Confirm that the dialog lists exactly the intended characters. If it shows **Stock (neither selected)**, both characters will use stock assets, even if the preset is named after a character.
5. After BAML verifies the files and creates backups, click the start button in the official launcher within five minutes. To stop waiting, choose **Cancel and restore** and exit the launcher.
6. Keep BAML open while playing. Check the portrait or Memorial Lobby in the client to verify the appearance. Detecting a running process does not confirm what the game displayed.
7. Exit the game. Allow at least five seconds for the exit check, then wait for **Game closed. Stock assets restored. Preset retained.** Close the launcher from the tray if prompted.

On normal completion, BAML restores **both** characters to stock, including any Mika changes applied manually before the session. Your preset stays saved. If the launch request itself fails, BAML attempts to restore the state from before deployment.

## Which button should I use?

| Control | Effect |
| --- | --- |
| Launch with preset | Temporarily deploys the selected supported mods and restores stock assets on exit. |
| Normal launch | Opens the launcher using the files already on disk. It does not apply the preset. |
| Check original & start | Checks the four managed Mika files and asks before restoring them. It does not verify Kisaki or the whole installation. |
| Convert for PC | Writes a separate export to `PCExports`. It does not populate the automatic deployment cache. |
| Recover session | Restores the eight managed files after an interrupted session. It does not start the game. |

## Recovery and troubleshooting

- **Interrupted session.** If the original BAML session is still running, let it finish. After a crash or power loss, close the game and launcher, reopen BAML with the same data folder and choose **Recover session**. Keep `AutoBackup\pending.json` until BAML clears it. Older launchers do not enforce this recovery check.
- **Unsupported package or missing conversion.** Check the source package and the matching files in `BAML-Data\AutoAssets\JP-1.75.0`. Importing a ZIP or renaming a file cannot supply a missing conversion.
- **Version, catalog or backup mismatch.** Stop deployment and preserve the backups. Verify the installation path. After a game update, use the official repair option if needed and wait for compatible resources. Do not copy older bundles over updated files.
- **Still waiting after exit.** Close other game instances and the launcher, including its tray icon. The monitor uses process names and cannot distinguish multiple installations with the same executable name.

Keep `Config`, `mods`, `AutoAssets`, `MikaBackup` and `AutoBackup` together under `BAML-Data`. Back up that folder only after restoration completes. Keep personal data separate from any ZIP you share.

## Checking the release

`SHA256SUMS.txt` lists the SHA-256 digest for each packaged file except the list itself. To check an extracted file, open PowerShell in the application folder and run `Get-FileHash .\BAML.exe -Algorithm SHA256`. Compare the output with the line for `BAML.exe`.

For the Chinese quick guide, open `00-使用说明.txt`.

## Disclaimer

- BAML is an independent, unofficial fan project. It is not affiliated with, endorsed by, sponsored by, or authorized by the developers, publishers, or other rights holders of Blue Archive.
- Blue Archive and all related names, characters, images, audio, and other game content are the property of their respective rights holders. This repository does not contain the game, game resources, or copyrighted mod files.
- Use BAML in compliance with the game's terms of service and applicable laws. Modifying the client may violate the terms of service and may lead to account warnings, bans, or other penalties; you assume all risks of using it.
- Third-party mods are provided by their respective authors. BAML is not responsible for their content, legality, safety, compatibility, or availability. Only use mods that you are entitled to use and follow their licenses.
- BAML is provided "as is", without warranty of any kind, express or implied. To the maximum extent permitted by law, the authors are not liable for any account penalties, data loss, corrupted game files, save issues, or other direct or indirect damages arising from the use of or inability to use BAML.
- Back up your game installation, saves, and BAML-Data before use, and read the instructions.

## License

This project is licensed under the [GNU General Public License v3.0](LICENSE).
