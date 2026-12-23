# Independent TeamTalk transport

This experimental Windows DLL implements a subset of TeamTalk 5 using its own API. The source is in [src](src) and the Python adapter is [IndependentSession](../../backend/independent_session.py). The [preview entry point](../../independent.py) runs the existing Qt interface through [IndependentClient](../../backend/independent_client.py). The regular build and media bot still use BearWare. Do not rename this DLL or copy it over TeamTalk5.dll.

## Build and verify

From the repository root, use a 64-bit Rust MSVC toolchain, the C++ build tools, CMake and a Python 3.11+ environment with the project requirements installed. The Opus crate builds its codec dependency. The optional server tests require a local TeamTalk server executable. They do not require a client SDK, microphone, speakers or saved login.

```powershell
cargo build --manifest-path native/collider_transport/Cargo.toml --locked --release
cargo test --manifest-path native/collider_transport/Cargo.toml --locked --release
$env:COLLIDER_TEST_SERVER = 'C:\Program Files\TeamTalk5\tt5srv.exe'
python tests/run_independent.py
```

Cargo writes `native/collider_transport/target/release/collider_transport.dll`. The Python runner uses an isolated profile, offscreen Qt and a guard against Python loading TeamTalk5.dll. Without the server environment variable, it skips the loopback tests. Each integration test creates a temporary server configuration and a test account, binds the server to 127.0.0.1, then stops that process. No installed client is launched.

## Reproduce the microphone check

Build the independent installer and run the package audit before starting the packaged diagnostic. In the same environment as the loopback tests, run the following commands.

```powershell
.\tests\smoke_independent.ps1
$env:COLLIDER_CHECK_EXE = 'packaged'
python tests/run_independent.py
```

The test uses both a blank channel path that auto-joins the root room and an explicit 48 kHz stereo Opus room with 20 ms frames at 128 kbps. It launches the packaged executable with the loopback diagnostic flag. That mode uses a temporary profile, a fixed IPv4 loopback address, generated PCM and no playback devices. The test clicks the microphone button and a second independent peer checks decoded samples in both rooms. Leave the variable unset to skip this extra check.

The microphone starts muted. Late channel metadata can enable the voice path without starting capture. If unmute fails, the chat log and accessibility announcement distinguish deafen, missing channel membership or metadata, unsupported codec, account or classroom restrictions, UDP failure and input-device errors. Encrypted voice is still unavailable. Do not disable server encryption to work around this limitation.

## What was tested

The loopback server reported version 5.23.0.5209 and protocol 5.14. The test suite exercises the DLL via its Python adapter. Results apply to this configuration.

| Area | Verified | Still needed |
| --- | --- | --- |
| Sessions | Login, rejected login, joining by path, leaving, restart and reconnect with microphone off, roster, nickname and status | Long calls, multiple server versions, reconnection under packet loss |
| Chat | Public and private text, quoted strings, multipart Unicode, opt-in avatar chunks kept out of chat | Broadcast permissions, persistent private history, interoperability with other clients |
| Voice | Synthesized tones over UDP, default 32 kbps VoIP and 48 kbps audio profiles, 10/20/40/60 ms at 48 kHz mono, 48 kHz stereo at 128 kbps, 16 kHz mono and 24 kHz stereo | Hardware latency and device changes, multiple frames per packet, Speex, 8 and 12 kHz interoperability |
| Local audio | Fake capture and playback devices, voice activation, robot effect, left/right mute, volume, mixing, duplicate packets, gaps, WAV output and recording restriction | Microphone and speakers, noise reduction, automatic gain, echo cancellation, end-to-end screen recording |
| Files | Upload, list, byte-for-byte download of 64 KiB, overwrite refusal, deletion | Progress, cancellation UI and larger files. One transfer at a time, 1 byte through 8 MiB |
| Encryption | A TLS request fails against a plaintext endpoint. File connections reuse the selected TLS mode and hostname | Successful TLS sessions and file transfers with a trusted server. Encrypted voice is unavailable |
| Administration | Read account list without returning passwords, query statistics, create, edit and delete rooms, move, restrict, unrestrict, ban, unban and kick a participant, change subscriptions | Full permissions matrix, persistent configuration changes and account lifecycle through the UI |
| Accessibility | Live local messages, chat caret and selection stability, keyboard navigation, accessible parent of participant tiles and focus order | Actual NVDA speech, braille, live call announcements and sustained use on Windows |
| Other features | Existing three-column Qt window retained | Camera, screen sharing, desktop audio, media streams and the media bot |

A separate one-time comparison used a stock SDK peer with a virtual output device. The independent side decoded seven audio frames and the stock side returned 46,080 samples from the independent sender. The automated tests deliberately use two independent peers instead, because running the vendor client can display trial dialogs.

## API and behavior

[The C header](collider_transport.h) declares four functions. Create a handle with `ct_new`, serialize calls to `ct_request` on a worker thread, free each returned JSON string with `ct_free` and release the handle with `ct_close`. A response contains either `result` or `error`. The adapter owns the handle through a context manager. Do not log requests or raw protocol records, which can include credentials.

- Connect with an explicit TLS choice. Plaintext sends credentials and data in the clear. Use only isolated test accounts on loopback. The adapter requires an explicit UDP opt-in before login for voice.
- Send commands using typed fields. Keep polling for command results and asynchronous events. Command submission alone does not mean the server accepted a request. A null poll result indicates that no complete event was available.
- The network worker queues plain records. A Qt timer delivers them on the GUI thread. UI controls, messages and accessibility events use the same main window as the regular application.
- The transport validates the room profile before opening the audio path. Qt captures and plays PCM16 blocks at the room interval. The mixer rejects duplicate and old packets and inserts silence for short gaps. Blocks cross the DLL boundary as JSON, so sustained CPU and latency measurements are still needed.
- File registration runs on the control connection. A separate worker exchanges bytes with the same peer. Downloads require a new local path. The worker checks for session closure before creating a file or sending more upload data.
- To verify a packaged build, run `tests/smoke_independent.ps1` from PowerShell with the build environment active. It checks the packaged DLL hash, native imports and Python archive before starting the preview offscreen with a temporary profile. It does not install software or launch the regular client.

## Requirements before switching the application

The existing bindings declare 153 native function references. A replacement needs to cover the behavior actually used by the application and media bot. The experimental ABI cannot satisfy the existing ctypes bindings. Preserve the current UI and establish equivalent events for the Windows message loop, the worker queue and reconnect flow before switching providers.

Run the same scenarios against multiple existing server versions and configurations, with two participants, encrypted media, unreliable networks, device changes and administrator and non-administrator accounts. Compare voice latency, lost audio, event ordering, file integrity, announcements and keyboard focus. Test NVDA with the grid populated, incoming messages during text selection, a member leaving and reconnecting. Keep the full client in place until those checks pass. Review dependencies and redistribution terms separately before publishing.
