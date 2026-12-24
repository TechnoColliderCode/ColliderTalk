# ColliderTalk multi-platform development

Use one repository and one transport implementation. Keep the existing Windows installer and desktop entry point while Josepher develops the other targets. Each target must meet the same user-facing feature and accessibility requirements before being called complete.

## Project structure

| Path | Responsibility |
| --- | --- |
| native/collider_transport | Shared Rust TeamTalk protocol, file transfer, TLS, Opus/Speex and UDP media transport. Versioned C ABI for any frontend. |
| native/audio_processing | Shared SpeexDSP speech preprocessing and echo cancellation. |
| native/android_bridge | JNI adapter exposing the same C ABI to Java or Kotlin Android code. Tested on a desktop JVM. |
| backend/independent_session.py | Qt-free Python adapter for command IDs, roster and channel state, account and transfer bookkeeping. Useful as a reference for other frontends. |
| backend/independent_client.py, independent_audio.py, independent_media.py, independent_desktop.py | Shared desktop session orchestration, Qt audio devices, video, desktop and media streaming. Keep platform-dependent capture operations behind explicit services. |
| backend/platforms | Platform naming, profile paths, reader selection, secure credential services and notification playback. Windows WinMM is isolated from Unix desktop notification playback. |
| backend/desktop_audio.py, screen_recorder.py, windows_media.py | Existing Windows WASAPI, GDI and Media Foundation adapters. Keep their wire-facing media processing separate from OS capture so ports can replace the adapters. |
| backend/store.py, monitor_store.py, media_bot, monitor_client.py | Desktop application settings, saved servers, monitors and bot behavior. The domain rules need to be shared or reproduced through the native interface for Android. |
| ui | Existing accessible Qt desktop interface for Windows, macOS and Linux. Preserve Discord-inspired layout, screen-reader navigation and visible controls. |
| ports/desktop | Native and restricted media development build commands for macOS and Linux. |
| ports/android | Reusable Android Gradle transport library and JNI/NDK build, plus an isolated integration test preview. Production UI development belongs in the dedicated ColliderTalk-Android repository. |
| installer | Current Windows packaging and release dependency review. Other hosts will have separate packaging recipes. |
| tests | Existing local transport, media, UI, credentials and accessibility fixtures. Platform contracts and the host JVM test extend these checks. |

The stable entry point is independent.py for desktop. The legacy SDK-dependent main.py remains separate. Avoid distributing the proprietary SDK in any independent target.

Desktop macOS/Linux retain PySide6 and the same application logic with OS-specific capture and secure-storage implementations. Josepher's [ColliderTalk-Android](https://github.com/TechnoColliderCode/ColliderTalk-Android) repository owns the production Android interface. Its frontend can consume the shared Gradle library and JNI/transport API, callable from Java or Kotlin. The integration preview demonstrates ordinary login, channel selection, participant display, messaging and foreground voice. Migrate the existing Android frontend and services according to the [integration guide](android/INTEGRATION.md).

## Native interface

The C header exposes ct_abi_version (currently 1), ct_new, ct_request, ct_free and ct_close. The request and response are UTF-8 JSON; a session has exactly one serialized owner. The Python and JNI bindings verify the ABI version. Keep blocking socket work off UI threads. No access tokens or private messages belong in diagnostic logs. Do not bypass certificate or capture permission checks to make a target work.

## Feature parity and accessibility

Windows is the existing baseline, with the distinctions documented in the [independent compatibility report](../native/collider_transport/README.md). The shared native transport, DSP and JNI bridge have passed hosted macOS (Apple Silicon) and Linux (x64) builds and loopback tests. Real macOS/Linux application UI, devices, screen readers and Android device builds still need validation.

| Feature | Desktop macOS/Linux development | Android development |
| --- | --- | --- |
| Saved servers, TLS, ordinary and WebLogin accounts, channel navigation, chat/DM history, reconnect | Reuse desktop UI/session/transport. Verify platform TLS trust and secure credential store. | Ordinary login, channel and message UI implemented. Saved servers, Keystore, WebLogin and reconnect still needed; verify real server interoperability. |
| Voice, Opus/Speex, effects, mute/deafen, per-user settings and DSP | Share Qt audio/mixer and Rust codecs; build DSP and test real device selection, latency, permissions and reconnect. | Foreground audio devices, shared codecs, audio focus, mute/deafen and server voice permissions implemented for development. Foreground call service, DSP/effects controls and real device tests still needed. |
| Moderation, accounts, channel and server administration, file transfers | Reuse session and UI; verify permissions, errors, local file selection and transfer cancellation. | Implement matching accessible screens and operations on the same protocol; use Android document access and storage permissions. |
| Video, screen viewing and signed desktop images/pointers | Reuse packet processing and presentation; Qt ScreenCapture with Wayland portal/PipeWire support and explicit permission lifecycle; real capture validation remains. | Implement camera, media projection, video and desktop presentation with explicit consent. Preserve authenticated pointer permissions and revocation. |
| Media streaming, recording, bot and monitor accounts | Shared desktop logic and Qt window recording using external FFmpeg; Linux default-output and native PulseAudio application monitoring, plus macOS ScreenCaptureKit audio helper for development. Automatic reader exclusion, PipeWire application monitoring and native audio verification remain. | Implement native media processing, background account lifecycle and streaming/recording where supported by the platform; protect privacy and permissions. |
| Announcements, keyboard focus, screen readers, braille, reading chat history | Qt accessibility plus Prismatoid VoiceOver on Mac and Orca on Linux; validate physical keyboard and screen-reader navigation and speech. | Native semantics, TalkBack, external keyboard/braille and accessible forms, lists, chat and modal focus. Test real devices. |
| Distribution | Separate macOS and Linux packaging, native library signing/rpath, source and license inventory for the actual dependencies. | Android app module, NDK and SDK build, ABI packaging, signing and privacy/license review. |

Remote operating-system input remains disabled in the existing baseline. Do not introduce unsafe remote control as part of a port. Preserve screen reader audio exclusion where the OS permits isolation. If an operating system cannot isolate the requested source, provide a clear accessible explanation and require an explicit different selection; never automatically expand capture to the entire system.

The Windows regression suite must remain passing while other platforms evolve. The Shared native platform checks workflow builds the native libraries and exercises the host JVM bridge on standard Windows, Linux and macOS runners. Each port must additionally qualify real target hardware, active screen-reader output and native service permissions, using synthetic media and local test servers first. Equivalent functionality and accessibility are release criteria; no target is presumed compliant just because a shared library builds.

## Start here

- [macOS and Linux desktop development](desktop/README.md)
- [Android native transport and frontend integration](android/README.md)
- [Independent protocol and compatibility report](../native/collider_transport/README.md)
- [Qt platform accessibility interfaces](https://doc.qt.io/qt-6/qaccessible.html)
- [Android accessible Compose controls](https://developer.android.com/codelabs/jetpack-compose-accessibility)
- [macOS ScreenCaptureKit](https://developer.apple.com/documentation/screencapturekit)
- [Linux screen capture portal](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.ScreenCast.html)
- [Android media projection](https://developer.android.com/media/grow/media-projection)
