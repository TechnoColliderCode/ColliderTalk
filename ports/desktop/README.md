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

Use the macOS `.app` bundle for real microphone and camera access. PySide6 links both Darwin permission plugins into QtCore and the bundle declares the required usage descriptions. The bundled startup test checks both backends without opening devices or requesting permission. On first use the respective control requests macOS permission and stays off. After authorizing, enable the device again. If denied, use Privacy & Security in System Settings to grant permission; the app will report the denied status accessibly. The interpreted Python entry point remains available for UI and synthetic development checks.

Linux uses `pactl` and `parec` (the PulseAudio utilities) on a supported local PulseAudio or PipeWire-Pulse server. Protected desktop sharing monitors individual identified playback streams, omits Orca, Speech Dispatcher, speech synthesizers and their process descendants, and refreshes the mix when applications start or stop. Unidentified playback sources and ColliderTalk's own output are omitted. With exclusion unchecked, the existing default playback monitor is available. The Linux workflow creates isolated null sinks with opposing synthetic playback streams to verify application isolation, reader exclusion and stream changes with both sound servers.

On macOS 14.2 or later, protected playback uses private Core Audio inclusion taps for identifiable application processes. The helper omits VoiceOver and recognized speech/accessibility services, including their descendants, and updates the allowed process list as applications change. Existing ScreenCaptureKit capture remains available for an explicitly selected application or unfiltered playback. macOS 14.0–14.1 can still use those modes. The protected option never switches to unfiltered playback when the selected service is unavailable or permission is denied. The Core Audio permission may be presented by macOS after screen sharing starts; grant it only when you intend to share playback.

The screen-reader exclusion checkbox defaults to checked. Automatic exclusion covers the supported reader and separate speech-service processes. It cannot distinguish speech synthesized inside an otherwise included application's own output, so real Orca/VoiceOver and device interoperability must be tested before general release. The macOS workflow compiles the native helper, verifies reader identity rules, and attempts a narrowly scoped PCM isolation test with two synthetic playback processes. A hosted runner that cannot obtain playback or recording permission reports that audio test as skipped. On a Mac where system audio recording is authorized, run `python ports/desktop/check_macos_audio.py` to require the actual isolation test to pass.

For live qualification, run Orca or VoiceOver and share with exclusion checked while playing an authorized local audio source. Verify speech and reader sounds remain local, while the receiving peer hears playback. Restart the reader or speech service, start and stop additional sources, and check that exclusion stays active. Verify that the checked option, cancel button, source selection and stop-sharing controls are operable through the target screen reader. Use screen-only if the platform cannot establish protected capture.

## Verification

The shared native transport, DSP and JNI loopback tests passed on hosted macOS and Linux runners. The Desktop application checks workflow additionally builds the restricted codec stack, starts the actual application with an isolated profile and verifies the accessible interface, keyboard navigation, codec and synthetic window recording. It does not open the microphone, camera or physical desktop. Actual reader speech/braille, credential service access, audio devices and capture permissions remain target-device checks. Do not treat the developer commands as a release packaging procedure; see the shared [feature parity checklist](../README.md).
