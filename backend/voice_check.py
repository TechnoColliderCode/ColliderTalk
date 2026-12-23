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
    sounds.play_event = ui.speech.speak = lambda *args, **kwargs: None
    monitor.MonitorService.start_service = lambda *args: None
    independent_client.sound_devices = lambda: ([], 0, 0)
    independent_audio.Audio.play = lambda self: None
    independent_audio._device = lambda *args: (None, SimpleNamespace(channelCount=lambda: 1))
    reader = SimpleNamespace(readyRead=SimpleNamespace(connect=lambda slot: None))
    independent_audio.QAudioSource = lambda *args: SimpleNamespace(
        stateChanged=SimpleNamespace(connect=lambda slot: None),
        start=lambda: reader, stop=lambda: None, deleteLater=lambda: None)
    window = window_type(independent=True)
    window.show()
    if os.environ.get("COLLIDER_CHECK_BOT") == "1":
        return bot_check(app, window, port, password)
    window.connect_to_server(ServerEntry(name="Local check", host="127.0.0.1",
        tcp_port=port, udp_port=port, username="tester", password=password,
        channel=os.environ.get("COLLIDER_CHECK_ROOM", "/Stereo/")))
    started = time.monotonic()
    sent = 0

    def step():
        nonlocal sent
        client = window.client
        if time.monotonic() - started > 8:
            app.exit(2)
            return
        if not client or not client.my_channel_id:
            return
        if sent == 0:
            if client.audio.enabled or client.audio.source is not None:
                app.exit(4)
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
