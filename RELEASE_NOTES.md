# ColliderTalk Independent release notes

Pending independent Windows release.

- Independent TeamTalk transport, including Opus, Speex and VP8.
- Discord-inspired layout and Prismatoid screen reader notifications.
- Saved servers choose BearWare.dk WebLogin in the add or edit dialog, with one Connect action and keyboard-accessible account management.
- Classic Inno Setup with dynamic Windows theme, all original sound schemes installed by default, and optional desktop and Quick Launch shortcuts.
- Windows Media Foundation for MP4 recording, camera integration, media streaming and bot audio, with separate FFmpeg compatibility decoding for additional media formats including HEVC Main 10 and advanced H.264 profiles. Setup detects a compatible existing FFmpeg or downloads and verifies the [upstream Gyan build](https://github.com/GyanD/codexffmpeg/releases/tag/9.1) separately.
- Accessible explanations of server command and file transfer errors, including channel disk quota limits.
- Third-party license notices and source archives.

## Corresponding sources

Download the installer, its source archive and their SHA-256 files together from the [matching GitHub release](https://github.com/TechnoColliderCode/ColliderTalk/releases).

- Installer `ColliderTalk-Independent-Setup.exe`
- Corresponding sources `ColliderTalk-Independent-Sources.zip`
- [Direct upstream source downloads](https://github.com/TechnoColliderCode/ColliderTalk/blob/main/installer/SOURCE_DOWNLOADS.md)
- [Source verification and rebuild instructions](https://github.com/TechnoColliderCode/ColliderTalk/blob/main/installer/SOURCES.md)

The independent installer is awaiting publication approval and the application license decision. The ZIP will be attached to the same release as the approved installer.

Once the release tag is selected, generate its release notes with direct, version-specific asset links using `python installer/release_notes.py <tag>`. Attach both artifacts and both checksums before publishing those notes.
