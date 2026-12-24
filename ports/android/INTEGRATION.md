# Integrating the shared independent transport into ColliderTalk-Android

The production Android frontend lives at [TechnoColliderCode/ColliderTalk-Android](https://github.com/TechnoColliderCode/ColliderTalk-Android). The desktop repository owns the common Rust transport, codec implementation and Java JNI boundary. Use a pinned source checkout so Josepher can update the shared transport independently of UI work.

## Add the library

From a checkout of the dedicated Android repository, add this repository as a submodule (or use an existing sibling checkout and adjust the path):

```sh
git submodule add https://github.com/TechnoColliderCode/ColliderTalk.git shared/collidertalk
```

Pin the gitlink to a reviewed shared transport commit. Add the Android library plugin declaration in the root `build.gradle`, matching the existing Android application plugin version (8.7.3 in Android commit `e1507c5`):

```groovy
id 'com.android.library' version '8.7.3' apply false
```

In `settings.gradle`, include the shared module without changing the existing `:app` namespace or application identifier:

```groovy
include ':colliderTransport'
project(':colliderTransport').projectDir = file('shared/collidertalk/ports/android/transport')
```

In `app/build.gradle`, add the dependency while migrating the existing SDK call sites:

```groovy
implementation project(':colliderTransport')
```

Install the NDK, Rust targets, `cargo-ndk`, CMake, Ninja, Perl, GNU Make and Python as described in the [Android build guide](README.md). In CI, check out submodules recursively and provision these tools. Run `./gradlew :colliderTransport:assembleDebug` to build the library alone and run the shared `ports/android/check_aar.py` against the resulting AAR. The module packages the same transport, JNI and DSP libraries for `arm64-v8a` and `x86_64`, keeps the Java JNI class through shrinking and does not require a TeamTalk SDK key.

## Migrate the existing frontend incrementally

The Android repository at commit `e1507c5` has a saved-server home screen, channel and people views, call service, monitor and media bot. Keep those existing screens, semantics, theme, settings, permissions and navigation. The reference preview in this repository is solely a development harness. It can provide code examples for a serialized transport worker, audio device permission and focus, channel voice rights, UTF-8 message fragmentation, and separate message histories.

| Current Android code | Shared integration work |
| --- | --- |
| `ServerActivity.java` and `CallService.java` | Replace direct SDK connection, event and command calls through a session adapter. Use the native request API for connect, login, join, moderation and channel operations, and the existing Android audio/foreground service for device lifecycle. Preserve the call notification and explicit mute/deafen. |
| `MonitorManager.java` | Use an independent session per monitor, serialized requests and polling, existing monitor privacy settings and notification UI. |
| `com/parekoy/bot/ParekoyBot.java` and `MediaBotService.java` | Migrate bot account and channel operations, media PCM input and transfer requests to the shared transport with the existing bot settings and Android media providers. |
| `ServerStore.java`, `AddServerDialog.java`, `TTLink.java`, `SettingsUi.java` | Retain saved profiles, server entry forms, and link import. Add the independent WebLogin identity exchange and Keystore-backed optional remembered token before removing the SDK login path. |

The ABI contract and command details are documented in the [shared transport README](../../native/collider_transport/README.md). The Python `backend/independent_session.py` is a reference for command IDs, channel/roster projection, permission handling, file registration and cancellation. `native/android_bridge/src/main/java/org/collidertalk/transport/TransportSession.java` is the Java boundary. See `preview/src/main/java` for Android-side audio and session integration examples. Each native session must have one serialized worker, with all callbacks marshalled onto the UI thread and no blocking calls during TalkBack navigation.

Build the shared library as a separate milestone, then migrate the frontend against the independent API. Only remove `TeamTalk5.jar`, the vendor JNI libraries, the SDK download/registration build steps and the legacy API wrappers once the new implementation covers their existing callers. Keep a release gate until SDK-free APK verification, dependency licensing, real TalkBack navigation, foreground/background voice, file transfers, WebLogin, moderation and media interoperability pass. The native AAR does not contain a UI or replicate the original Java SDK classes.

## Verification

The shared [Android development workflow](https://github.com/TechnoColliderCode/ColliderTalk/actions/workflows/android-platforms.yml) builds the AAR and the isolated preview app, checks ELF architectures and 16 KiB load alignment, then runs local loopback and accessibility instrumentation tests. The dedicated project should run its own UI and service tests against the pinned transport. No live server, real microphone or camera is needed for the shared checks.
