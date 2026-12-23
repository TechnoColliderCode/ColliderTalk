# Independent TeamTalk transport

This experimental Windows DLL implements a subset of TeamTalk 5 using its own API. The source is in [src](src) and the Python adapter is [IndependentSession](../../backend/independent_session.py). The installed client and the media bot still use BearWare. Do not rename this DLL or copy it over TeamTalk5.dll.

## Build and verify

From the repository root, use a 64-bit Rust MSVC toolchain, the C++ build tools, CMake and a Python 3.11+ environment with the project requirements installed. The Opus crate builds its codec dependency. The optional server tests require a local TeamTalk server executable. They do not require a client SDK, microphone, speakers or saved login.

```powershell
cargo build --manifest-path native/collider_transport/Cargo.toml --locked --release
cargo test --manifest-path native/collider_transport/Cargo.toml --locked --release
$env:COLLIDER_TEST_SERVER = 'C:\Program Files\TeamTalk5\tt5srv.exe'
python tests/run_independent.py
```

Cargo writes `native/collider_transport/target/release/collider_transport.dll`. The Python runner uses an isolated profile, offscreen Qt and a guard against Python loading TeamTalk5.dll. Without the server environment variable, it skips the loopback tests. Each integration test creates a temporary server configuration and a test account, binds the server to 127.0.0.1, then stops that process. No installed client is launched.

## What was tested

The loopback server reported version 5.23.0.5209 and protocol 5.14. The test suite exercises the DLL via its Python adapter. Results apply to this configuration.

| Area | Verified | Still needed |
| --- | --- | --- |
| Sessions | Login, rejected login, joining the root by path, leaving, roster, status and nickname updates | Reconnect, long sessions, channel hierarchy changes, production error handling |
| Chat | Channel and private messages, quoted strings and multi-part Unicode | Broadcast permissions, history integration for private messages and avatar sync |
| Voice | Two-way synthesized tones through the server using 48 kHz mono Opus at 32 kbps with one 40 ms frame per packet | Device capture and playback, jitter handling, loss recovery, mixing, stereo, other codecs, effects and recording |
| Files | Upload, list, byte-for-byte download and delete of a temporary 64 KiB file | Progress, cancellation, interrupted transfers and large files. Current transfers are synchronous and limited to 1 byte through 8 MiB |
| Encryption | Refusal to fall back to plaintext when TLS is requested | Successful TLS interoperability with a trusted test certificate. Encrypted voice and file transfer are unsupported |
| Accessibility | Live channel messages delivered to the real Qt server page, caret and selection stability, keyboard navigation, grid grouping and focus | Actual NVDA speech, braille, live call announcements and sustained use on Windows |
| Other features | No parity claim | Video, screen sharing, desktop audio, media streaming, subscriptions, administration, moderation and the media bot |

A separate one-time comparison used a stock SDK peer with a virtual output device. The independent side decoded seven audio frames and the stock side returned 46,080 samples from the independent sender. The automated tests deliberately use two independent peers instead, because running the vendor client can display trial dialogs.

## API and behavior

[The C header](collider_transport.h) declares four functions. Create a handle with `ct_new`, serialize calls to `ct_request` on a worker thread, free each returned JSON string with `ct_free` and release the handle with `ct_close`. A response contains either `result` or `error`. The adapter owns the handle through a context manager. Do not log requests or raw protocol records, which can include credentials.

- Connect with an explicit TLS choice. Plaintext sends credentials and data in the clear. Use only isolated test accounts on loopback. The adapter requires an explicit UDP opt-in before login for voice.
- Send commands using typed fields. Keep polling for command results and asynchronous events. Command submission alone does not mean the server accepted a request. A null poll result indicates that no complete event was available.
- The adapter tracks channel and user snapshots and converts incoming chat to the dictionary expected by `ServerPage.on_text_message`. In tests the caller delivers the event on the Qt thread. The production event dispatcher has not been switched.
- The audio test passes blocks of 1,920 signed 16-bit samples. UDP datagrams use a packed route and timestamp followed by typed fields for the Opus frame and its sequence. Only the observed default channel profile is enabled. This prototype sends PCM through JSON for testability and has no real-time audio scheduler.
- File registration runs on the control connection. A second connection to the same peer carries the bytes. The caller chooses the local path and downloads refuse to overwrite existing files.

## Requirements before switching the application

The existing bindings declare 153 native function references. A replacement needs to cover the behavior actually used by the application and media bot. The experimental ABI cannot satisfy the existing ctypes bindings. Preserve the current UI and establish equivalent events for the Windows message loop, the worker queue and reconnect flow before switching providers.

Run the same scenarios against multiple existing server versions and configurations, with two participants, encrypted media, unreliable networks, device changes and administrator and non-administrator accounts. Compare voice latency, lost audio, event ordering, file integrity, announcements and keyboard focus. Test NVDA with the grid populated, incoming messages during text selection, a member leaving and reconnecting. Keep the full client in place until those checks pass. Review dependencies and redistribution terms separately before publishing.
