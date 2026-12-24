# Android development

The Android client should share the Rust transport protocol and codec code with desktop clients. Use a native Kotlin Android UI (Compose with meaningful semantics or standard accessible Views), Android audio/foreground service and permission APIs, and the small JNI bridge in native/android_bridge. The Java API is callable from Kotlin and owns an opaque transport session. Blocking requests must run on a dedicated worker; never block TalkBack navigation or the UI thread.

## Shared interface

Build the same native/collider_transport crate for Android's desired ABI. Android NDK and SDK tooling are needed, and a correctly built OpenSSL/native-tls path with verified Android trust anchors is an essential portability requirement. Cross-compilation and certificate validation on Android have not yet been qualified. Do not lower certificate validation to make the build connect.

After producing libcollider_transport.so for a specific ABI, configure native/android_bridge with the NDK toolchain, matching ANDROID_ABI and ANDROID_PLATFORM, and COLLIDER_TRANSPORT_LIBRARY pointing to that exact library. For example, with Android Studio's NDK already installed and an arm64 Rust build available:

```sh
cmake -S native/android_bridge -B build/android-arm64-bridge \
  -DCMAKE_TOOLCHAIN_FILE="$ANDROID_NDK_HOME/build/cmake/android.toolchain.cmake" \
  -DANDROID_ABI=arm64-v8a -DANDROID_PLATFORM=android-26 \
  -DCOLLIDER_TRANSPORT_LIBRARY=/absolute/path/to/arm64/libcollider_transport.so
cmake --build build/android-arm64-bridge
```

Include both libcollider_transport.so and libcollider_transport_jni.so for each supported ABI in the future Android app's jniLibs or externalNativeBuild output. Add native/android_bridge/src/main/java as a Java/Kotlin source directory. No app identifier, signing key or app-store configuration is chosen here.

The JNI adapter is already tested on a host JVM with a local loopback server, UTF-8 Unicode including supplementary characters, native response ownership, invalid-input errors, ABI version and close behavior:

```sh
python ports/desktop/build_native.py
python native/android_bridge/tests/run_host.py
```

The API uses JSON operations documented in native/collider_transport/README.md. Use the same command and event semantics as the desktop IndependentSession adapter; high-level roster, reconnect, moderation and UI state still need a shared or matching mobile implementation.

Android needs actual TalkBack testing on a device, runtime microphone/camera permissions, media projection consent on each sharing session, foreground ongoing-call controls, audio focus, a user-controlled default-muted microphone and secure Keystore-backed account persistence. Never silently capture other applications or screen-reader speech. See the shared [feature parity checklist](../README.md).
