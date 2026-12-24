package org.collidertalk.preview;

import android.media.AudioAttributes;
import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.AudioTrack;
import android.media.MediaRecorder;
import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayDeque;
import java.util.HashMap;
import java.util.Map;
import java.util.function.Consumer;

/** Bounded 48 kHz PCM device adapter. Transport operations stay on their own worker. */
final class MobileAudio implements AutoCloseable {
    private static final int RATE = 48000;
    private final Map<Integer, ArrayDeque<short[]>> streams = new HashMap<>();
    private final Consumer<String> error;
    private int samples, playbackGeneration, captureGeneration;
    private boolean deaf;
    private AudioTrack output;
    private AudioRecord input;
    private boolean playing, capturing;

    MobileAudio(Consumer<String> error) { this.error = error; }

    synchronized void profile(int next) {
        stopMic();
        stopPlayback();
        samples = next;
    }

    synchronized void deafen(boolean value) {
        deaf = value;
        if (value) {
            stopMic();
            stopPlayback();
        }
    }

    synchronized void packet(JSONObject packet) {
        if (deaf || samples <= 0) return;
        JSONArray pcm = packet.optJSONArray("pcm");
        if (pcm == null || (pcm.length() != samples && pcm.length() != samples * 2)) return;
        int user = packet.optInt("user_id");
        if (user <= 0) return;
        int stream = user + (packet.optBoolean("media") ? 4096 : 0);
        if (streams.size() >= 256 && !streams.containsKey(stream)) return;
        short[] data = new short[pcm.length()];
        for (int i = 0; i < data.length; i++) data[i] = (short) pcm.optInt(i);
        ArrayDeque<short[]> queue = streams.computeIfAbsent(stream, ignored -> new ArrayDeque<>());
        if (queue.size() == 5) queue.removeFirst();
        queue.addLast(data);
        if (!playing) {
            playing = true;
            int generation = ++playbackGeneration, frameSize = samples;
            new Thread(() -> playback(generation, frameSize), "ColliderTalk playback").start();
        }
    }

    /** Mix mono and stereo blocks without wrapping clipped PCM samples. */
    static short[] mix(int samples, Iterable<short[]> frames) {
        int[] sum = new int[samples * 2];
        for (short[] frame : frames) {
            if (frame == null) continue;
            boolean stereo = frame.length == samples * 2;
            for (int i = 0; i < samples; i++) {
                sum[i * 2] += frame[stereo ? i * 2 : i];
                sum[i * 2 + 1] += frame[stereo ? i * 2 + 1 : i];
            }
        }
        short[] mixed = new short[sum.length];
        for (int i = 0; i < sum.length; i++) mixed[i] = (short) Math.max(Short.MIN_VALUE, Math.min(Short.MAX_VALUE, sum[i]));
        return mixed;
    }

    private void playback(int generation, int frameSize) {
        AudioTrack track = null;
        try {
            int minimum = AudioTrack.getMinBufferSize(RATE, AudioFormat.CHANNEL_OUT_STEREO, AudioFormat.ENCODING_PCM_16BIT);
            if (minimum <= 0) throw new IllegalStateException("No 48 kHz output");
            track = new AudioTrack.Builder().setAudioAttributes(new AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
                    .setAudioFormat(new AudioFormat.Builder().setSampleRate(RATE).setChannelMask(AudioFormat.CHANNEL_OUT_STEREO)
                            .setEncoding(AudioFormat.ENCODING_PCM_16BIT).build())
                    .setBufferSizeInBytes(Math.max(minimum, frameSize * 4 * 3)).setTransferMode(AudioTrack.MODE_STREAM).build();
            synchronized (this) {
                if (generation != playbackGeneration || deaf) return;
                if (track.getState() != AudioTrack.STATE_INITIALIZED) throw new IllegalStateException("Output unavailable");
                output = track;
                track.play();
            }
            int silence = 0;
            while (true) {
                java.util.ArrayList<short[]> frames = new java.util.ArrayList<>();
                synchronized (this) {
                    if (generation != playbackGeneration || deaf) return;
                    var iterator = streams.values().iterator();
                    while (iterator.hasNext()) {
                        ArrayDeque<short[]> queue = iterator.next();
                        if (!queue.isEmpty()) frames.add(queue.removeFirst());
                        if (queue.isEmpty()) iterator.remove();
                    }
                    silence = frames.isEmpty() ? silence + frameSize : 0;
                    if (silence >= RATE / 2) { playing = false; return; }
                }
                short[] data = mix(frameSize, frames);
                int offset = 0;
                while (offset < data.length) {
                    int written = track.write(data, offset, data.length - offset, AudioTrack.WRITE_BLOCKING);
                    if (written <= 0) throw new IllegalStateException("Output stopped");
                    offset += written;
                }
            }
        } catch (RuntimeException failure) {
            synchronized (this) {
                if (generation == playbackGeneration && !deaf) error.accept("Voice output is unavailable.");
            }
        } finally {
            synchronized (this) {
                if (output == track) output = null;
                if (generation == playbackGeneration) playing = false;
            }
            if (track != null) track.release();
        }
    }

    synchronized boolean startMic(Consumer<short[]> deliver) {
        if (deaf || samples <= 0 || capturing) return false;
        capturing = true;
        int generation = ++captureGeneration, frameSize = samples;
        new Thread(() -> capture(generation, frameSize, deliver), "ColliderTalk microphone").start();
        return true;
    }

    private void capture(int generation, int frameSize, Consumer<short[]> deliver) {
        AudioRecord record = null;
        try {
            int minimum = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT);
            if (minimum <= 0) throw new IllegalStateException("No 48 kHz input");
            record = new AudioRecord(MediaRecorder.AudioSource.VOICE_COMMUNICATION, RATE, AudioFormat.CHANNEL_IN_MONO,
                    AudioFormat.ENCODING_PCM_16BIT, Math.max(minimum, frameSize * 2 * 3));
            synchronized (this) {
                if (generation != captureGeneration || deaf) return;
                if (record.getState() != AudioRecord.STATE_INITIALIZED) throw new IllegalStateException("Input unavailable");
                input = record;
                record.startRecording();
            }
            while (true) {
                short[] frame = new short[frameSize];
                int offset = 0;
                while (offset < frame.length) {
                    int read = record.read(frame, offset, frame.length - offset, AudioRecord.READ_BLOCKING);
                    if (read <= 0) throw new IllegalStateException("Input stopped");
                    offset += read;
                }
                synchronized (this) {
                    if (generation != captureGeneration || deaf) return;
                    deliver.accept(frame);
                }
            }
        } catch (RuntimeException failure) {
            synchronized (this) {
                if (generation == captureGeneration && !deaf) error.accept("Microphone is unavailable. It has been muted.");
            }
        } finally {
            synchronized (this) {
                if (input == record) input = null;
                if (generation == captureGeneration) capturing = false;
            }
            if (record != null) record.release();
        }
    }

    synchronized void stopMic() {
        ++captureGeneration;
        capturing = false;
        if (input != null) {
            try { input.stop(); } catch (IllegalStateException ignored) { }
            input = null;
        }
    }

    private synchronized void stopPlayback() {
        ++playbackGeneration;
        playing = false;
        streams.clear();
        if (output != null) {
            try { output.pause(); output.flush(); output.stop(); } catch (IllegalStateException ignored) { }
            output = null;
        }
    }

    @Override public synchronized void close() { profile(0); }
}
