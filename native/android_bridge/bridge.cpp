#include <jni.h>
#include <cstdint>
#include <cstring>
#include <limits>
#include <memory>
#include <new>
#include <vector>
#include "collider_transport.h"

namespace {
ct_session* session(jlong handle) {
    return reinterpret_cast<ct_session*>(static_cast<std::uintptr_t>(handle));
}

void raise(JNIEnv* env, const char* type, const char* message) {
    jclass cls = env->FindClass(type);
    if (cls != nullptr) {
        env->ThrowNew(cls, message);
        env->DeleteLocalRef(cls);
    }
}
}  // namespace

extern "C" JNIEXPORT jint JNICALL
Java_org_collidertalk_transport_TransportSession_nativeVersion(JNIEnv*, jclass) {
    return static_cast<jint>(ct_abi_version());
}

extern "C" JNIEXPORT jlong JNICALL
Java_org_collidertalk_transport_TransportSession_nativeCreate(JNIEnv*, jclass) {
    return static_cast<jlong>(reinterpret_cast<std::uintptr_t>(ct_new()));
}

extern "C" JNIEXPORT jbyteArray JNICALL
Java_org_collidertalk_transport_TransportSession_nativeRequest(
    JNIEnv* env, jclass, jlong handle, jbyteArray input) {
    if (handle == 0 || input == nullptr) {
        raise(env, "java/lang/IllegalStateException", "Transport session is closed or request is missing.");
        return nullptr;
    }
    try {
        const jsize length = env->GetArrayLength(input);
        std::vector<char> bytes(static_cast<std::size_t>(length) + 1, '\0');
        env->GetByteArrayRegion(input, 0, length, reinterpret_cast<jbyte*>(bytes.data()));
        if (env->ExceptionCheck()) return nullptr;
        // JNI modified UTF-8 is unsuitable for the TeamTalk protocol. The Java
        // caller supplies ordinary UTF-8 bytes; embedded NULs would truncate C input.
        if (std::memchr(bytes.data(), '\0', static_cast<std::size_t>(length))) {
            raise(env, "java/lang/IllegalArgumentException", "Transport request contains an embedded NUL.");
            return nullptr;
        }
        std::unique_ptr<char, decltype(&ct_free)> response(ct_request(session(handle), bytes.data()), &ct_free);
        if (!response) {
            raise(env, "java/lang/IllegalStateException", "Native transport returned no response.");
            return nullptr;
        }
        const auto size = std::strlen(response.get());
        if (size > static_cast<std::size_t>(std::numeric_limits<jsize>::max())) {
            raise(env, "java/lang/IllegalStateException", "Transport response is too large.");
            return nullptr;
        }
        jbyteArray output = env->NewByteArray(static_cast<jsize>(size));
        if (output != nullptr) {
            env->SetByteArrayRegion(output, 0, static_cast<jsize>(size),
                                   reinterpret_cast<const jbyte*>(response.get()));
        }
        return env->ExceptionCheck() ? nullptr : output;
    } catch (const std::bad_alloc&) {
        raise(env, "java/lang/OutOfMemoryError", "Could not allocate transport request.");
        return nullptr;
    } catch (...) {
        raise(env, "java/lang/IllegalStateException", "Native transport bridge failed.");
        return nullptr;
    }
}

extern "C" JNIEXPORT void JNICALL
Java_org_collidertalk_transport_TransportSession_nativeClose(JNIEnv*, jclass, jlong handle) {
    if (handle != 0) ct_close(session(handle));
}
