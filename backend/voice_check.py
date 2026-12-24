"""Offscreen loopback diagnostic for the frozen independent executable."""
import math
import os
import time
from types import SimpleNamespace

from PySide6.QtCore import QTimer

import independent_audio
import independent_client
import monitor
import sounds
import ui.speech
from store import ServerEntry


def run(app, window_type):
    port = int(os.environ["COLLIDER_CHECK_PORT"])
    password = os.environ.pop("COLLIDER_CHECK_PASSWORD")
    peer_id = int(os.environ.get("COLLIDER_CHECK_PEER", 0))
    username = os.environ.pop("COLLIDER_CHECK_USER", "tester")
    if username != "tester" and not peer_id:
        return 6
    sounds.play_event = ui.speech.speak = lambda *args, **kwargs: None
    import prism
    if not prism.Context().exists(prism.BackendId.NVDA):
        return 24
    if os.name == "nt":
        from PySide6.QtMultimedia import QMediaCaptureSession, QVideoSink
        import ctypes
        session = QMediaCaptureSession()
        sink = QVideoSink()
        session.setVideoSink(sink)
        module = ctypes.windll.kernel32.GetModuleHandleW
        module.argtypes = [ctypes.c_wchar_p]
        module.restype = ctypes.c_void_p
        if session.videoSink() is not sink or not module("windowsmediaplugin.dll"):
            return 25
        if module("ffmpegmediaplugin.dll"):
            return 26
        session.setVideoSink(None)
    monitor.MonitorService.start_service = lambda *args: None
    independent_client.sound_devices = lambda: ([], 0, 0)
    independent_audio.Audio.play = lambda self: None
    independent_audio._device = lambda *args: (None, SimpleNamespace(channelCount=lambda: 1))
    reader = SimpleNamespace(readyRead=SimpleNamespace(connect=lambda slot: None))
    independent_audio.QAudioSource = lambda *args: SimpleNamespace(
        stateChanged=SimpleNamespace(connect=lambda slot: None),
        start=lambda: reader, stop=lambda: None, deleteLater=lambda: None)
    # Exercise the bundled codec libraries without opening a recording device.
    from independent_video import Encoder, Decoder
    from independent_desktop import encode, Viewer
    import numpy as np
    picture = np.zeros((240, 320, 4), dtype=np.uint8)
    picture[:, :, 2] = 240
    decoder = Decoder()
    decoded = None
    for part in Encoder(1).encode(picture):
        decoded = decoder.feed(part)
    if not decoded or decoded["width"] != 320:
        return 10
    viewer = Viewer()
    for body in encode(picture[:20, :51], 1, None):
        viewer.receive(1, 1, body)
    if not viewer.surface or viewer.surface.frame()["data"] != picture[:20, :51].tobytes():
        return 11
    from marker_auth import MarkerGrant, unpack
    import struct
    grant = MarkerGrant(viewer.signer.code, 1, 2, 3, 1)
    if not viewer.signer.challenge(unpack(grant.challenge)[1], 1, 2, 3, 1):
        return 17
    if not viewer.signer.verify_owner(grant.identity.code):
        return 19
    signed = grant.screen(1, 51, 20, picture[:20, :51].tobytes())
    if not viewer.signer.accept_screen(unpack(signed)[1]) or viewer.presentation().get("data") != picture[:20, :51].tobytes():
        return 21
    proof = unpack(viewer.signer.proof(1, 42, 10, 5))[1]
    marker = struct.pack("<BBHHII", 1, 42, 10, 5, 0xffffffff, 0)
    if grant.match(proof, proof=True) is not None or grant.match(marker) != marker:
        return 18
    if not viewer.signer.receipt(unpack(grant.receipt(42))[1], 42):
        return 20
    window = window_type(independent=True)
    window.show()
    # Check the packaged WebLogin dialog without contacting an identity service.
    from ui.bearware_dialog import BearWareDialog
    from PySide6.QtWidgets import QLineEdit
    sign_in = BearWareDialog(window, ServerEntry(host="127.0.0.1"))
    if sign_in.submit.isEnabled() or sign_in.password.echoMode() != QLineEdit.EchoMode.Password:
        return 22
    sign_in.reject()
    from ui.bearware_dialog import BearWareSettings
    from bearware_login import WebLogin
    import bearware_store
    import secrets
    account = WebLogin("fixture", None)
    account._token = secrets.token_hex(16)
    bearware_store.save(account)
    try:
        page = BearWareSettings(window)
        if not page.forget.isEnabled() or bearware_store.load()._token != account._token:
            return 23
        from ui.home_page import AddServerDialog
        editor = AddServerDialog(window.home_page, ServerEntry(host="127.0.0.1", username="local"))
        editor.web.setChecked(True)
        if (editor.manual_layout.isRowVisible(editor.user_input) or
                editor.manual_layout.isRowVisible(editor.pass_input) or
                not editor.manual_layout.isRowVisible(editor.web_manage) or
                "fixture" not in editor.web_status.text()):
            return 27
        editor._on_save()
        if editor.result_data["username"] != "bearware" or editor.result_data["password"]:
            return 28
    finally:
        bearware_store.forget()
        account.clear()
    # Exercise the frozen audio chooser without enumerating real applications.
    import desktop_audio
    from ui import desktop_audio_dialog
    desktop_audio_dialog.list_audio_apps = lambda: [{"pid": 123, "title": "Test tone"}]
    chooser = desktop_audio_dialog.DesktopAudioShareDialog(window.settings_store, window)
    default_audio = chooser.options()
    if (not default_audio or default_audio["mode"] != "desktop" or
            not default_audio["exclude_screen_reader"]):
        return 13
    chooser.silent.setChecked(True)
    if chooser.options() is not None:
        return 29
    chooser.single_radio.setChecked(True)
    options = chooser.options()
    chooser.reject()
    if options["mode"] != "application" or options["target_pid"] != 123:
        return 14
    capture = desktop_audio.DesktopAudioCapture(**options)
    capture.set_volume(0)
    if capture._to_pcm16(b"\x01" * 8, desktop_audio.WAVE_FORMAT_PCM, 16, 2, 48000) != bytes(8):
        return 15
    if os.path.basename(os.path.dirname(desktop_audio._log_path())) != "ColliderTalk-Independent":
        return 16
    if os.environ.get("COLLIDER_CHECK_BOT") == "1":
        return bot_check(app, window, port, password)
    if peer_id:
        window.settings_store.set("display_name", "Collider synthetic check")
    window.connect_to_server(ServerEntry(name="Local check", host="127.0.0.1",
        tcp_port=port, udp_port=port, username=username, password=password,
        channel=os.environ.get("COLLIDER_CHECK_ROOM", "/Stereo/")))
    started = time.monotonic()
    sent = 0
    received = False
    replied = False
    stats_requested = False

    def step():
        nonlocal sent, received, replied, stats_requested
        client = window.client
        if time.monotonic() - started > (18 if peer_id else 12):
            app.exit(2)
            return
        if not client or not client.my_channel_id:
            return
        if peer_id:
            members = {u["user_id"] for u in client.channel_users(client.my_channel_id)}
            expected = {peer_id, client.my_user_id}
            if members - expected:
                client.set_mic_enabled(False)
                app.exit(7)
                return
            if members != expected:
                if sent:
                    client.set_mic_enabled(False)
                    app.exit(8)
                return
            if sent == 0:
                if len(window.server_page.voice_grid._tiles) != 2:
                    return
                if client.my_account_info().get("user_type") == 2:
                    stats_requested = client.begin_query_server_stats()
                client.send_user_message("Loopback ready", peer_id)
            dm = window.server_page._dm_windows.get(peer_id)
            if dm and not replied and any(m["message"] == "Loopback reply" for m in dm.messages):
                replied = client.send_user_message("Loopback received", peer_id)
            for block in client.audio.mixer.frames.get(peer_id, ()):
                # The reference sender generates a 750 Hz tone.
                crossings = ((block[:-1] < 0) & (block[1:] >= 0)).sum()
                if max(block) > 500 and abs(crossings * 48000 / len(block) - 750) < 60:
                    received = True
        if sent == 0:
            if client.audio.enabled or client.audio.source is not None:
                app.exit(4)
                return
            if not window.home_page.icon_bar.isVisible() or not window.home_page.current_btn.isVisible():
                app.exit(12)
                return
            client.audio.set_processing(dict(denoise=True, agc=True, echo_cancellation=True))
            window.server_page.control_bar.mic_btn.click()
            if not client.audio.processor:
                app.exit(5)
                return
            if not client.audio.enabled or client.audio.deaf:
                app.exit(3)
                return
            samples = client.audio.mixer.samples
            timer.setInterval(samples // 48)
            tone = independent_audio.pcm16([9000 * math.sin(math.tau * i / 96) for i in range(samples)])
            reader.readAll = lambda: tone
        if sent < 8:
            client.audio.read_input()
        sent += 1
        if sent == 15:
            window.server_page.control_bar.mic_btn.click()
            if client.audio.enabled or client.audio.source is not None:
                app.exit(9)
                return
        if sent >= 15:
            if peer_id and not (received and replied and dm and any(
                    m["message"] == "Loopback confirmed" for m in dm.messages)):
                return
            if stats_requested and (not client._cmd_complete or not client._server_stats):
                return
            app.exit(0)

    timer = QTimer(window)
    timer.timeout.connect(step)
    timer.start(20)
    result = app.exec()
    window.stop_backend()
    return result

def bot_check(app, window, port, password):
    import tempfile
    import wave
    from pathlib import Path

    manager = window.settings_page.media_bot_page.manager
    started = time.monotonic()
    played = active = False
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "synthetic.wav"
        with wave.open(str(source), "wb") as audio:
            audio.setparams((1, 2, 48000, 0, "NONE", ""))
            audio.writeframes(independent_audio.pcm16(
                [9000 * math.sin(math.tau * i / 96) for i in range(24000)]))
        entry = manager.add_server(dict(host="127.0.0.1", port=port, username="tester",
                                        password=password, nickname="Loopback bot", volume=75))
        manager.start_server(entry["id"])

        def step():
            nonlocal played, active
            if time.monotonic() - started > 10:
                app.exit(5)
                return
            bot = manager.runtime(entry["id"])
            if bot and bot.state == "connected":
                if not played:
                    played = bot.control("play", str(source))
                elif active and bot.current is None:
                    app.exit(0)
                elif bot.current:
                    active = True

        timer = QTimer(window)
        timer.timeout.connect(step)
        timer.start(20)
        result = app.exec()
        manager.shutdown()
        return result
