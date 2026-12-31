# ColliderTalk
A TeamTalk5 client inspired by Discord and Google Meet's interface, while keeping things easy to use.

For the separate SDK-free test build, see [Windows preview](#windows-preview-without-the-bearware-client-sdk).

## Platform development

The shared Rust transport now has a versioned native interface and an Android-facing JNI bridge. macOS and Linux can reuse the desktop Qt UI through platform services. See [multi-platform architecture and feature parity](ports/README.md), with developer setup for each target. Windows remains the verified client; the other ports need native host/device and screen-reader testing.

## Corresponding source downloads

For each approved independent installer version, GitHub supplies ZIP and tar.gz archives of the tagged repository. Obtain the matching third-party corresponding sources and installer checksum from the [GitHub releases page](https://github.com/TechnoColliderCode/ColliderTalk/releases). The release notes identify the exact installer, tagged application source and third-party source downloads. The current independent build is a local evaluation build.

The [upstream source download index](installer/SOURCE_DOWNLOADS.md) provides direct links to all pinned source archives. See the [source build instructions](installer/SOURCES.md) for verification and rebuilding.

The independent Windows build uses Windows Media Foundation for recording, the Qt camera backend, local media decoding and bot playback. Windows N editions require the Media Feature Pack. Compatibility decoders remain for files that the installed Windows codecs cannot handle, including some HEVC and high-bit-depth H.264 material. See the [distribution review](installer/DISTRIBUTION.md) for the remaining codec licensing questions.

## Install or upgrade on Windows

Run `ColliderTalk-Setup.exe` from a trusted build. Close ColliderTalk before upgrading. Setup installs for the current user under `%LOCALAPPDATA%\Programs\ColliderTalk` by default. Keep the launcher and its `_internal` folder together.

If you used the old single-file installer, choose the default folder to replace the old launcher in place. Setup removes shortcuts made by the old script when their target and description match. Choose **Create a desktop icon** if you want a desktop shortcut. The Start menu folder includes an uninstall shortcut.

To remove the program, open **Settings > Apps > Installed apps**, find **ColliderTalk** and choose **Uninstall**. Personal files in `%APPDATA%\ColliderTalk` stay on your computer. That folder can include saved servers, credentials, messages and recordings. Keep it private and back it up before deleting anything.

## Connect and navigate

The server view has a channel sidebar on the left, a voice grid and call controls in the middle, and chat and files on the right. Screen sharing appears above the voice grid.

Choose **Add Server** on the home page, enter the host, ports and login details from your server administrator, then save and choose **Connect**.

| Default keys | Action |
| --- | --- |
| Ctrl+L | Focus the tree of channels and people. |
| Up and Down | Move between visible channels and people in the tree. |
| Right and Left | Expand or collapse a channel. |
| Enter | Join the selected channel or open a direct message with a person. |
| Shift+F10 or Menu | Open actions for the selected channel or person. |
| Tab and Shift+Tab | Move between controls, including each person in the voice grid before chat. |
| Arrow keys in the grid | Move to the neighboring person in that direction. |
| Enter, Space or Shift+F10 in the grid | Open actions for the focused person. |
| Ctrl+H | Show and focus chat history on the server page. |
| Ctrl+M | Toggle microphone transmission. |
| Ctrl+Shift+M | Toggle local playback mute. |

In chat history, Left and Right move by character, Ctrl+Left and Ctrl+Right move by word, and Up and Down move by displayed line. Use Ctrl+Home or Ctrl+End for the beginning or end. Hold Shift to select text and press Ctrl+C to copy. Incoming messages preserve your reading position while history has focus.

Change the shortcuts in **Settings > Shortcuts**. If an existing shortcut already uses Ctrl+H, assign a free key to **Focus Chat History**.

## Run the regular client from source

Use Windows and a Python installation matching the architecture of your TeamTalk SDK. Place the compatible, licensed `TeamTalk5.dll` in `backend` beside `TeamTalk5.py`. The SDK library and license key are not in Git. Use a registration issued to you for this project. Set both `TT_REG_NAME` and `TT_REG_KEY` before launching, or store the registration name and key on separate lines in `%APPDATA%\ColliderTalk\bearware.key` (UTF-8 plain text). Keep that file private. A complete environment pair takes precedence. Restart after changes and check **Settings > About** for the SDK version and registration result. The app does not display the credentials. Without a valid registration, the SDK can display trial warnings. See [BearWare licensing page](https://bearware.dk/?page_id=316).

[Prismatoid](https://pypi.org/project/prismatoid/0.18.4/) provides NVDA speech and braille notifications. No manual DLL copy is needed. With NVDA unavailable the app uses Qt accessibility announcements where supported. The app never selects a general speech synthesizer for notifications. Keyboard navigation and chat history remain native Qt controls.

To check accessibility, turn on text-to-speech events, verify one announcement per test message in speech and braille, and restart NVDA while ColliderTalk stays open. Tab through participants inside the voice channel before the chat panel. In chat history, use Up and Down to read earlier lines and Left and Right to review individual characters. Check that arriving messages leave the reading position alone.

Run these commands in PowerShell from the repository root.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python main.py
```

The entry point is `main.py`. The Qt screens, keyboard handling and speech helpers live in `ui`. The TeamTalk bindings, client, storage, audio and media services live in `backend`.

## Windows preview without the BearWare client SDK

Use **ColliderTalk-Independent-Setup.exe** for the preview. It installs alongside the regular app with its own Start menu entry, uninstaller and settings in `%APPDATA%\ColliderTalk-Independent`. It starts with an empty server list. The preview excludes the vendor DLL and Python bindings. The regular installer and `main.py` still require them.

The preview uses the same three-column view, keyboard shortcuts, voice grid and chat history. Use a private test server and disposable account. Plaintext connections expose credentials and messages on the network. With auto-join enabled, leaving Channel blank joins the root room. The microphone starts off each time you join a room or reconnect. For voice tests use headphones and an Opus room with a 10, 20, 40 or 60 ms frame size. Multi-frame Opus, Speex and Speex VBR are experimental. Only independent peers have been tested with those packet formats. Mono and stereo rooms are supported at 8, 12, 16, 24 and 48 kHz. Capture uses a 48 kHz device and sends the same microphone signal to both channels in stereo rooms.

In Sound settings, you can enable echo cancellation, automatic gain control and denoising. These have been tested with synthetic audio only. Use headphones until you have checked echo cancellation on your own setup.

**Use the channel's automatic gain target when available** is off by default. It requires local automatic gain control. If you opt in, SpeexDSP uses the channel target with an 18 dB gain cap. A target change while transmitting mutes your microphone. Unmute when ready. Leaving the channel restores the local target. An authorized administrator can set or clear the target in **Channel Properties > Channel modes and limits**.

The preview keeps completed chat and the current draft during automatic reconnection. Direct messages open without moving keyboard focus. Saved private history is local, in plain text, scoped to the server and the two account names. Anonymous conversations and messages between connections using the same account stay in memory only. Earlier files identified only by numeric user ID are left untouched and are no longer loaded by the preview.

**Servers and DMs stay visible during a call.** Switch views without leaving the channel. Use the current server button between them to return to the channel list. The microphone, camera and shared screen can remain live while browsing. Check the button's accessible name for their state. Choosing a different server asks before leaving the call.

Each connected client has its own direct-message window and participant controls, even when several clients use the same account. Client IDs distinguish identical nicknames. Use **Previous conversations** to read saved histories from earlier connections, including older account-wide history. Kick and move actions target the selected client. IP-based bans may affect other clients sharing the same IP address.

**New media controls are experimental.** The Camera button uses the chosen Qt camera. Share Screen opens one confirmation dialog before broadcasting the primary screen. Choose **Entire desktop audio**, **Single application audio**, or **Screen only, no audio**. Entire desktop audio is preselected by default, with **Exclude screen reader output** checked. Single-application selection restricts the audio source while the primary screen is still shared. Use **Preselect desktop audio in the screen sharing dialog** in Sound Settings to start with screen-only mode instead. Entire desktop audio can send calls, notifications and speech; exclusion filters one detected screen reader process tree and cannot cover speech from other processes. If Windows cannot apply the filter, audio stops. The Files panel's Stream Media button sends a local audio or video file separately from voice. Muting the microphone does not stop a file stream. Use Stop Stream to end it. The microphone and screen audio have separate controls. Use **Stop shared audio** to keep sharing the screen silently. Stop shared audio before streaming a file.

### Sign in with BearWare.dk

The server administrator must enable WebLogin and allow your account. Check the server address and use TLS when the server supports it.

- To remember your identity across restarts, open **Settings**, choose **BearWare.dk** and press **Sign in and remember this account**. Enter your BearWare.dk username and password. Tab moves between fields and buttons, and Escape cancels. Successful validation saves the username and token with Windows Data Protection for your Windows user. Other programs running as that user may also be able to decrypt them. Use a private Windows profile.
- Choose **Add Server**, enter the details manually and check **Use BearWare.dk WebLogin**. The standard username and password fields are replaced with account information and a button to manage the remembered account. Save and connect normally.
- For an existing server, choose **Edit** on its card or press **F2** in Saved Servers to change the login method. If no BearWare.dk account is remembered, the ordinary Connect action prompts for a one-time sign-in. Imported entries with the username `bearware` or an address ending in `@bearware.dk` also use WebLogin.
- **Sign out and forget this account** removes the local record and disconnects a session using a remembered login. This does not revoke credentials on BearWare's website. Replacing a saved account affects future connections. If the provider rejects the saved token with HTTP 401 during authorization, sign in again. Network failures leave the saved account intact.

ColliderTalk sends the account password to BearWare.dk over HTTPS. BearWare's API uses a query string, which the provider may log. The TeamTalk server receives the authorized username with an empty password. HTTPS for sign-in does not encrypt an otherwise unencrypted TeamTalk connection. Each reconnect requires a new server challenge. A server without a WebLogin token fails before server authorization. Background monitors and the media bot need separate server accounts.

This preview has passed simulated sign-in tests. A real BearWare.dk account on a WebLogin-enabled server still needs testing.

For a login rehearsal, check [BearWare's official directory](https://www.bearware.dk/teamtalk/tt5servers.php?client=ColliderTalk&version=1.2.0&dllversion=independent&os=Windows&official=1&unofficial=0). At the time of the check it listed **TeamTalk 5 Pro Official Server (EU) - Encrypted** at `tt5eu.bearware.dk`, with **10443** for both TCP and UDP and the WebLogin marker. Choose both **Use encrypted TeamTalk connection (TLS)** and **Use BearWare.dk WebLogin**. Keep the microphone muted. Stop if certificate verification fails. The listing does not establish current availability. A successful public login still leaves the radio server's permissions and audio to check privately before a show.

### Signed screen images and pointing

Use the updated ColliderTalk independent preview at both ends. A screen share starts as **Unsigned screen**. Signing covers the viewer selected for the 60-second pointing grant. Other participants continue to see the ordinary unsigned share. Signatures do not hide the screen from them. Windows clicks and typing remain disabled.

1. The viewer opens **Send pointer**. The sharer opens **Allow pointing** and chooses the viewer by name and ID. Both people have a read-only public code they can read with the arrow keys.
2. Verify both complete codes through a trusted route, for example in person. Each person enters the other person's 32 hexadecimal characters. Spaces and capitalization do not matter. A code delivered solely by an untrusted server cannot establish the person's identity. All pointing messages travel through TeamTalk.
3. The sharer tabs to **Allow pointing** and presses Space. Escape cancels. Once the invitation arrives and the code matches, the viewer can choose **Verify screen without pointing**. This checks the screen without sending a marker. The underlying permission still allows pointing. To mark a location, choose horizontal and vertical percentages and press **Send pointer**. The viewer receives a signed confirmation.
4. To end the 60-second grant early, choose **Revoke pointing** or press **Ctrl+Shift+F12** while ColliderTalk has focus, including in chat or a ColliderTalk dialog. The sharer stops accepting markers immediately. Updated viewers also stop sending signed points when the end notice arrives. If the notice cannot reach the viewer, the grant still expires locally.

Look for **Verified screen**. If the image is incomplete, stale or fails verification, the viewer hides it and blocks pointing. A signed session ends with the grant. To continue viewing, request another grant or deliberately choose **View unsigned** and confirm. That choice only affects the local viewer.

This needs both desktop input and private custom messages. If either is unavailable, signed pointing fails. Earlier previews cannot verify the updated protocol. The optional unverified checkboxes skip identity checks for markers. Leave both unchecked for signed pointing.

Encrypted voice has only passed a synthetic TLS and UDP test. An encrypted TeamTalk Pro server and a separate reference client are still needed. The preview keeps voice disabled when the server supplies no usable channel key. Do not turn off encryption to work around a failed connection.

The Files tab handles one transfer at a time and shows progress. Press Space on **Cancel transfer** to stop it. Choose a new filename for downloads. The preview leaves existing files untouched. If an immediate upload retry fails with error 3009, wait for the server to close the cancelled transfer, then select **Retry upload** and choose the file again. The preview never retries automatically. Server quotas still apply. If a selected device disappears, choose a replacement in Sound settings. A stopped microphone stays muted until you unmute. Physical devices and live NVDA speech still need testing. See the [compatibility report and test instructions](native/collider_transport/README.md).

### Manage a test server in the independent preview

Open **Server Settings** from the server header. Administrators can use all sections. Accounts with delegated rights see **Server Properties**, **Banned Users**, or both. Use Tab between controls and Space to toggle the focused permission or log event.

- **Server Properties** includes the multiline message of the day, login limits, timeout, outgoing bandwidth limits, automatic saving and server log events. Only edited settings are submitted. Wait for the server response. Use **Save Configuration** as an administrator to persist changes when automatic saving is off.
- **User Accounts** has an **Edit Account** button. Check **Permissions and limits** before creating a user. Default accounts start with no rights selected. Grant voice and messaging rights explicitly as needed. Editing replaces the account settings, so re-enter the current password or set a new one. The preview discards passwords from account listings.
- **Online Users** provides participant actions for users outside your current room. Use the participant menu to grant or remove operator status. If you have an operator password, open your own participant menu in the channel.
- The participant menu offers separate **Mute Voice** and **Mute Media File** controls. Each applies to the selected connected client, even when multiple clients share an account. Local mutes are kept for the lifetime of that connection.
- Voice volume, media volume, stereo balance and **Subscriptions** also belong to an individual connected client. Subscription changes are confirmed by the server and account-wide saved subscription preferences are no longer applied to independent connections.
- Use **Create Channel** in the channel header to choose a parent and audio codec. The channel context menu uses the default Opus settings for quick creation. Changing rooms mutes your microphone.
- In **Channel Properties > Channel modes and limits**, choose a preset, disable voice or select **Customize audio codec**. Opus lets you set rate, channels, bitrate, error correction, frame duration and transmit interval. Speex and Speex VBR offer bandwidth, quality and packet duration. The server may reject changes in occupied channels or settings outside your account limits.
- **Add Server Ban** and **Add Channel Ban** accept an offline username or an exact IP address. Check the scope in the confirmation before proceeding. A shared IP address may affect more than one person.

### Test the independent media bot

In **Settings > Media Bot**, add a separate test account, select its saved server and connect. A blank channel joins the root. Choose **Play local audio** and select a file. The bot transmits over its own voice session. Muting your own microphone does not silence the bot. Use the bot's volume, Pause or Stop playback controls. Disconnecting the bot stops playback.

Room members can send `help`, `status` or `t` for playback position. For remote control, list exact TeamTalk account names in **Bot Admins**, separated by commas. From the same room, admins can send `pause`, `resume`, `x` (toggle pause), `stop` or `s`. Try `j 60` to jump to a minute, `ff 10` or `rw 10` to seek, `e 1.25` for playback speed, and `v 25` for volume. Remote changes cannot raise volume above the local setting. A blank list keeps control local. Remote file paths, online sources, downloads and the regular client's other bot commands are unavailable. The separate bot still declines encrypted connections.

### Build the preview

To build the preview, install 64-bit CPython 3.14, uv, Git for Windows, WinLibs MinGW-w64 UCRT POSIX GCC 15.1.0 r2 in `C:\mingw64`, 64-bit Rust MSVC, Visual Studio 2022 C++ build tools, CMake 3.24 or later and Inno Setup 6. The build verifies a pinned SpeexDSP 1.2.1 source archive from Xiph. For an offline build with dependencies cached, place the archive at `build/speexdsp-1.2.1.tar.gz`. Run the following commands from the project root. Use a short build path without spaces. Preparation downloads the verified source set and builds restricted shared FFmpeg, libvpx, zlib and PyAV in a dedicated environment. Use a clean build directory for changed codec pins. Setup detects an existing compatible FFmpeg on PATH or in a WinGet or previous separate installation. If needed it obtains the [Gyan FFmpeg 9.1 full build](https://github.com/GyanD/codexffmpeg/releases/tag/9.1) directly from upstream and verifies its pinned SHA-256 before installing separately. FFmpeg remains available after ColliderTalk is uninstalled. The external provider supports advanced local file decoding, bot processing and recording. See [distribution review](installer/DISTRIBUTION.md) for patent coverage still requiring confirmation.

```powershell
.\prepare_independent.ps1
.\build\independent-env\Scripts\Activate.ps1
.\build_independent.ps1
.\tests\smoke_independent.ps1
```

The build writes `dist_installer\ColliderTalk-Independent-Setup.exe` and an adjacent SHA-256 checksum. To run from source after building the native transport, use `python independent.py`.

The installer uses the classic Inno wizard with light or dark mode selected by Windows. The wizard shows a welcome page, installation information, destination folder, Start menu folder, additional shortcuts, ready-to-install summary, progress and completion. The standard installation includes all 19 original notification sounds and both bundled sound schemes, accessibility features and license notices. Choose the desktop and legacy Quick Launch shortcuts on Additional Tasks. Josepher confirmed that the recordings can be used for distribution. Import personal sound schemes in Settings. Launch and notice viewing are optional at the end.

Find **Third-party notices** in the Start menu or **Settings > About**. Local builds verify the pinned third-party inputs and include the dependency notices. Generate a matching third-party source ZIP only when preparing release sources by running `.\build_independent.ps1 -SourceArchive` or `python installer/source_bundle.py --bundle` after generating the matching binary inventory. GitHub supplies application source archives automatically. See [dependency notices](installer/THIRD_PARTY.md) and [source build instructions](installer/SOURCES.md). Run `python installer/source_bundle.py` to verify cached sources, and `python installer/verify_media.py` for the frozen libraries. Keep matching source and installer files together. Public release remains blocked pending publisher review, including the application license and runtime redistribution terms.

The inventory names distributions that own files used by PyInstaller. Multiple PySide6 wheels can own the same package initializer. Check the native file list for actual Qt modules and plugins. The tested preview includes Qt Core, Gui, Multimedia, MultimediaWidgets, Network, OpenGL, Svg and Widgets. It contains neither the WebEngine nor the PDF library.

Run `tests\smoke_independent.ps1` for the frozen startup and license checks. With PowerShell 7 and Inno Setup, `tests\check_independent_payload.ps1` compiles a separate test wrapper using the installer's file and task rules, installs to a unique folder under `build` and compares every file and selected shortcut target. Pass `-SourceArchive` to verify a generated matching third-party archive as well. The test shortcuts are redirected to the build folder. It leaves the test copy there without changing production shortcuts, registry or uninstaller.

## Test accessibility

Run `python tests/run_independent.py` with the Python dependencies installed. The keyboard tests use a simulated server and Qt's accessibility interface without loading the TeamTalk client DLL. The optional interoperability tests use a real local server as described in the compatibility report.

For a manual NVDA check, join a channel with two people. Press Ctrl+L, expand the channel, and check that Down announces each person. Tab through the server header and into the Voice Channel Grid. Verify each tile is announced within the group, arrow keys move between tiles, and Tab from the last tile reaches the microphone before chat. Press Ctrl+H with several messages present. Check character and line reading, select some text, and have someone send a message. Verify that NVDA continues reading at the same position and that Ctrl+C copies the selection.

## Build the Windows installer

Install Inno Setup 6 and use the activated environment above.

```powershell
python -m pip install "pyinstaller>=6.3"
.\build_installer.ps1
```

Use `-TeamTalkDll` to specify a different SDK DLL path or `-Iscc` for a custom Inno Setup compiler path. PyInstaller builds the application folder in `dist\ColliderTalk`. Inno Setup compiles `installer\ColliderTalk.iss` into `dist_installer\ColliderTalk-Setup.exe` and the build script writes an adjacent SHA-256 checksum. The installed folder still includes Python, Qt, TeamTalk, media tools and sound assets, so the launcher's size alone does not represent disk usage.

## Before distributing a build

PySide6 is Qt for Python. Depending on the modules and license chosen, an application can use LGPLv3-covered libraries without adopting the GPL for its own code. Review the actual packaged modules and plugins for GPL-only components. For LGPL distribution, include the applicable notices and license texts, provide corresponding library source or a compliant offer, and allow users to replace and debug modified libraries. Separate DLLs help with replacement. The build script does not complete these obligations for you.

See [Qt for Python licenses](https://doc.qt.io/qtforpython-6/licenses.html) and [Qt's LGPL obligations](https://www.qt.io/development/open-source-lgpl-obligations). Check the BearWare SDK agreement, FFmpeg build, Prismatoid, sound assets and other dependencies separately. The project maintainers still need to specify a license for ColliderTalk itself.
