package org.collidertalk.transport;

import java.nio.charset.StandardCharsets;
import java.util.Objects;

/** Owns a shared Rust TeamTalk session. Run all blocking requests on a worker. */
public final class TransportSession implements AutoCloseable {
    private static final int ABI_VERSION = 1;
    static {
        System.loadLibrary("collider_transport");
        System.loadLibrary("collider_transport_jni");
    }

    private long handle;

    public TransportSession() {
        if (nativeVersion() != ABI_VERSION) {
            throw new IllegalStateException("Incompatible ColliderTalk transport ABI.");
        }
        handle = nativeCreate();
        if (handle == 0) {
            throw new IllegalStateException("Could not create transport session.");
        }
    }

    /** The native JSON response contains either result or error. */
    public synchronized String request(String json) {
        if (handle == 0) throw new IllegalStateException("Transport session is closed.");
        byte[] input = Objects.requireNonNull(json, "json").getBytes(StandardCharsets.UTF_8);
        return new String(nativeRequest(handle, input), StandardCharsets.UTF_8);
    }

    @Override
    public synchronized void close() {
        if (handle != 0) {
            nativeClose(handle);
            handle = 0;
        }
    }

    private static native int nativeVersion();
    private static native long nativeCreate();
    private static native byte[] nativeRequest(long handle, byte[] request);
    private static native void nativeClose(long handle);
}
