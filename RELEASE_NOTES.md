# ColliderTalk Independent release notes

Pending independent Windows release.

- Independent TeamTalk transport, including Opus, Speex and VP8.
- Portable platform services and a versioned native transport interface with a host-tested Android-facing JNI bridge.
- Discord-inspired layout and Prismatoid screen reader notifications.
- A single screen-sharing dialog with entire-desktop audio, single-application audio, screen-only mode and screen reader exclusion selected by default.
- Saved servers choose BearWare.dk WebLogin in the add or edit dialog, with one Connect action and keyboard-accessible account management.
- Classic Inno Setup with dynamic Windows theme, all original sound schemes installed by default, and optional desktop and Quick Launch shortcuts.
- Windows Media Foundation for MP4 recording, camera integration, media streaming and bot audio, with separate FFmpeg compatibility decoding for additional media formats including HEVC Main 10 and advanced H.264 profiles. Setup detects a compatible existing FFmpeg or downloads and verifies the [upstream Gyan build](https://github.com/GyanD/codexffmpeg/releases/tag/9.1) separately.
- Accessible explanations of server command and file transfer errors, including channel disk quota limits.
- Third-party license notices and pinned corresponding-source downloads.

## Corresponding sources

Download the installer and checksum from the [matching GitHub release](https://github.com/TechnoColliderCode/ColliderTalk/releases).

- Installer `ColliderTalk-Independent-Setup.exe`
- GitHub-generated Source code (zip) or Source code (tar.gz) for the tagged application repository
- Third-party corresponding-source archive `ColliderTalk-Independent-Sources.zip` when provided with the approved release
- [Direct upstream source downloads](https://github.com/TechnoColliderCode/ColliderTalk/blob/main/installer/SOURCE_DOWNLOADS.md)
- [Source verification and rebuild instructions](https://github.com/TechnoColliderCode/ColliderTalk/blob/main/installer/SOURCES.md)

The independent installer is awaiting publication approval and the application license decision. GitHub generates the application source archives automatically. A separate third-party bundle can be prepared once for an approved release when needed for complete corresponding-source access.

Once the release tag is selected, generate its release notes with direct, version-specific asset links using `python installer/release_notes.py <tag>`. Add `--source-archive` when attaching the dependency ZIP and checksum. Provide equivalent access to the exact corresponding dependency sources, any required build scripts and checksums alongside the installer. When using the separate third-party ZIP, attach it and its checksum to the release.
