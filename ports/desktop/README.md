# Desktop development (macOS and Linux)

The desktop client shares the existing Qt Widgets interface and Rust transport with Windows. The platform services under backend/platforms select the local library names, configuration directory, screen reader, credential store and notification playback.

## Development setup

Use CPython 3.14, Rust, CMake, a C/C++ compiler, libclang, pkg-config, GNU Make, libvpx and zlib development packages. Linux also needs OpenSSL development headers for native-tls. On macOS use Xcode Command Line Tools and a native compiler for the chosen architecture. The pinned Qt 6.12.1 wheels require macOS 14 or later; the Linux wheels require glibc 2.34 on x86-64 or glibc 2.39 on arm64. Use a short build path without spaces.

From the repository root on the corresponding host:

```sh
python3.14 -m venv build/desktop-env
. build/desktop-env/bin/activate
python -m pip install -r ports/desktop/requirements-dev.txt
python ports/desktop/build_native.py
python ports/desktop/build_media.py
python ports/desktop/check_desktop.py
python independent.py
```

To assemble a local developer application after the native and media steps:

```sh
python ports/desktop/build_app.py
```

This produces the macOS `.app` bundle or Linux application directory under `dist/desktop-macos` or `dist/desktop-linux` and runs the isolated startup check on the built executable. The macOS bundle includes microphone, camera and audio capture permission descriptions. It is a development bundle. Signing, notarization, actual dependency and corresponding-source inventory for the target and release qualification remain required before distributing it.

The native builder uses the same locked Rust crate and pinned SpeexDSP source as Windows. The development media builder verifies the upstream FFmpeg and PyAV sources, compiles just the same VP8, FFV1 and PCM decoders, and installs PyAV against those libraries. Its Unix library name suffix and ELF symbol version namespace keep the restricted codec libraries distinct from the FFmpeg libraries used by the Qt Multimedia plugin. The build recipe includes those changes for reproducibility. It uses the host's libvpx and zlib development packages; a redistributable build must separately pin and audit those dependencies and the platform Qt multimedia plugins. Use a compatible independently installed FFmpeg for advanced local media input. The Windows Media Foundation reader is Windows-specific.

## Accessibility and platform services

Mac uses the VoiceOver backend in Prismatoid and the platform accessibility tree from Qt. Linux uses Orca and Qt's AT-SPI tree. No generic speech synthesizer is selected for private notifications. If the active reader backend is unavailable, the app posts the Qt announcement to the active window. The system credential store is Keychain on macOS and Secret Service on Linux; there is no plaintext fallback. On Linux the unlocked user session must supply a Secret Service implementation.

On macOS the eventual application bundle needs microphone, camera and screen capture permissions. Desktop sharing uses Qt ScreenCapture on macOS and Linux, with the XDG ScreenCast portal and PipeWire on Wayland. Install the portal implementation for your desktop environment and grant capture through its system chooser. ColliderTalk waits for the first authorized frame and stops if access is denied or revoked. The Record control captures the Qt application window on macOS and Linux, then combines it with channel audio through the separately installed FFmpeg. That path requires FFmpeg with H.264 (libx264), AAC, FFV1 and PCM support.

Linux can use `pactl` and `parec` (the PulseAudio utilities) to capture the default playback monitor, or individual active playback streams on a native PulseAudio server. The macOS native build also compiles a ScreenCaptureKit audio helper for selected applications or unfiltered playback. The screen reader exclusion checkbox remains checked. Choose screen-only or an isolated application unless you explicitly uncheck exclusion for unfiltered playback. PipeWire-Pulse per-application monitoring and automatic screen-reader isolation still need qualification or adapters. The Linux development workflow uses a disposable null sink and opposing synthetic playback streams to check application isolation. The macOS workflow compiles the helper and checks app discovery; real audio capture still requires target-machine permission and testing.

## Verification

The shared native transport, DSP and JNI loopback tests passed on hosted macOS and Linux runners. The Desktop application checks workflow additionally builds the restricted codec stack, starts the actual application with an isolated profile and verifies the accessible interface, keyboard navigation, codec and synthetic window recording. It does not open the microphone, camera or physical desktop. Actual reader speech/braille, credential service access, audio devices and capture permissions remain target-device checks. Do not treat the developer commands as a release packaging procedure; see the shared [feature parity checklist](../README.md).
