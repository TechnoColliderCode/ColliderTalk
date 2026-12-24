# Android development

The Android development preview shares the Rust transport, voice codecs and JNI API with desktop ColliderTalk. It uses native Android Views with labels, headings, standard text fields, focusable buttons and selection controls. The application ID `org.collidertalk.preview` is for development builds only.

## Build the app

Install Android Studio or the Android command-line SDK, JDK 17, Gradle 8.11.1, Python 3, Rust, CMake 3.24 or newer, Ninja, Clang/libclang, Perl and GNU Make. On Windows, the Android OpenSSL cross-build requires working Perl and GNU Make in the build environment. Linux is the hosted reference build environment. Install SDK platform 35, build-tools 35.0.0 and NDK 27.1.12297006 using SDK Manager.

From the repository root, with `ANDROID_HOME` configured:

```sh
rustup target add aarch64-linux-android x86_64-linux-android
cargo install cargo-ndk --version 4.1.2 --locked
gradle -p ports/android assembleDebug
```

Or open `ports/android` as the Gradle project in Android Studio, using Gradle 8.11.1 and the same tools in its environment. The native Gradle task runs `ports/android/build_native.py` and places the matching transport, JNI and speech DSP libraries in the generated JNI package for ARM64 and x86-64. Use `-PpythonExecutable=/path/to/python` if necessary. The debug APK is generated under `ports/android/app/build/outputs/apk/debug/`.

The Android-specific native TLS build uses the locked vendored OpenSSL dependency because Android does not provide an NDK OpenSSL ABI. Native TLS validates the peer certificate and hostname. Android system trust behavior, encrypted TeamTalk Pro media and private CA handling require device interoperability validation. The release inventory must include the Android-specific dependencies and OpenSSL source/licenses. No release signing or app-store configuration has been chosen.

## Implemented development features

- Native forms for server address, TCP/UDP ports, encryption choice, nickname and ordinary account login.
- Channel selection, password entry, join and leave, display of participants and separate channel, private and broadcast message histories. Chat uses UTF-8-safe message fragmentation and native text selection. Histories are in memory and cleared on disconnect.
- Shared Opus/Speex transport, foreground 48 kHz Android audio input/output, bounded PCM queues, mono/stereo mixing, explicit microphone permission, default mute, deafen and server-authoritative voice gating. The microphone stops on channel or permission changes, loss of focus or disconnect. This preview disconnects on leaving the foreground until a proper foreground call service is implemented.
- Dedicated transport worker with no proprietary TeamTalk library.

## Verification and remaining parity work

The Android development workflow builds both ABIs, then runs emulator instrumentation tests for the native connection, Unicode channel chat, standard accessible controls, voice permission state and synthetic PCM mixing. No real microphone or camera is opened by the tests. The host JVM bridge test remains available:

```sh
python ports/desktop/build_native.py
python native/android_bridge/tests/run_host.py
```

The development preview still needs real TalkBack, hardware and encrypted server validation, saved servers, secure BearWare WebLogin, full moderation/channel/server administration and file transfer UI, per-user volume and DSP controls, notifications and background call/monitor services, reconnect, camera, media streaming, recording and screen/audio sharing with MediaProjection consent. Follow the shared [feature parity checklist](../README.md) before treating it as a complete mobile client. Do not silently capture other applications or screen reader speech.
