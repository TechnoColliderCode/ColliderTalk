# Independent TeamTalk transport

This experimental Windows DLL implements a subset of TeamTalk 5 using its own API. The source is in [src](src) and the Python adapter is [IndependentSession](../../backend/independent_session.py). The [preview entry point](../../independent.py) runs the existing Qt interface through [IndependentClient](../../backend/independent_client.py). The regular build still uses BearWare. The preview includes a separate local-file media bot. Do not rename this DLL or copy it over TeamTalk5.dll.

## Short manual checklist for Alex

1. Open **ColliderTalk-Independent** on a server you are authorized to test. Use headphones and a disposable test account. Keep the server's required encryption in place. If it requires encrypted voice, stop the voice check here and record the announcement.
2. With a consenting listener in another compatible client, press **Ctrl+L**, choose an Opus room and press **Enter**. Confirm the microphone starts muted. Press **Ctrl+M**, say a short phrase, have the listener confirm it, and check their reply. Mute again. Check a reconnect starts muted too.
3. With NVDA running, Tab through the voice group, then chat. Check that each person belongs to that group, arrow keys move between tiles and a person joining or leaving does not displace focus from an unchanged tile.
4. Press **Ctrl+H**, read older lines with Up and Down and move by character with Left and Right. Select text with Shift while someone sends another message. Verify the selection and reading position stay put. Check a private reply opens without taking focus.
5. If available, repeat the two-way test in multi-frame Opus, Speex and Speex VBR rooms. Note the server and peer client versions, codec, frame interval, direction of any missing audio and exact error text. Leave out credentials, chat contents and server addresses.
6. On a private test desktop with a consenting peer, share **Screen only, no audio**. Confirm no sound is sent. Repeat with **Single application audio** and a test tone. Verify **Stop shared audio** ends the tone while the screen stays visible. Keep the microphone muted throughout.
7. With NVDA, open **Allow pointing**. Listen for the participant combo box and 60-second limit. Press Escape and verify no permission was granted. Have the viewer open **Send pointer**. Reopen the permission dialog and choose a participant by name and ID. Check NVDA can read both public codes character by character. Verify and enter each other's code, then activate **Allow pointing** with Space. Check the revoke button names the participant. Have the viewer try a wrong code and confirm Send pointer stays disabled. Correct it and press Space on **Verify screen without pointing**. Check for **Verified screen** and confirm no point was sent. Reopen **Send pointer** and send a point at 50 percent across and down. Listen for confirmation on the viewer's side. Check the marker and announcement. While typing in chat, press **Ctrl+Shift+F12**. Confirm focus and the draft are preserved, NVDA announces that pointing ended and another point is ignored. Verify the image is hidden after revocation and cancelling **View unsigned** keeps it hidden.

## What remains unavailable or unverified

- Encrypted voice has synthetic coverage only. A native TeamTalk Pro server and reference peer are required. Other encrypted media, third-party video and screen peers and real Windows loopback audio remain unverified. Remote OS control is unavailable.
- The bot uses a separate voice connection for locally selected audio. Encrypted bot sessions, remote file selection, online sources, radio, downloads, queues and the full legacy command set are unavailable.
- Live NVDA speech and braille, real microphones and speakers, echo under hardware latency, a native encrypted TeamTalk server, third-party multi-frame and Speex interoperability, and long calls on varied networks still need testing. A passing local check cannot establish compatibility with a particular remote server.

## Build and verify

From the repository root, use a 64-bit Rust MSVC toolchain, Visual Studio 2022 C++ build tools, CMake 3.24 or later and a Python 3.11+ environment with the project requirements installed. The Opus crate builds its codec dependency. The Speex bindings require libclang at build time. Install `libclang` in the active Python environment or point `LIBCLANG_PATH` at the directory containing libclang.dll. The PowerShell build script detects the Python package. See [codec notices](licenses) for Xiph Speex, speex-sys and the resampler. The optional server tests require a local TeamTalk server executable. For the TLS tests, put OpenSSL on PATH. They do not require a client SDK, microphone, speakers or saved login.

