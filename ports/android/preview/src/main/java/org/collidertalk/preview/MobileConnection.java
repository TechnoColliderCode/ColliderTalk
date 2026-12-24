package org.collidertalk.preview;

import org.collidertalk.transport.TransportSession;
import org.json.JSONException;
import org.json.JSONObject;
import org.json.JSONArray;

import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import java.util.function.Consumer;

/** A single worker owns the shared transport and serializes every request. */
final class MobileConnection implements AutoCloseable {
    private final ScheduledExecutorService worker = Executors.newSingleThreadScheduledExecutor();
    private final Consumer<JSONObject> events;
    private final Consumer<JSONObject> voicePackets;
    private final Consumer<String> failure;
    private volatile boolean closed;
    private volatile boolean transmitting;
    private final ArrayBlockingQueue<short[]> outgoing = new ArrayBlockingQueue<>(3);
    private final VoiceState voice = new VoiceState();
    private boolean udpReady;
    private TransportSession session;
    private int commandId;

    MobileConnection(Consumer<JSONObject> events, Consumer<String> failure) {
        this(events, failure, packet -> { });
    }

    MobileConnection(Consumer<JSONObject> events, Consumer<String> failure, Consumer<JSONObject> voicePackets) {
        this.events = events;
        this.failure = failure;
        this.voicePackets = voicePackets;
    }

    void connect(String host, int tcpPort, int udpPort, boolean tls, String nickname,
                 String username, String password) {
        submit(() -> {
            session = new TransportSession();
            JSONObject greeting = request(object("op", "connect", "host", host, "port", tcpPort, "tls", tls))
                    .getJSONObject("result").getJSONObject("fields");
            event(object("event", "teamtalk", "fields", object("userid", greeting.optInt("userid"))));
            try {
                request(object("op", "open_voice", "port", udpPort));
                udpReady = true;
            } catch (Exception ignored) { udpReady = false; }
            send("login", object("nickname", nickname, "username", username, "password", password,
                    "clientname", "ColliderTalk (Android)", "version", 100, "protocol", "5.14"));
            worker.scheduleWithFixedDelay(this::poll, 0, 1, TimeUnit.MILLISECONDS);
        });
    }

    void join(int channel, String password) {
        submit(() -> send("join", object("chanid", channel, "password", password)));
    }

    void leave() {
        submit(() -> send("leave", new JSONObject()));
    }

    void transmit(boolean enabled) {
        transmitting = enabled;
        outgoing.clear();
    }

    void captured(short[] samples) {
        if (closed || !transmitting) return;
        if (!outgoing.offer(samples)) {
            outgoing.poll();
            outgoing.offer(samples);
        }
    }

    void message(int channel, int user, String text) {
        submit(() -> {
            StringBuilder part = new StringBuilder();
            int bytes = 0;
            for (int offset = 0; offset < text.length();) {
                int codepoint = text.codePointAt(offset);
                int width = codepoint <= 0x7f ? 1 : codepoint <= 0x7ff ? 2 : codepoint <= 0xffff ? 3 : 4;
                if (bytes + width > 480) {
                    messagePart(channel, user, part.toString(), true);
                    part.setLength(0);
                    bytes = 0;
                }
                part.appendCodePoint(codepoint);
                bytes += width;
                offset += Character.charCount(codepoint);
            }
            messagePart(channel, user, part.toString(), false);
        });
    }

    private void messagePart(int channel, int user, String text, boolean more) throws JSONException {
        JSONObject fields = object("content", text, "more", more, "type", user == 0 ? 2 : 1);
        fields.put(user == 0 ? "chanid" : "destuserid", user == 0 ? channel : user);
        send("message", fields);
    }

    private void send(String name, JSONObject fields) throws JSONException {
        fields.put("id", ++commandId);
        request(object("op", "send", "command", name, "fields", fields));
    }

    private void poll() {
        if (closed || session == null) return;
        try {
            JSONObject frame = request(object("op", "poll")).optJSONObject("result");
            if (frame != null && !closed) event(frame);
            if (udpReady && voice.samples() > 0 && !closed) {
                for (int i = 0; i < 8; i++) {
                    JSONObject packet = request(object("op", "receive_voice")).optJSONObject("result");
                    if (packet == null) break;
                    if (packet.has("pcm")) voicePackets.accept(packet);
                }
                short[] pcm;
                while (transmitting && voice.canTransmit() && (pcm = outgoing.poll()) != null) {
                    if (pcm.length != voice.samples()) continue;
                    JSONArray data = new JSONArray();
                    for (short sample : pcm) data.put(sample);
                    if (transmitting && !closed) request(object("op", "send_voice", "pcm", data));
                }
            }
        } catch (Exception error) {
            fail(error);
        }
    }

    private void event(JSONObject frame) throws JSONException {
        int oldSamples = voice.samples(), oldChannel = voice.channel();
        boolean oldPermission = voice.canTransmit();
        voice.update(frame);
        events.accept(frame);
        if (oldSamples != voice.samples() || oldChannel != voice.channel() || oldPermission != voice.canTransmit()) {
            if (oldSamples != voice.samples() || oldChannel != voice.channel() || !voice.canTransmit()) transmit(false);
            events.accept(object("event", "voice_state", "fields", object("samples", udpReady ? voice.samples() : 0,
                    "channel", voice.channel(), "can_transmit", udpReady && voice.canTransmit())));
        }
    }

    private JSONObject request(JSONObject input) throws JSONException {
        JSONObject result = new JSONObject(session.request(input.toString()));
        if (result.has("error")) {
            throw new IllegalStateException(result.optString("error"));
        }
        return result;
    }

    static JSONObject object(Object... values) throws JSONException {
        JSONObject result = new JSONObject();
        for (int i = 0; i < values.length; i += 2) result.put((String) values[i], values[i + 1]);
        return result;
    }

    private interface Operation { void run() throws Exception; }

    private synchronized void submit(Operation operation) {
        if (closed) return;
        worker.execute(() -> {
            if (closed) return;
            try {
                operation.run();
            } catch (Exception | LinkageError error) {
                fail(error);
            }
        });
    }

    private void fail(Throwable reason) {
        if (!closed) failure.accept(reason instanceof LinkageError
                ? "The shared native transport could not be loaded."
                : "Connection failed or was lost. Check the server address, account and encryption settings.");
        close();
    }

    @Override
    public synchronized void close() {
        if (closed) return;
        closed = true;
        transmit(false);
        worker.execute(() -> {
            if (session != null) {
                session.close();
                session = null;
            }
        });
        worker.shutdown();
    }
}
