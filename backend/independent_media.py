"""Opt-in local media and camera sources. No device is queried at import time."""
from collections import deque
from pathlib import Path
import secrets
import threading
import time

import av
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from independent_desktop import Desktop
from independent_video import Decoder, Encoder
import windows_media
from backend.platforms.runtime import target


def decoded_frames(path, audio, video, token):
    """Prefer the Windows decoders. Retain compatibility for other media formats."""
    delivered = False
    if windows_media.executable():
        try:
            for kind, width, height, stamp, data in windows_media.frames(path, audio, video, token):
                delivered = True
                if kind == 1:
                    yield True, stamp, data
                else:
                    pixels = np.frombuffer(data, dtype=np.uint8).reshape(height, width, 4)
                    yield False, stamp, av.VideoFrame.from_ndarray(pixels, format="bgra")
            if delivered or token.is_set():
                return
        except (OSError, ValueError):
            if delivered or token.is_set():
                raise
    from external_media import frames
    yield from frames(path, audio, video, token)


class Media:
    def __init__(self, client):
        self.client = client
        self.desktop = Desktop(self)
        self.camera = self.player = self.desktop_audio = None
        self.pending_desktop_audio = None
        self.frames = {}
        self.decoders = {}
        self.send = deque(maxlen=12)
        self.next_frame = 0
        self.encoder = None
        self.stream = secrets.randbelow(255) + 1

    def allowed(self, right, stream):
        c = self.client
        cid = c.my_channel_id
        if not cid or not c.audio.active or c.closed.is_set():
            return False
        account = c.my_account_info()
        if account.get("user_type") != 2 and not account.get("user_rights", 0) & right:
            return False
        room = c.channel_details(cid)
        listed = room.get(c._streams[stream], ())
        if room.get("channel_type", 0) & 4:
            return c.my_user_id in listed or 4095 in listed
        return c.my_user_id not in listed

    def video(self, bgra, encoder, kind, token, cid):
        timestamp = int(time.monotonic() * 1000) & 0xffffffff
        parts = tuple(encoder.encode(bgra))
        if parts:
            self.send.append((cid, token, kind, timestamp, parts))

    def flush(self, session):
        for _ in range(4):
            try:
                cid, token, kind, timestamp, parts = self.send.popleft()
            except IndexError:
                break
            if cid != session.channel_id or token is None:
                continue
            if kind in (11, 13, 15):
                for body in parts:
                    if kind == 11 and (not self.desktop.session or self.desktop.stamp != timestamp):
                        break
                    session.send_media(kind, timestamp, body)
            elif kind in (19, 21):
                uid, sid = parts[:2]
                if kind == 19:
                    view, context = token
                    if (view is self.desktop.views.get(uid) and view.session == sid
                            and view.signer and view.signer.context == context and not view.signer.ended
                            and (context is None or time.monotonic() < view.signer.deadline)):
                        session.desktop_input_packet(*parts)
                elif kind == 21 and self.desktop.controller == uid and self.desktop.session == sid:
                    session.desktop_input_packet(*parts)
            elif kind == 7:
                if token is self.player or (token is self.desktop_audio and self.desktop.session
                                             and not token.error and token.is_running()):
                    session.send_media_audio(parts)
            else:
                for body in parts:
                    if token is not (self.camera if kind == 5 else self.player):
                        break
                    session.send_media(kind, timestamp, body)

    def receive(self, packet, now):
        uid, kind = packet["user_id"], packet["kind"]
        if kind not in (5, 9):
            return
        key = (uid, kind)
        if key not in self.decoders:
            if len(self.decoders) >= 12:
                return
            self.decoders[key] = Decoder()
        try:
            frame = self.decoders[key].feed(packet["body"])
        except (ValueError, av.error.FFmpegError):
            return
        if frame:
            new = uid not in self.frames
            self.frames[uid] = (now, frame)
            if new:
                self.client.window.server_page.voice_grid.refresh()

    def expire(self, now):
        for uid, view in list(self.desktop.views.items()):
            signer = view.signer
            if signer and signer.context and not signer.ended and now >= signer.deadline:
                self.desktop.end_viewer_grant(uid, view)
        if self.desktop.awaiting and now >= self.desktop.awaiting[3]:
            self.desktop.awaiting = None
            self.client.notice("Pointer not acknowledged. Ask the sharer to allow pointing.")
        if self.pending_desktop_audio is not None:
            channel, options = self.pending_desktop_audio
            if (channel != self.client.my_channel_id or not self.desktop.session or
                    not self.allowed(65536, 12) or self.desktop.source is None or self.desktop.source.error):
                self.pending_desktop_audio = None
            elif self.desktop.source.image is not None:
                self.pending_desktop_audio = None
                if not self.start_audio(*options):
                    self.client.notice("Desktop audio could not start. Screen sharing continues.")
        source = self.desktop_audio
        if source is not None:
            error = source.error
            if not self.desktop.session or not self.allowed(65536, 12):
                error = "Media sharing is no longer allowed."
            elif not source.is_running() or (not source.ready.is_set() and now > self.audio_deadline):
                error = error or "Audio capture unavailable."
            if error:
                self.stop_audio()
                self.client.notice(f"Desktop audio stopped. {error}")
            elif source.ready.is_set() and self.audio_deadline:
                self.audio_deadline = 0
                self.client.notice("Desktop audio sharing started.")
        stale = [uid for uid, (then, _) in self.frames.items() if uid and now - then > 2]
        for uid in stale:
            del self.frames[uid]
        for key in list(self.decoders):
            if now - self.decoders[key].updated > 2:
                del self.decoders[key]
        if stale:
            self.client.window.server_page.voice_grid.refresh()

    def forget(self, uid):
        # An open permission picker may now contain a stale or reused user ID.
        self.desktop.permission_generation += 1
        if self.desktop.controller == uid:
            self.desktop.revoke()
        if self.desktop.awaiting and self.desktop.awaiting[0] == uid:
            self.desktop.awaiting = None
        self.desktop.views.pop(uid, None)
        self.desktop.signed_views.discard(uid)
        self.frames.pop(uid, None)
        for kind in (5, 9):
            self.decoders.pop((uid, kind), None)

    def reset(self):
        self.stop_camera()
        self.stop_file()
        self.desktop.stop()
        self.send.clear()
        self.desktop.awaiting = None
        self.desktop.views.clear()
        self.desktop.signed_views.clear()
        self.frames.clear()
        self.decoders.clear()

    @staticmethod
    def devices():
        from PySide6.QtMultimedia import QMediaDevices
        return [dict(device_id=bytes(d.id()).hex(), name=d.description()) for d in QMediaDevices.videoInputs()]

    def start_camera(self, device):
        from PySide6.QtMultimedia import QCamera, QMediaCaptureSession, QMediaDevices, QVideoSink
        if not self.allowed(8192, 2):
            return False
        found = next((d for d in QMediaDevices.videoInputs() if bytes(d.id()).hex() == device), None)
        if found is None:
            return False
        self.stop_camera()
        self.stream = self.stream % 255 + 1
        self.encoder = Encoder(self.stream)
        session = QMediaCaptureSession(self.client.audio)
        camera = QCamera(found, session)
        sink = QVideoSink(session)
        session.setCamera(camera)
        session.setVideoSink(sink)
        self.camera = session
        sink.videoFrameChanged.connect(lambda frame: self.camera_frame(session, frame))
        camera.errorOccurred.connect(lambda *_: self.camera_error(session))
        camera.start()
        return self.camera is session

    def camera_error(self, session):
        if self.camera is session:
            self.stop_camera()
            self.client.notice("Camera stopped. Check device access.")
            self.client.window.server_page.voice_grid.refresh()

    def camera_frame(self, session, frame):
        now = time.monotonic()
        if session is not self.camera or now < self.next_frame or not frame.isValid():
            return
        self.next_frame = now + .1
        if not self.allowed(8192, 2):
            self.stop_camera()
            return
        image = frame.toImage().scaled(320, 240, Qt.AspectRatioMode.IgnoreAspectRatio,
                                      Qt.TransformationMode.SmoothTransformation)
        image = image.convertToFormat(QImage.Format.Format_RGB32)
        if image.isNull():
            return
        data = bytes(image.constBits())
        self.frames[0] = (now, dict(width=320, height=240, bytes=data))
        try:
            self.video(np.frombuffer(data, np.uint8).reshape(240, 320, 4), self.encoder, 5,
                       session, self.client.my_channel_id)
        except (ValueError, av.error.FFmpegError):
            self.camera_error(session)

    def stop_camera(self):
        session, self.camera = self.camera, None
        self.frames.pop(0, None)
        if session is not None:
            session.camera().stop()
            session.deleteLater()
            self.encoder = None
            bar = self.client.window.server_page.control_bar
            bar.camera_btn.setChecked(False)
            bar._style_camera()
            bar.camera_btn.setAccessibleDescription("Camera off")

    def stop_audio(self):
        self.pending_desktop_audio = None
        source, self.desktop_audio = self.desktop_audio, None
        if source is not None:
            source.stop()

    def start_audio(self, volume, mode, target_pid, exclude_screen_reader):
        if (not self.desktop.session or self.player or self.desktop_audio or self.pending_desktop_audio
                or not self.allowed(65536, 12) or mode not in ("application", "desktop")
                or (mode == "application" and not target_pid)):
            return False
        cid = self.client.my_channel_id
        if self.desktop.source is not None and self.desktop.source.image is None:
            self.pending_desktop_audio = (cid, (volume, mode, target_pid, exclude_screen_reader))
            return True
        if target() == "linux":
            from backend.platforms.linux_audio import LinuxAudioCapture as Capture
        elif target() == "macos":
            from backend.platforms.macos_audio import MacAudioCapture as Capture
        else:
            from desktop_audio import DesktopAudioCapture as Capture
        samples = self.client.audio.mixer.samples
        source = Capture(mode, target_pid, exclude_screen_reader)
        pending = bytearray()

        def consume(pcm, rate, channels, timestamp):
            if source is not self.desktop_audio or source.error or cid != self.client.my_channel_id:
                return
            if rate != 48000 or channels != 2 or len(pcm) % 4 or samples <= 0:
                source.error = "Expected 48 kHz stereo audio."
                return
            pending.extend(pcm)
            while len(pending) >= samples * 4:
                stereo = np.frombuffer(pending[:samples * 4], "<i2").reshape(-1, 2)
                del pending[:samples * 4]
                mono = stereo.mean(axis=1).astype("<i2").tolist()
                self.send.append((cid, source, 7, 0, mono))

        self.desktop_audio = source
        self.audio_deadline = time.monotonic() + (45 if target() == "macos" else 6)
        try:
            if source.start(consume, volume=volume):
                return True
        except Exception:
            pass
        self.stop_audio()
        return False

    def start_file(self, path):
        if self.desktop_audio is not None or self.pending_desktop_audio is not None:
            self.client.notice("Stop desktop audio before streaming a file.")
            return False
        audio = self.allowed(65536, 12)
        video = self.allowed(131072, 12)
        if not (audio or video) or not Path(path).is_file():
            return False
        self.stop_file()
        token = self.player = threading.Event()
        self.path = path
        threading.Thread(target=self._play, args=(token, path, self.client.my_channel_id,
                         self.client.audio.mixer.samples, audio, video), daemon=True).start()
        return True

    def stop_file(self):
        if self.player is None:
            return False
        self.player.set()
        self.player = None
        panel = self.client.window.server_page.chat_panel
        panel._stream_media = None
        panel.stream_status.setText("No media file is streaming.")
        return True

    def _play(self, token, path, cid, samples, audio, video):
        failed = False
        try:
            encoder = Encoder(secrets.randbelow(255)+1)
            pending = bytearray()
            start = time.monotonic()
            audio_time = next_video = 0
            iterator = decoded_frames(path, audio, video, token)
            try:
                for is_audio, stamp, frame in iterator:
                    if token.is_set():
                        return
                    if is_audio:
                        pending.extend(frame)
                        while len(pending) >= samples * 2:
                            if token.wait(max(0, start + audio_time - time.monotonic())):
                                return
                            pcm = np.frombuffer(pending[:samples*2], dtype="<i2").tolist()
                            del pending[:samples*2]
                            self.send.append((cid, token, 7, 0, pcm))
                            audio_time += samples / 48000
                    else:
                        stamp = stamp if stamp is not None else next_video
                        if stamp < next_video or stamp > time.monotonic() - start + 10:
                            continue
                        if token.wait(max(0, start + stamp - time.monotonic())):
                            return
                        self.video(frame.reformat(320, 240, "bgra").to_ndarray(), encoder, 9, token, cid)
                        next_video = stamp + .095
                token.wait(.15)
            finally:
                iterator.close()
        except (OSError, ValueError, av.error.FFmpegError):
            failed = True
        finally:
            if not token.is_set():
                self.client.events.put(("media_end", (token, failed)))