```powershell
$env:LIBCLANG_PATH = python -c "import clang,pathlib; print(pathlib.Path(clang.__file__).parent/'native')"
cmake -S native/audio_processing -B build/dsp -G "Visual Studio 17 2022" -A x64
cmake --build build/dsp --config Release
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

The test uses both a blank channel path that auto-joins the root room and an explicit 48 kHz stereo Opus room with 20 ms frames at 128 kbps. It launches the packaged executable with the loopback diagnostic flag. That mode uses a temporary profile, a fixed IPv4 loopback address, generated PCM and no playback devices. The test clicks the microphone button, checks that the speech processor starts and has a second independent peer check decoded samples. The same executable test repeats in multi-frame Opus, fixed-rate Speex and Speex VBR rooms. Leave the variable unset to skip this extra check.

The microphone starts muted. Late channel metadata can enable the voice path without starting capture. If unmute fails, the chat log and accessibility announcement distinguish deafen, missing channel membership or metadata, unsupported codec, account or classroom restrictions, UDP failure and input-device errors. A TLS connection needs a channel key for media. Do not disable server encryption to work around this limitation.

### Two-way codec check through the packaged window

The opt-in executable suite also runs [an FFmpeg probe](../../tests/loopback_peer.py) against an isolated local server. The probe uses the independent control session for login and a separate Python UDP socket. FFmpeg encodes a generated 750 Hz mono signal. The preview checks the decoded samples in its playback queue. In the other direction, the preview sends a generated 500 Hz tone through the microphone button and simulated input. The probe wraps the returned Opus payloads in Ogg, decodes them with FFmpeg and measures the dominant frequency.

The check requires an otherwise empty 48 kHz mono Opus root room with 40 ms packets. It checks the two-person roster, a private message exchange, microphone state before and after transmission, and a read-only statistics query for an administrator. It exits if it sees an unexpected participant. This tests server forwarding and codec interoperability using the project's understanding of packet framing. It does not establish compatibility with a separately developed TeamTalk client, physical audio or encrypted media.

## What was tested

The loopback server reported version 5.23.0.5209 and protocol 5.14. The test suite exercises the DLL via its Python adapter. Results apply to this configuration.

| Area | Verified | Still needed |
| --- | --- | --- |
| Sessions | Login, rejected login, joining by path, leaving, restart and reconnect with microphone off, roster reset, draft retention, rejection of stale events, delayed split reply and silent peer detection, nickname and status | Long calls, multiple server versions, reconnection under packet loss |
| BearWare.dk WebLogin | [Local fixtures](../../tests/test_bearware_login.py) exercise the saved-server WebLogin editor and normal Connect action, cancellation, loopback login with both one-time and remembered accounts, mocked HTTPS, reconnect challenges, TLS errors, Windows DPAPI across processes, HTTP 401, damaged records and sign-out. The packaged diagnostic checks the masked password and a temporary DPAPI round trip. | Live service acceptance of ColliderTalk, a WebLogin-enabled server and NVDA speech remain unverified. No monitor or bot WebLogin. |
| Chat | Public and private multipart Unicode, private recipient isolation, separate per-connection history and ID reuse, admin and broadcast-only accounts, ordinary account refusal, subscription filtering while requests are pending, quoted strings, opt-in avatar chunks kept out of chat | Interoperability with other clients and real NVDA speech in private windows |
| Voice | Synthesized tones over UDP, default 32 kbps VoIP and 48 kbps audio profiles, 10/20/40/60 ms at 48 kHz mono, 48 kHz stereo at 128 kbps, 8/12/16 kHz mono and 24 kHz stereo | Hardware latency and device changes, independent reference peers for multi-frame and Speex packets |
| Local audio | Simulated microphone loss, refusal to switch to an unintended default, playback retries, voice activation, robot effect, left/right mute, volume, mixing, duplicate packets, gaps, WAV output and recording restriction, SpeexDSP on simulated noise, quiet tone and delayed echo | Physical microphone and speakers, measured real-room echo and latency, end-to-end screen recording |
| Files | Upload, list, overwrite refusal, deletion, 16 MiB TLS transfer with concurrent chat and simulated delay, mid-upload and mid-download cancellation, cleanup, explicit 3009 retry and byte-for-byte comparison | One nonempty file at a time. Test above 2 GiB and on real high-latency networks |
| Encryption | Verified control and file TLS through a loopback relay, rejected invalid trust, synthetic TLS channel key and bidirectional encrypted UDP tones, refusal without a valid key | Native TeamTalk Pro server and external reference peer |
| Administration | Create, edit and delete accounts, preserve selected rights and limits, reject login after removal, deny restricted actions, list accounts without passwords, query statistics, create, edit and delete rooms, move, restrict, unrestrict, ban, unban and kick a participant, change subscriptions, account dialog with confirmed create/delete events, protected channel changes, server settings saved across restart, saved mutes for users already online, scoped operator and account menus | Other server versions, concurrent administrators, real NVDA speech and live operator roles |
| Accessibility | File progress value, Space to cancel and return focus, live local messages, chat caret and selection stability, keyboard navigation, accessible parent of participant tiles and focus order | Actual NVDA speech, braille, live call announcements and sustained use on Windows |
| Video and media | VP8 tiles, reordered fragments, dedicated WAV audio and MP4 video on the local server, independent media mute | Hardware camera, large frames, loss and sustained playback with a reference client |
| Desktop | Generated RGB32 blocks, fragments, acknowledgement and byte comparison in both directions, signed RGB32 image checks, directed pointer with signed and legacy grants, expiry and acknowledgement, synthetic stereo audio over media. RGB8 palette, RGB16 555, RGB24 and duplicate blocks passed a loopback server relay between independent peers. Offline tests also cover duplicate ranges and delayed source blocks. | Reference-client playback of these formats, real screen and WASAPI capture, remote OS control |
| Channel audio settings | Keyboard editing for Opus, Speex and Speex VBR, cancellation and profile round trips. The local server accepted a custom multi-frame Opus channel and a voice-disabled channel updated to Speex. | Account codec ceilings, occupied channel rules and remote server versions can limit changes. The editor only offers profiles supported by this preview. |

### Remaining checks against TeamTalk

**Missing or intentionally limited code.** There is no remote Windows input, unattended WebLogin, encrypted bot session, full online media bot command set, parallel file transfers, desktop sending in formats other than RGB32, separate logout keeping TCP open or vendor-compatible DLL interface. Channel gain uses SpeexDSP with local opt-in and a bounded target. The [official Qt client](https://github.com/BearWare/TeamTalk5/blob/add2312b96d5ed6ccb528a17692460a794aba68e/Client/qtTeamTalk/mainwindow.cpp#L3379-L3425) uses WebRTC gain control. Their sound levels need not match.

**Implemented paths requiring outside validation.** Live WebLogin and server account permissions, native Pro encrypted media, reference-client interoperability for voice, video, desktop and file media, microphone, speakers, camera, screen capture, actual NVDA speech and braille need authorized manual tests. The synthetic MP4 check exercises the H.264 recorder options, AAC mux and decoding without opening a screen or audio device. The test does not prove that real capture works.

The independent decoder follows the [block dimensions](https://github.com/BearWare/TeamTalk5/blob/add2312b96d5ed6ccb528a17692460a794aba68e/Library/TeamTalkLib/teamtalk/DesktopSession.h#L32-L42), [bitmap conversions](https://github.com/BearWare/TeamTalk5/blob/add2312b96d5ed6ccb528a17692460a794aba68e/Library/TeamTalkLib/teamtalk/DesktopSession.cpp) and [desktop reference fields](https://github.com/BearWare/TeamTalk5/blob/add2312b96d5ed6ccb528a17692460a794aba68e/Library/TeamTalkLib/teamtalk/PacketLayout.cpp#L1782-L1843). Sending uses RGB32 only. Check incremental updates, edge blocks and shuffled fragments with another implementation. Receiving remote keyboard and mouse input remains disabled.

Before relying on WebLogin for a show, validate the account in Settings, exit and reopen the app, then use a permitted WebLogin server. Confirm the identity and channel permissions, disconnect and reconnect, and check NVDA focus and speech. Test two-way voice privately with a consenting peer. A public server login alone cannot verify a show's access rules or audio routing. [TeamTalk's server](https://github.com/BearWare/TeamTalk5/blob/add2312b96d5ed6ccb528a17692460a794aba68e/Library/TeamTalkLib/bin/ttsrv/ServerGuard.cpp#L718-L787) separately checks the account and requests server authorization.

### Administration

The command inventory comes from the installed 5.23 DLL export names and the local Python API declarations. The client DLL was never loaded for these checks. Results below use disposable loopback servers and generated accounts.

| Official command family | Independent behavior verified on the test server | Limits |
| --- | --- | --- |
| UpdateServer, SaveConfig, QueryServerStats | Round-tripped login and transmission limits, timeout, automatic saving, log mask, server name and multiline raw MOTD. Read uptime and traffic counters. Verified name, MOTD, max users and permanent channel persistence across restart. | Ports and version are informational. Unknown event bits survive edits. The log checklist covers the 25 named flags in the bundled binding. |
| NewUserAccount, DeleteUserAccount, ListUserAccounts | Created and edited an account with an initial channel, note, rights, codec and command limits and automatic operator membership. Verified paging with one and two records per page. | Editing requires a password. The list check cannot prevent a simultaneous change from another admin. Listings fail closed at 100,000 rows. |
| ChannelOp, ChannelOpEx, MoveUser, KickUser | Admin grants and revokes via participant menu. A member used the operator password. A delegated non-admin granted operator status, changed properties and managed bans while account and stats queries were refused. | Password-based grant tested via independent session. Password-based removal and all possible rights combinations remain unverified. |
| Ban, BanUser, BanIPAddress, ListBans, UnBanUser | Tested an offline username in a room, a server IP, an online member and exact record removal. | No IP range editor or combined username and address editor. |
| JoinChannel, MakeChannel, UpdateChannel, RemoveChannel | A temporary-only account created and entered a room, gained operator status and left it empty. Verified permanent room creation, single transmitter mode, delay, voice and media time limits, quota, operator password, custom Opus, voice disabled, Speex and enabling and clearing a channel gain target. | Actual sound levels with reference clients, occupied room restrictions and combinations of channel modes need testing. |

Beyond administration, the other exported server commands cover login, keepalive, leaving a channel, nickname and status, messaging, subscriptions, file transfer and disconnection. The preview uses its own login, automatic ping, leave, nickname, status, message, subscribe, unsubscribe and file commands. It closes the session on disconnect. It does not expose a separate logout that leaves the same TCP connection open, or a binary-compatible replacement for the vendor API.

The administration dialog tests run offscreen from source. The packaged checks exercise startup, synthetic voice, chat and roster paths. They do not operate the packaged administration dialogs.

A separate Qt test submits the edit form and clicks through the actual confirmation dialog using a simulated client. The loopback test enters a disposable username and password in the account dialog, uses the normal submission handler and verifies the refreshed list after creation and deletion on a loopback server. A broadcast-only account can send a bulletin and receives no success announcement for a refused administrative change. A separate UI test uses two synthetic ban records with one IP address. It verifies exact selection and refuses to reuse a stale row. The loopback test uses the channel properties, move, transmission control, kick-and-ban and channel unban handlers. It rejects changes from a dialog whose participant has left, and keeps the ban visible until a fresh server listing arrives. Overlapping requests use separate result sets. A refused query is distinct from a successful empty list.

The restart test saves the server name, message of the day, user limit and a permanent room with a topic. Fresh client sessions verify those values before and after the isolated server restarts.

### Reconnection and private messages

Set `$env:COLLIDER_STRESS = '1'` before the suite for a 40-second mixed-traffic check. Two 20-second sessions exchange a total of 1,000 synthetic Opus packets and 100 channel messages with a restart between sessions. A loopback UDP relay drops one packet, delays another until after its successor and duplicates another in every 20 packets. Late and duplicate packets are discarded before decoding. The mixer inserts silence for short gaps. This check uses fresh logins. The separate window test exercises automatic reconnect.

If TCP connects but the initial TeamTalk greeting times out, the preview retries once before sending any login. The retry keeps the original TLS setting. Certificate failures and rejected credentials do not trigger this retry.

The transport checks for a silent connection after three keepalive intervals with a six-second minimum. A delayed fragmented reply resets the deadline. Closing a session clears incomplete messages, participants, DM windows, transfer controls and elevated UI state. The server restart test checks that completed chat and drafts survive automatic reconnection while the microphone stays off.

Private history uses the existing local JSON store with a key derived from host, TCP port, encryption mode and both account names. The key scopes the filename. It does not encrypt the contents. Account names can be shared or reassigned, so only use private accounts you trust. The preview skips unscoped legacy histories and avoids writing DM text to the exportable event log.

### Speech processing

The [CMake build](../audio_processing/CMakeLists.txt) verifies the SHA-256 of the [Xiph SpeexDSP 1.2.1 release](https://downloads.xiph.org/releases/speex/speexdsp-1.2.1.tar.gz) and builds a separate DLL. Capture uses 10 ms mono blocks at 48 kHz. The echo reference uses audio accepted for playback. Muting or changing rooms releases processing state. The synthetic test checks that steady noise and a delayed copy of the playback reference each fall below half their original RMS level, and a quiet tone gains at least 20 percent. This does not measure real device delay or speech quality.

### Experimental voice compatibility

Loopback tests use a real server and two clients built from this repository. Each side sends a generated 500 Hz tone and checks duration, level and frequency after decoding. A separate [FFmpeg test](../../tests/codec_reference.py) captures synthetic UDP payloads on loopback, wraps the compressed audio in Ogg without transcoding, and decodes it with FFmpeg's native opus and speex decoders. It checks duration, level and frequency for two-frame stereo and six-frame mono Opus, narrowband and two-frame wideband Speex and three-frame ultra-wideband Speex VBR. This independently verifies compressed audio payloads. It does not verify the surrounding TeamTalk packet format with a third-party client.

- Opus uses standard libopus packets, combining compatible encoded frames or encoding the full block when modes differ. The packet interval can be 10, 20, 40, 60, 80, 100 or 120 ms. Tests cover two, three and six frames in live loopback rooms.
- Speex uses the Xiph codec with 20 ms frames, native rates of 8, 16 and 32 kHz, and resampling to and from 48 kHz. Both fixed and variable rates use a continuous bitstream per packet. Tests cover all three bands in each mode. The preview decodes Speex to mono.
- TLS uses the existing certificate policy. The native transport consumes the per-channel key without including it in application events. Without a valid key the client declines media. A synthetic TLS endpoint echoed a generated encrypted voice datagram and the client decoded the tone. A second test distributes a fresh room key over locally trusted TLS to two independent clients. A UDP relay forwards 12 encrypted voice datagrams, six each way. Both endpoints check sender, sample count and level. Both use the same implementation. This is not a native TeamTalk Pro server test. The legacy media checksum is not cryptographic authentication.

Protocol references include BearWare's published [packet field definitions](https://github.com/BearWare/TeamTalk5/blob/master/Library/TeamTalkLib/teamtalk/PacketLayout.h), [media envelope](https://github.com/BearWare/TeamTalk5/blob/master/Library/TeamTalkLib/teamtalk/PacketLayout.inl) and [server events](https://github.com/BearWare/TeamTalk5/blob/master/Library/TeamTalkLib/teamtalk/server/ServerUser.cpp). The independent build uses RustCrypto and PyAV. It does not compile the vendor sources. Review terms and dependencies, including FFmpeg, before any distribution.

A separate one-time comparison used a stock SDK peer with a virtual output device. The independent side decoded seven audio frames and the stock side returned 46,080 samples from the independent sender. The automated tests deliberately use two independent peers instead, because running the vendor client can display trial dialogs.

## API and behavior

[The C header](collider_transport.h) declares four functions. Create a handle with `ct_new`, serialize calls to `ct_request` on a worker thread, free each returned JSON string with `ct_free` and release the handle with `ct_close`. A response contains either `result` or `error`. The adapter owns the handle through a context manager. Do not log requests or raw protocol records, which can include credentials.

- Connect with an explicit TLS choice. Plaintext sends credentials and data in the clear. Use only isolated test accounts on loopback. The adapter requires an explicit UDP opt-in before login for voice.
- Send commands using typed fields. Keep polling for command results and asynchronous events. Command submission alone does not mean the server accepted a request. A null poll result indicates that no complete event was available.
- The network worker queues plain records. A Qt timer delivers them on the GUI thread. UI controls, messages and accessibility events use the same main window as the regular application.
- The transport validates the room profile before opening the audio path. Qt captures and plays PCM16 blocks at the room interval. The mixer rejects duplicate and old packets and inserts silence for short gaps. Blocks cross the DLL boundary as JSON, so sustained CPU and latency measurements are still needed.
- File registration runs on the control connection. A separate worker exchanges bytes with the same peer. Downloads require a new local path. Uploads read 16 KiB blocks. Downloads use at most 64 KiB per read and publish a temporary file in the destination directory only after receiving the declared length and syncing it. Cancelling interrupts the transfer socket and leaves the control connection available. A slow relay can still be forwarding bytes when cancellation returns. Reusing an upload name before the server sees socket closure can produce error 3009. The Retry upload control requires a fresh file selection after the server releases the file. The client refuses names already present in the channel listing.
- To verify a packaged build, run `tests/smoke_independent.ps1` from PowerShell with the build environment active. It checks the packaged DLL hash, native imports and Python archive before starting the preview offscreen with a temporary profile. It does not install software or launch the regular client.

## Independent media bot

The [bot runtime](../../backend/media_bot/independent_bot.py) connects a separate account, joins a configured room, and checks transmission rights. The [playback adapter](../../backend/media_bot/voice_playback.py) mixes the FFmpeg player's stereo PCM to mono and sends paced voice packets. The packaged test plays a generated WAV file on loopback. Tests cover a zero-volume start, a live volume change, pause, resume, seek, playback rate, local volume limits, preserved zero volume and rejection of a user whose nickname matches an authorized account. File selection remains local. This path does not implement TeamTalk's separate media stream protocol.

The [TLS test relay](../../tests/tls_relay.py) terminates TLS on 127.0.0.1 and forwards plaintext over loopback to a temporary TeamTalk server. Only the test session explicitly trusts the generated certificate. Both control and file sockets use that session's certificate policy. Replacing the certificate with an untrusted one prevents download while the existing control session remains usable. The preview uses system trust by default. The 16 MiB test adds 120 ms on each change of direction through the relay during retry, checks simultaneous chat and compares downloaded bytes. All test data stays in temporary directories.

The background monitor follows the explicit encryption setting. Loopback certificate tests use an ephemeral test-only trust context to check success, a wrong hostname and an untrusted issuer. Neither the machine's certificate store nor the default verification policy is changed.

## Offline visual checks

The frozen diagnostic runs generated VP8 and desktop frames through the bundled codecs and checks that the connected navigation bar is visible. It opens the audio chooser with a synthetic application list, verifies the screen-only default and application selection, and checks zero volume and diagnostic log isolation. Source tests also run [video](../../backend/independent_video.py), [media](../../backend/independent_media.py) and [desktop updates](../../backend/independent_desktop.py) through a disposable local TeamTalk 5.23 server. Synthetic camera frames, a WAV tone, MP4 video and RGB32 blocks are generated in memory or temporary files. The keyboard test opens Servers and DMs in a call and returns to the same connection with focus on the channel list.

The preview targets 320 by 240 video at up to ten frames per second. Screen sharing uses the primary screen scaled to fit 612 by 340, with a combined confirmation and audio source dialog. Entire desktop audio and screen-reader exclusion are preselected by default; there is an explicit screen-only option. Both paths currently require a supported audio room. The test exchanges pointer records and acknowledgements in both directions. The owner grants one user access for up to 60 seconds. The preview ignores wrong senders, invalid coordinates, duplicate sequence numbers and key events. It draws a temporary marker locally and reports the position. Windows input is never applied. The packet format alone does not establish trusted sender identity for OS control.

[Marker authentication](../../backend/marker_auth.py) is a ColliderTalk extension. Both peers need version 2 of this extension. Each side uses a temporary Ed25519 key and checks the other person's public key fingerprint, the first 128 bits of its SHA-256 digest. Both fingerprints need an independent trust check. The viewer signs markers only after validating the sharer's signed invitation and matching the code. The sharer checks the viewer's signature and code before displaying a marker. The first valid marker proves possession of the viewer key. An invitation alone does not.

Invitations, detached proofs, receipts and revocations use directed TeamTalk type 4 messages. A signed marker binds the room, both user IDs, desktop session, a per-grant nonce, the viewer fingerprint, sharer public key, counter and marker bytes. Marker and proof can arrive in either order within two seconds. The sharer checks increasing counters. The viewer checks the sharer's signed receipt against the grant, sequence and counter. A plain UDP acknowledgement cannot confirm a signed marker. The sharer revokes locally even if the signed end notice cannot be delivered. The viewer also enforces local expiry. Signed sessions never downgrade automatically.

For a signed grant, the sharer signs the full RGB32 image digest with Ed25519, including the grant context, an increasing image counter, update timestamp, width and height. The viewer matches that signature to the SHA-256 digest of the reconstructed pixels, including all unchanged regions. It displays only complete verified snapshots after the user verifies the sharer's code. An older proof cannot replace a newer one. The receiver hides the image when its proof is eight seconds old or the grant ends. The counter and timer do not establish when a delayed image was captured.

The proof travels as a directed TeamTalk custom message. Only the selected viewer receives it. An earlier build without screen proofs cannot supply a verified image. After a signed grant the viewer requires signatures from that participant across desktop restarts until explicitly choosing unsigned viewing or leaving the channel. Ordinary viewing and legacy markers remain unsigned. This extension does not encrypt the connection or authorize Windows input. Tests cover changed invitations, receipts, revocations, stale proofs, grant replacement and focus during verification. Real NVDA speech and third-party interoperability remain untested.

Screen audio uses the separate media track. The test feeds generated 48 kHz stereo samples in uneven chunks, checks reception with the mic muted, rejects concurrent file playback and ignores callbacks after sharing stops. Tests simulate a missing or restarted screen reader, failed exclusion and a disappearing application. Excluding a screen reader can still capture calls, external speech engines or speech during a process change. Prefer one application. No test captures a physical screen, camera or microphone.

## Requirements before switching the application

The existing bindings declare 153 native function references. A replacement needs to cover the behavior actually used by the application and media bot. The experimental ABI cannot satisfy the existing ctypes bindings. Preserve the current UI and establish equivalent events for the Windows message loop, the worker queue and reconnect flow before switching providers.

Run the same scenarios against multiple existing server versions and configurations, with two participants, encrypted media, unreliable networks, device changes and administrator and non-administrator accounts. Compare voice latency, lost audio, event ordering, file integrity, announcements and keyboard focus. Test NVDA with the grid populated, incoming messages during text selection, a member leaving and reconnecting. Keep the full client in place until those checks pass. Review dependencies and redistribution terms separately before publishing.

## Portable native interface

The shared transport exposes ABI version 1 through ct_abi_version. The Python and JVM bindings check it before creating a session. The C header documents the UTF-8 JSON request/response ownership contract. The Android-facing bridge under native/android_bridge has been tested on a desktop JVM with local loopback traffic; Android compilation, native TLS trust, audio devices and TalkBack remain target validation work. See [multi-platform development](../../ports/README.md).
