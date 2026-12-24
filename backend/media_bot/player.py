"""PCM audio player for the media bot.

Decodes a track with ffmpeg to 48 kHz stereo 16-bit PCM and injects 20 ms
frames into the selected PCM sink or the regular TeamTalk audio mixer.
No virtual audio cable (VAC / VB-Cable) is needed.
"""

import ctypes
import os
import queue
import subprocess
import tempfile
import threading
import time

import numpy as np

import config
from screen_recorder import find_ffmpeg
import windows_media

SAMPLE_RATE = 48000
CHANNELS = 2
FRAME_MS = 20
FRAME_SAMPLES = SAMPLE_RATE * FRAME_MS // 1000          # 960 samples per channel
FRAME_BYTES = FRAME_SAMPLES * CHANNELS * 2              # 3840 bytes
BLOCK_DURATION = FRAME_MS / 1000.0
# Keep a small buffer of audio queued in TeamTalk's input queue. Feeding at
# exact real time can underrun on small thread/sleep delays and make the
# audio stutter. TeamTalk allows up to 3 seconds of queued input.
TARGET_LEAD = 0.5
MAX_INJECT_FAIL = 4.0

STREAMTYPE_VOICE = 0x00000001
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


class AudioPlayer:
    def __init__(self, get_tt=None, log=None, inject=None, pcm_sink=None):
        self._pcm_sink = pcm_sink
        self._block_type = self._insert = None
        if pcm_sink is None:
            try:
                from TeamTalk5 import AudioBlock, _InsertAudioBlock
                self._block_type, self._insert = AudioBlock, _InsertAudioBlock
            except (ImportError, OSError):
                pass
        self._get_tt = get_tt
        self._inject = inject
        self._log = log or (lambda msg: None)
        self._lock = threading.RLock()
        # Separate lock for the audio thread's own proc cleanup. The audio
        # thread must never need self._lock while stop() holds it and waits
        # for the thread to exit.
        self._proc_lock = threading.Lock()
        self._gen = 0
        self._thread = None
        self._proc = None
        self._stop_evt = threading.Event()
        self._track = None
        self._paused = False
        self._volume = 50          # 0..250 %
        self._speed = 1.0          # 0.25..4.0
        self._crossfade = 0.0      # seconds
        self._base_pos = 0.0       # seconds already played before this run
        self._injected = 0         # samples injected in this run (per channel)
        self._stream_id = 0
        self._overlay_lock = threading.Lock()
        self._overlay_data = None        # numpy int16 interleaved stereo samples
        self._overlay_pos = 0
        self._overlay_done = None
        self._overlay_thread = None
        self._overlay_stop = threading.Event()
        self.on_finished = None
        self.on_error = None

    # ------------------------------------------------------------------ config
    def set_volume(self, percent):
        try:
            self._volume = max(0, min(250, int(round(float(percent)))))
        except Exception:
            pass

    def volume(self):
        return self._volume

    def set_speed(self, rate):
        try:
            rate = float(rate)
        except Exception:
            return
        rate = max(0.25, min(4.0, rate))
        with self._lock:
            changed = abs(rate - self._speed) > 0.001
            self._speed = rate
            if changed and self._track is not None and not self._paused:
                pos = self.position()
                self._restart_locked(pos)
            elif changed and self._paused and self._track is not None:
                self.set_position(pos=self.position())

    def speed(self):
        return self._speed

    def set_crossfade(self, seconds):
        try:
            self._crossfade = max(0.0, min(30.0, float(seconds or 0)))
        except Exception:
            self._crossfade = 0.0

    def set_position(self, pos):
        self._base_pos = max(0.0, float(pos or 0))

    # ------------------------------------------------------------------ state
    def current_track(self):
        return self._track

    def is_paused(self):
        return self._paused and self._track is not None

    def is_playing(self):
        t = self._thread
        return bool(self._track is not None and t is not None and t.is_alive() and not self._paused)

    def position(self):
        return self._base_pos + (self._injected * self._speed / float(SAMPLE_RATE))

    def duration(self, track=None):
        track = track or self._track or {}
        try:
            d = track.get("duration")
            return float(d) if d else 0.0
        except Exception:
            return 0.0

    # ------------------------------------------------------------------ control
    def play(self, track, start_sec=0.0, keep_speed=True):
        """Start playing a track (replaces the current one)."""
        with self._lock:
            self._stop_locked()
            self._stop_overlay_only()
            self._track = track
            self._paused = False
            self._base_pos = max(0.0, float(start_sec or 0.0))
            self._start_locked()

    def stop(self):
        with self._lock:
            self._stop_locked()
            self._clear_overlay()
            self._track = None
            self._paused = False
            self._base_pos = 0.0
            self._injected = 0

    # ------------------------------------------------------------------ overlay
    def _clear_overlay(self):
        self._overlay_stop.set()
        thread = self._overlay_thread
        self._overlay_thread = None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=0.5)
        with self._overlay_lock:
            self._overlay_data = None
            self._overlay_pos = 0
            self._overlay_done = None
        self._overlay_stop = threading.Event()

    def _decode_overlay(self, path):
        ffmpeg = find_ffmpeg()
        if not ffmpeg or not path or not os.path.isfile(path):
            return None
        try:
            res = subprocess.run(
                [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-i", path,
                 "-f", "s16le", "-ac", str(CHANNELS), "-ar", str(SAMPLE_RATE), "-"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60,
                creationflags=CREATE_NO_WINDOW)
            data = np.frombuffer(res.stdout, dtype="<i2")
            if data.size < 2:
                return None
            return data
        except Exception as exc:
            self._log(f"[overlay] {exc}")
            return None

    def play_overlay_file(self, path, on_done=None):
        """Play a short sound over the current music (or alone when idle)."""
        data = self._decode_overlay(path)
        if data is None:
            if on_done:
                try:
                    on_done()
                except Exception:
                    pass
            return False
        with self._overlay_lock:
            self._overlay_data = data
            self._overlay_pos = 0
            self._overlay_done = on_done
        self._overlay_stop = threading.Event()
        thread = self._thread
        running = bool(self._track is not None and thread is not None and thread.is_alive() and not self._paused)
        if not running:
            self._start_overlay_only()
        return True

    def _mix_overlay(self, samples):
        """Mix pending overlay samples into float32 stereo samples."""
        with self._overlay_lock:
            data = self._overlay_data
            if data is None:
                return samples
            pos = self._overlay_pos
            need = samples.size
            available = data.size - pos
            if available <= 0:
                self._overlay_data = None
                self._overlay_pos = 0
                cb = self._overlay_done
                self._overlay_done = None
                return samples
            take = min(need, available)
            chunk = data[pos:pos + take].astype(np.float32)
            samples[:take] += chunk
            self._overlay_pos = pos + take
            if self._overlay_pos >= data.size:
                self._overlay_data = None
                self._overlay_pos = 0
                cb = self._overlay_done
                self._overlay_done = None
                if cb:
                    threading.Thread(target=cb, daemon=True).start()
        return samples

    def _start_overlay_only(self):
        self._stop_overlay_only()
        self._overlay_stop = threading.Event()
        thread = threading.Thread(target=self._run_overlay_only, daemon=True, name="MediaBotOverlay")
        self._overlay_thread = thread
        thread.start()

    def _stop_overlay_only(self):
        thread = self._overlay_thread
        self._overlay_thread = None
        if thread is not None and thread is not threading.current_thread():
            try:
                self._overlay_stop.set()
            except Exception:
                pass
            thread.join(timeout=0.5)

    def _run_overlay_only(self):
        stop_evt = self._overlay_stop
        stream_id = self._stream_id + 1000
        sample_index = 0
        start_time = None
        frames = 0
        try:
            while not stop_evt.is_set():
                with self._overlay_lock:
                    data = self._overlay_data
                    if data is None:
                        break
                    pos = self._overlay_pos
                    if pos >= data.size:
                        self._overlay_data = None
                        cb = self._overlay_done
                        self._overlay_done = None
                        if cb:
                            threading.Thread(target=cb, daemon=True).start()
                        break
                    chunk = data[pos:pos + FRAME_SAMPLES * CHANNELS].astype(np.float32)
                    self._overlay_pos = pos + chunk.size
                samples = np.zeros(FRAME_SAMPLES * CHANNELS, dtype=np.float32)
                samples[:chunk.size] += chunk
                samples = np.clip(samples, -32768, 32767).astype("<i2")
                pcm = samples.tobytes()
                raw_buf = ctypes.create_string_buffer(pcm, len(pcm))
                block = None
                if self._block_type is not None:
                    block = self._block_type()
                    block.nStreamID = stream_id
                    block.nSampleRate = SAMPLE_RATE
                    block.nChannels = CHANNELS
                    block.lpRawAudio = ctypes.cast(raw_buf, ctypes.c_void_p)
                    block.nSamples = FRAME_SAMPLES
                    block.uSampleIndex = sample_index
                    block.uStreamTypes = STREAMTYPE_VOICE
                now = time.monotonic()
                if start_time is None:
                    start_time = now
                due = start_time + frames * BLOCK_DURATION - TARGET_LEAD
                while not stop_evt.is_set():
                    wait = due - time.monotonic()
                    if wait <= 0:
                        break
                    stop_evt.wait(min(wait, 0.02))
                frames += 1
                ok = False
                while not stop_evt.is_set():
                    try:
                        ok = self._do_inject(block, raw_buf)
                    except Exception:
                        ok = False
                    if ok:
                        break
                    stop_evt.wait(0.005)
                if not ok:
                    break
                sample_index += FRAME_SAMPLES
        except Exception as exc:
            self._log(f"[overlay] {exc}")
        finally:
            with self._overlay_lock:
                if self._overlay_data is None:
                    self._overlay_pos = 0

    def pause(self):
        with self._lock:
            if self._track is None or self._paused:
                return False
            pos = self.position()
            self._stop_locked()
            self._base_pos = pos
            self._injected = 0
            self._paused = True
            return True

    def resume(self):
        with self._lock:
            if self._track is None or not self._paused:
                return False
            self._paused = False
            self._start_locked()
            return True

    def seek(self, seconds):
        with self._lock:
            if self._track is None:
                return False
            pos = max(0.0, float(seconds or 0.0))
            dur = self.duration()
            if dur > 0:
                pos = min(pos, max(0.0, dur - 0.5))
            self._base_pos = pos
            self._injected = 0
            if not self._paused:
                self._restart_locked(pos)
            return True

    def seek_relative(self, delta):
        return self.seek(self.position() + float(delta or 0.0))

    # ------------------------------------------------------------------ internal
    def _restart_locked(self, pos):
        self._stop_locked()
        self._base_pos = max(0.0, float(pos or 0.0))
        self._start_locked()

    def _reset_audio_input(self):
        """Drop any audio still buffered in TeamTalk's input queue.

        A new stream ID replaces the old input stream (TeamTalk discards
        its queued audio). One 20 ms silent frame closes the old stream
        cleanly so stop, pause, seek and track changes are immediate.
        """
        if self._pcm_sink is not None:
            self._pcm_sink.clear()
            return
        if self._block_type is None:
            return
        try:
            self._stream_id = (self._stream_id + 1) or 1
            stream_id = self._stream_id
            pcm = b"\x00" * FRAME_BYTES
            raw_buf = ctypes.create_string_buffer(pcm, len(pcm))
            block = self._block_type()
            block.nStreamID = stream_id
            block.nSampleRate = SAMPLE_RATE
            block.nChannels = CHANNELS
            block.lpRawAudio = ctypes.cast(raw_buf, ctypes.c_void_p)
            block.nSamples = FRAME_SAMPLES
            block.uSampleIndex = 0
            block.uStreamTypes = STREAMTYPE_VOICE
            self._do_inject(block, raw_buf)
            tt = self._get_tt() if self._get_tt else None
            if self._inject is None and tt is not None and self._insert is not None:
                try:
                    self._insert(tt._tt, None)
                except Exception:
                    pass
        except Exception:
            pass

    def _stop_locked(self):
        self._gen += 1
        gen = self._gen
        self._stop_evt.set()
        proc = self._proc
        thread = self._thread
        was_active = bool(proc is not None or thread is not None or self._injected > 0)
        self._proc = None
        self._thread = None
        if proc is not None:
            try:
                proc.kill()
            except Exception:
                pass
            try:
                proc.stdout.close()
            except Exception:
                pass
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.0)
        self._injected = 0
        self._stop_evt = threading.Event()
        self._gen = gen  # keep the generation counter monotonic
        if was_active:
            self._reset_audio_input()

    def _start_locked(self):
        track = self._track
        if not track:
            return
        self._gen += 1
        gen = self._gen
        self._stop_evt = threading.Event()
        thread = threading.Thread(
            target=self._run, args=(gen, track, self._base_pos, self._speed),
            daemon=True, name="MediaBotAudio")
        self._thread = thread
        thread.start()

    def _ffmpeg_cmd(self, track, start_sec, speed, windows_pcm=False):
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            raise RuntimeError("ffmpeg was not found.")
        cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin"]
        if windows_pcm:
            cmd += ["-protocol_whitelist", "pipe", "-format_whitelist", "wav", "-f", "wav"]
        elif self._pcm_sink is not None:
            # Independent bot playback accepts only locally selected audio.
            cmd += ["-protocol_whitelist", "file,pipe", "-format_whitelist",
                    "wav,mp3,flac,mov,mp4,m4a,3gp,3g2,mj2,ogg,aac"]
        headers = track.get("headers") or {}
        if headers:
            lines = "".join(f"{k}: {v}\r\n" for k, v in headers.items() if k and v)
            if lines:
                cmd += ["-headers", lines]
        url = str(track.get("url") or "")
        if not url:
            raise RuntimeError("No URL for track.")
        if url.startswith("-"):
            url = "file:" + url
        if url.lower().startswith(("http://", "https://")):
            # Keep network streams alive through short server hiccups.
            cmd += ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5"]
        if start_sec and start_sec > 0.05 and not windows_pcm:
            cmd += ["-ss", f"{start_sec:.3f}"]
        cmd += ["-i", "pipe:0" if windows_pcm else url, "-vn", "-f", "s16le",
                "-ac", str(CHANNELS), "-ar", str(SAMPLE_RATE)]
        filters = []
        rate = speed
        # atempo accepts 0.5..2.0 per instance on most builds; chain when needed.
        while rate > 2.0:
            filters.append("atempo=2.0")
            rate /= 2.0
        while rate < 0.5:
            filters.append("atempo=0.5")
            rate /= 0.5
        if abs(rate - 1.0) > 0.001:
            filters.append(f"atempo={rate:.4f}")
        if filters:
            cmd += ["-af", ",".join(filters)]
        cmd += ["-"]
        return cmd

    def _do_inject(self, block, raw_buf):
        if self._pcm_sink is not None:
            return self._pcm_sink.offer(raw_buf.raw)
        if self._inject is not None:
            return bool(self._inject(block))
        tt = self._get_tt() if self._get_tt else None
        if tt is None or self._insert is None:
            return False
        return bool(self._insert(tt._tt, ctypes.byref(block)))

    @staticmethod
    def _ffmpeg_error_line(err_file):
        try:
            err_file.seek(0)
            data = err_file.read()[-4000:].decode("utf-8", "replace")
            lines = [ln.strip() for ln in data.splitlines() if ln.strip()]
            return lines[-1] if lines else ""
        except Exception:
            return ""

    def _run(self, gen, track, start_sec, speed):
        proc = None
        decoder = None
        err_file = None
        finished_normally = False
        try:
            native = None
            if self._pcm_sink is not None:
                native = windows_media.audio_command(track.get("url") or "", start_sec)
            cmd = self._ffmpeg_cmd(track, start_sec, speed, windows_pcm=bool(native))
            err_file = tempfile.TemporaryFile()
            if native:
                decoder = subprocess.Popen(native, stdout=subprocess.PIPE, stderr=err_file,
                                           stdin=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW)
            proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=err_file,
                stdin=decoder.stdout if decoder else subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW)
            if decoder:
                decoder.stdout.close()
            with self._proc_lock:
                if gen != self._gen:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                    return
                self._proc = proc
                self._stream_id = (self._stream_id + 1) or 1
                stream_id = self._stream_id
            fade = max(0.0, self._crossfade)
            dur = self.duration(track)
            start_timeline = start_sec
            start_time = None
            frames_injected = 0
            sample_index = 0
            while True:
                if gen != self._gen or self._stop_evt.is_set():
                    break
                try:
                    frame = proc.stdout.read(FRAME_BYTES)
                except Exception:
                    frame = b""
                if not frame:
                    if gen != self._gen or self._stop_evt.is_set():
                        break
                    rc = proc.poll()
                    if rc is None:
                        try:
                            rc = proc.wait(timeout=1.5)
                        except Exception:
                            rc = None
                    if rc is not None and rc != 0:
                        detail = self._ffmpeg_error_line(err_file) or f"FFmpeg stopped with code {rc}."
                        raise RuntimeError(detail)
                    if decoder and decoder.wait(timeout=3):
                        raise RuntimeError("Windows Media Foundation could not finish decoding the file.")
                    finished_normally = True
                    break
                if len(frame) < FRAME_BYTES:
                    frame = frame + b"\x00" * (FRAME_BYTES - len(frame))
                # Volume (and optional fade in / fade out)
                samples = np.frombuffer(frame, dtype="<i2").astype(np.float32)
                gain = self._volume / 100.0
                if gain != 1.0:
                    samples = samples * gain
                if fade > 0.0 and dur > 0.0 and dur > fade * 2:
                    # Fade out near the end of finite tracks (no fade-in).
                    t0 = start_timeline + sample_index * speed / float(SAMPLE_RATE)
                    n = FRAME_SAMPLES
                    times = t0 + (np.arange(n, dtype=np.float32) * speed / SAMPLE_RATE)
                    env = np.clip((dur - times) / fade, 0.0, 1.0)
                    samples = samples * np.repeat(env, CHANNELS)
                samples = self._mix_overlay(samples)
                samples = np.clip(samples, -32768, 32767).astype("<i2")
                pcm = samples.tobytes()
                raw_buf = ctypes.create_string_buffer(pcm, len(pcm))
                if self._block_type is not None:
                    block = self._block_type()
                    block.nStreamID = stream_id
                    block.nSampleRate = SAMPLE_RATE
                    block.nChannels = CHANNELS
                    block.lpRawAudio = ctypes.cast(raw_buf, ctypes.c_void_p)
                    block.nSamples = FRAME_SAMPLES
                    block.uSampleIndex = sample_index
                    block.uStreamTypes = STREAMTYPE_VOICE
                else:
                    block = None
                # Keep TARGET_LEAD seconds of audio queued ahead in
                # TeamTalk. The first frames fill the queue in a burst, then
                # we pace at real time. This prevents input underruns that
                # cause stutter/glitches on the listening side.
                now = time.monotonic()
                if start_time is None:
                    start_time = now
                due = start_time + frames_injected * BLOCK_DURATION - TARGET_LEAD
                while True:
                    wait = due - time.monotonic()
                    if wait <= 0 or gen != self._gen or self._stop_evt.is_set():
                        break
                    self._stop_evt.wait(min(wait, 0.02))
                if gen != self._gen or self._stop_evt.is_set():
                    break
                # Insert the frame. TeamTalk returns False when its input
                # queue is full or temporarily unavailable; retry the same
                # frame instead of dropping audio.
                fail_since = None
                ok = False
                while gen == self._gen and not self._stop_evt.is_set():
                    try:
                        ok = self._do_inject(block, raw_buf)
                    except Exception:
                        ok = False
                    if ok:
                        break
                    t_fail = time.monotonic()
                    if fail_since is None:
                        fail_since = t_fail
                    elif t_fail - fail_since > MAX_INJECT_FAIL:
                        raise RuntimeError("TeamTalk rejected the audio stream.")
                    self._stop_evt.wait(0.005)
                if gen != self._gen or self._stop_evt.is_set():
                    break
                sample_index += FRAME_SAMPLES
                frames_injected += 1
                self._injected = sample_index
        except Exception as exc:
            self._log(f"[player] {exc}")
            if self.on_error:
                try:
                    self.on_error(track, str(exc))
                except Exception:
                    pass
        finally:
            if proc is not None:
                try:
                    proc.kill()
                except Exception:
                    pass
                try:
                    proc.stdout.close()
                except Exception:
                    pass
            if decoder is not None:
                if decoder.poll() is None:
                    decoder.kill()
                decoder.wait()
                decoder.stdout.close()
            with self._proc_lock:
                if self._proc is proc:
                    self._proc = None
            if err_file is not None:
                try:
                    err_file.close()
                except Exception:
                    pass
            if finished_normally and gen == self._gen and not self._stop_evt.is_set():
                # Let the buffered tail of the track play before advancing.
                self._stop_evt.wait(TARGET_LEAD)
            if finished_normally and gen == self._gen and not self._stop_evt.is_set():
                cb = self.on_finished
                if cb:
                    try:
                        cb(track)
                    except Exception as exc:
                        self._log(f"[player] finish callback error: {exc}")
