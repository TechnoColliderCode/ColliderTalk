"""Optional Windows interoperability test. Never contacts a saved server."""
import math
import os
import secrets
import socket
import ssl
import shutil
import threading
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from backend.independent_session import IndependentSession, TransportError
from ui.server_page import ServerPage

DLL = Path(__file__).resolve().parents[1] / "native/collider_transport/target/release/collider_transport.dll"
SERVER = os.getenv("COLLIDER_TEST_SERVER")


@unittest.skipUnless(SERVER, "Set COLLIDER_TEST_SERVER to a local tt5srv.exe for loopback tests")
class Interop(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.temp = Path(tmp)
        (self.temp / "files").mkdir()
        self.password = secrets.token_hex(16)
        # Temporary default user with multi-login and text rights. No UPnP.
        Path(tmp, "test.xml").write_text(f"""<teamtalk version="5.3">
          <general><auto-save>false</auto-save><upnp>false</upnp></general>
          <file-storage><files-root>files</files-root><max-diskusage>100000000</max-diskusage>
          <channel-diskquota>50000000</channel-diskquota></file-storage>
          <users><user><username>tester</username><password>{self.password}</password>
          <user-type>1</user-type><user-rights>12842503</user-rights></user>
          <user><username>listener</username><password>{self.password}</password>
          <user-type>1</user-type><user-rights>{12842503 & ~4096}</user-rights></user>
          <user><username>manager</username><password>{self.password}</password>
          <user-type>2</user-type><user-rights>12842503</user-rights></user></users>
        </teamtalk>""")
        # TeamTalk binds both protocols on the same port. Avoid a TCP-only
        # reservation selecting a port already occupied by a UDP peer.
        for _ in range(12):
            with socket.socket() as tcp, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
                tcp.bind(("127.0.0.1", 0))
                port = tcp.getsockname()[1]
                try:
                    udp.bind(("127.0.0.1", port))
                except OSError:
                    continue
                self.port = port
                break
        else:
            self.fail("No free local TCP/UDP test port.")
        self.server = subprocess.Popen(
            [SERVER, "-nd", "-ip", "127.0.0.1", "-c", "test.xml",
             "-tcpport", str(self.port), "-udpport", str(self.port)],
            cwd=tmp, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW)
        self.addCleanup(self.stop_server)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            self.assertIsNone(self.server.poll())
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.2):
                    return
            except OSError:
                time.sleep(0.05)
        self.fail("Local server did not start")

    def stop_server(self):
        self.server.terminate()
        self.server.wait(timeout=5)

    def wait(self, client, target):
        deadline = time.monotonic() + 5
        seen = []
        while time.monotonic() < deadline:
            frame = client.poll()
            if frame:
                name, data = frame
                seen.append(name)
                if name == target:
                    return data
                self.assertNotEqual(name, "error", data)
        self.fail(f"Missing {target}, saw {seen[-20:]}")

    def login(self, nickname):
        client = self.enterContext(IndependentSession(DLL))
        client.connect("127.0.0.1", self.port, encrypted=False)
        client.open_voice(self.port)
        client.do_login(nickname, "tester", self.password)
        self.wait(client, "end")
        self.assertTrue(client.channels())
        self.assertTrue(client.join_channel_by_path("/"))
        self.wait(client, "joined")
        self.wait(client, "end")
        return client

    @unittest.skipUnless(os.getenv("COLLIDER_CHECK_EXE"), "Packaged voice check is opt-in")
    def test_packaged_voice(self):
        peer = self.enterContext(IndependentSession(DLL))
        peer.connect("127.0.0.1", self.port, encrypted=False)
        peer.open_voice(self.port)
        peer.do_login("Listener", "manager", self.password)
        self.wait(peer, "end")
        root = peer.channels()[0]["channel_id"]
        exe = DLL.parents[4] / "dist/ColliderTalk-Independent/ColliderTalk-Independent.exe"
        cases = [
            ("Stereo", [3,48000,2,2049,10,1,0,128000,1,0,960,1], 1920),
            ("", None, 1920),
            ("Multiple", [3,48000,2,2049,10,1,0,64000,1,0,960,2], 3840),
            ("Speech", [1,1,6,2,0], 1920),
            ("Variable", [2,2,7,0,0,0,3,1], 2880),
            ("Bot", None, 1920),
        ]
        for room, codec, length in cases:
            cid = root
            if codec:
                peer.command("makechannel", name=room, parentid=root, type=1, audiocodec=codec, maxusers=5)
                cid = int(self.wait(peer, "addchannel")["chanid"])
                self.wait(peer, "end")
            peer.join_channel(cid)
            self.wait(peer, "joined")
            self.wait(peer, "end")
            env = dict(os.environ, COLLIDER_CHECK_PORT=str(self.port), COLLIDER_CHECK_PASSWORD=self.password,
                       COLLIDER_CHECK_ROOM=f"/{room}/" if room else "",
                       COLLIDER_CHECK_BOT="1" if room == "Bot" else "0",
                       COLLIDER_CHECK_LOG=str(self.temp / "voice-check-error.log"))
            command = [exe] if os.environ["COLLIDER_CHECK_EXE"] == "packaged" else [
                sys.executable, DLL.parents[4] / "independent.py"]
            child = subprocess.Popen([*command, "--loopback-voice-check"], env=env, cwd=self.temp,
                                     creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                status = child.wait(timeout=16)
                diagnostic = self.temp / "voice-check-error.log"
                self.assertEqual(status, 0, diagnostic.read_text(encoding="utf-8") if diagnostic.exists() else "")
                packets = [peer.receive_voice() for _ in range(12)]
                audible = [p for p in packets if p and len(p["pcm"]) == length and max(p["pcm"]) > 500]
                self.assertGreaterEqual(len(audible), 3, room)
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()

    @unittest.skipUnless(os.getenv("COLLIDER_CHECK_EXE"), "Loopback voice diagnostic is opt-in")
    def test_ffmpeg_voice_peer(self):
        from loopback_peer import exercise
        peer = self.enterContext(IndependentSession(DLL))
        peer.connect("127.0.0.1", self.port, encrypted=False)
        peer.do_login("Codec peer", "manager", self.password)
        self.wait(peer, "end")
        result = exercise(peer, self.port, "manager", self.password,
                          packaged=os.environ["COLLIDER_CHECK_EXE"] == "packaged")
        self.assertTrue(result["chat"])
        self.assertEqual(result["sent"], 8)

    def test_udp_and_permission_diagnostics(self):
        from independent_client import IndependentClient
        device = self.enterContext(patch("independent_audio._device"))
        quiet = self.enterContext(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
        quiet.bind(("127.0.0.1", 0))
        for account, udp, reason in (("listener", self.port, "server account"),
                                     ("tester", quiet.getsockname()[1], "UDP connection failed")):
            events = []
            client = IndependentClient(Mock(), events.append)
            self.addCleanup(client.stop)
            client.start_connect("127.0.0.1", self.port, udp)
            client.do_login("Participant", account, self.password)
            deadline = time.monotonic() + 6
            while not client.logged_in and time.monotonic() < deadline:
                QTest.qWait(10)
            self.assertTrue(client.logged_in)
            client.join_channel_by_path("/")
            while not client.my_channel_id and time.monotonic() < deadline:
                QTest.qWait(10)
            self.assertTrue(client.my_channel_id)
            self.assertFalse(client.audio.deaf)
            events.clear()
            self.assertFalse(client.set_mic_enabled(True))
            client._deliver()
            notices = [event["message"] for event in events if event["_name"] == "transport_notice"]
            self.assertIn(reason, notices[-1])
            self.assertNotIn("deafen", notices[-1].lower())
            device.assert_not_called()
            client.stop()
            client._thread.join(1)

    def test_opus_frame_sizes(self):
        admin = self.enterContext(IndependentSession(DLL))
        admin.connect("127.0.0.1", self.port, encrypted=False)
        admin.open_voice(self.port)
        admin.do_login("Manager", "manager", self.password)
        self.wait(admin, "end")
        peer = self.login("Ada")
        root = peer.channel_id
        for rate, channels, frame, bitrate in [
                (48000, 1, n, 48000) for n in (480, 960, 1920, 2880)
        ] + [(8000, 1, 160, 12000), (12000, 1, 240, 18000),
             (48000, 2, 960, 128000), (16000, 1, 320, 24000), (24000, 2, 960, 64000)]:
            samples = frame * 48000 // rate
            admin.command("makechannel", name=f"Room{rate}_{channels}_{frame}", parentid=root, type=1,
                          audiocodec=[3,rate,channels,2049,8,0,0,bitrate,1,0,frame,1], maxusers=3)
            cid = int(self.wait(admin, "addchannel")["chanid"])
            self.wait(admin, "end")
            self.wait(peer, "addchannel")
            for client in (admin, peer):
                client.join_channel(cid)
                self.wait(client, "joined")
                self.wait(client, "end")
                room = next(c for c in client.channels() if c["channel_id"] == cid)
                self.assertEqual(room["voice_samples"], samples)
            tone = [int(8000 * math.sin(i * math.tau / 120)) for i in range(samples)]
            admin.send_voice(tone)
            deadline = time.monotonic() + 1
            packet = None
            while packet is None and time.monotonic() < deadline:
                packet = peer.receive_voice()
                time.sleep(0.002)
            self.assertIsNotNone(packet)
            self.assertEqual(len(packet["pcm"]), samples * channels)
            self.assertGreater(max(packet["pcm"]), 200)

    def test_ffmpeg_reference(self):
        from codec_reference import reference_decode
        sender = self.enterContext(IndependentSession(DLL))
        sender.connect("127.0.0.1", self.port, encrypted=False)
        sender.do_login("Manager", "manager", self.password)
        self.wait(sender, "end")
        root = sender.channels()[0]["channel_id"]
        for i, codec in enumerate(([3,48000,2,2049,10,1,0,64000,1,0,960,2],
                                   [3,48000,1,2049,8,0,0,48000,1,0,480,6],
                                   [1,0,6,1,0], [1,1,6,2,0], [2,2,7,0,0,0,3,1])):
            with self.subTest(codec=codec):
                sender.command("makechannel", name=f"Reference{i}", parentid=root, type=1,
                               audiocodec=codec, maxusers=3)
                cid = int(self.wait(sender, "addchannel")["chanid"])
                self.wait(sender, "end")
                sender.join_channel(cid)
                self.wait(sender, "joined")
                self.wait(sender, "end")
                n = next(c["voice_samples"] for c in sender.channels() if c["channel_id"] == cid)
                tone = [int(9000 * math.sin(i * math.tau / 96)) for i in range(n)]
                pcm = reference_decode(sender, codec, tone)
                self.assertAlmostEqual(len(pcm), 12*n, delta=120)
                self.assertGreater(max(pcm), 500)
                pcm = pcm[2*n:]
                crossings = ((pcm[:-1] < 0) & (pcm[1:] >= 0)).sum()
                self.assertAlmostEqual(crossings * 48000 / len(pcm), 500, delta=35)

    def test_no_audio_channel_and_restore(self):
        manager = self.enterContext(IndependentSession(DLL))
        manager.connect("127.0.0.1", self.port, encrypted=False)
        manager.do_login("Manager", "manager", self.password)
        self.wait(manager, "end")
        root = next(room["channel_id"] for room in manager.channels() if room["parent_id"] == 0)
        manager.command("makechannel", name="Quiet", parentid=root, type=1, audiocodec=[0], maxusers=3)
        room = self.wait(manager, "addchannel")
        self.wait(manager, "end")
        cid = int(room["chanid"])
        quiet = next(r for r in manager.channels() if r["channel_id"] == cid)
        self.assertEqual(quiet["audiocodec"], "[0]")
        self.assertEqual(quiet["voice_samples"], 0)
        manager.command("updatechannel", chanid=cid, audiocodec=[1,1,6,2,0])
        self.wait(manager, "updatechannel")
        self.wait(manager, "end")
        self.assertEqual(next(r["voice_samples"] for r in manager.channels() if r["channel_id"] == cid), 1920)

    def test_codec_matrix(self):
        sender = self.enterContext(IndependentSession(DLL))
        sender.connect("127.0.0.1", self.port, encrypted=False)
        sender.open_voice(self.port)
        sender.do_login("Manager", "manager", self.password)
        self.wait(sender, "end")
        peer = self.login("Listener")
        root = peer.channel_id
        cases = [
            ([3,48000,2,2049,10,1,0,64000,1,0,960,2], 1920, 2),
            ([3,16000,1,2048,8,0,0,24000,0,0,320,3], 2880, 1),
            ([3,48000,1,2048,10,1,0,32000,1,0,960,6], 5760, 1),
            ([1,0,5,1,0], 960, 1), ([1,1,6,2,0], 1920, 1), ([1,2,8,3,1], 2880, 1),
            ([2,0,4,8000,16000,1,2,0], 1920, 1), ([2,1,5,0,0,0,1,0], 960, 1),
            ([2,2,7,0,0,0,3,1], 2880, 1),
        ]
        for number, (codec, samples, channels) in enumerate(cases):
            with self.subTest(codec=codec):
                sender.command("makechannel", name=f"Case{number}", parentid=root, type=1,
                               audiocodec=codec, maxusers=3)
                cid = int(self.wait(sender, "addchannel")["chanid"])
                self.wait(sender, "end")
                self.wait(peer, "addchannel")
                for client in (sender, peer):
                    client.join_channel(cid)
                    self.wait(client, "joined")
                    self.wait(client, "end")
                    room = next(c for c in client.channels() if c["channel_id"] == cid)
                    self.assertEqual(room["voice_samples"], samples)
                tone = [int(9000 * math.sin(i * math.tau / 96)) for i in range(samples)]
                for tx, rx in ((sender, peer), (peer, sender)):
                    for _ in range(4):
                        tx.send_voice(tone)
                        deadline = time.monotonic() + 1
                        packet = None
                        while packet is None and time.monotonic() < deadline:
                            packet = rx.receive_voice()
                            time.sleep(0.002)
                        self.assertIsNotNone(packet)
                        self.assertEqual(len(packet["pcm"]), samples * channels)
                    pcm = packet["pcm"][::channels]
                    self.assertGreater(max(pcm), 500)
                    crossings = sum(x < 0 <= y for x,y in zip(pcm, pcm[1:]))
                    self.assertAlmostEqual(crossings * 48000 / samples, 500, delta=110)

    def test_bot_rejects_encrypted_voice_before_connect(self):
        from media_bot.independent_bot import IndependentBot
        manager = Mock()
        bot = IndependentBot(dict(id="test", encrypted="yes"), None, None, manager)
        with patch("media_bot.independent_bot.IndependentSession") as session:
            self.assertFalse(bot.start_bot())
            session.assert_not_called()
        self.assertIn("Encrypted voice", manager._log.call_args.args[0])

    def test_bot_account_and_commands(self):
        import wave
        import numpy as np
        from media_bot.manager import MediaBotManager
        from media_bot.store import MediaBotStore, MediaBotLibrary
        manager = MediaBotManager(MediaBotStore(str(self.temp / "test.json")),
                                  MediaBotLibrary(str(self.temp / "media.json")), independent=True)
        manager.store.set("volume", 0)
        self.assertEqual(MediaBotStore(str(self.temp / "test.json")).get("volume"), 0)
        entry = manager.add_server(dict(host="127.0.0.1", port=self.port, username="tester",
            password=self.password, nickname="Test bot", admins="manager", volume=0))
        sid = entry["id"]
        self.addCleanup(manager.shutdown)
        admin = self.enterContext(IndependentSession(DLL))
        admin.connect("127.0.0.1", self.port, encrypted=False)
        admin.open_voice(self.port)
        admin.do_login("Controller", "manager", self.password)
        self.wait(admin, "end")
        admin.join_channel_by_path("/")
        self.wait(admin, "end")
        guest = self.login("manager")  # nickname must never grant admin rights
        manager._do_start(sid)
        bot = manager.runtime(sid)
        deadline = time.monotonic() + 5
        while bot.state == "connecting" and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(bot.state, "connected", bot.last_error)
        self.assertEqual(bot.playback.player.volume(), 0)
        uid = bot.playback.session.user_id
        guest.send_user_message("stop", uid)
        self.assertIn("requires", self.wait(guest, "text_message")["message"])
        self.assertIsNone(bot.current)
        source = self.temp / "tone.wav"
        with wave.open(str(source), "wb") as audio:
            audio.setparams((1,2,48000,0,"NONE",""))
            audio.writeframes((9000*np.sin(np.arange(48000*6)*math.tau/96)).astype("<i2").tobytes())
        self.assertTrue(bot.control("play", str(source)))
        def collect(audible):
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                packet = admin.receive_voice()
                if packet and packet["user_id"] == uid and (max(packet["pcm"]) > 500) == audible:
                    return
                time.sleep(0.005)
            self.fail("Missing expected media audio")
        collect(False)
        admin.send_user_message("v 100", uid)
        self.assertIn("local limit", self.wait(admin, "text_message")["message"])
        self.assertEqual(bot.playback.player.volume(), 0)
        bot.set_live_volume(100)
        collect(True)
        time.sleep(.45)
        for command, response in (("pause", "paused"), ("e nan", "Choose speed"),
                                  ("e 1.25", "1.25x"), ("j 1", "1.0 seconds"),
                                  ("ff 1", "2.0 seconds"), ("rw 1", "1.0 seconds"),
                                  ("v 50", "50%"), ("resume", "resumed"), ("stop", "stopped")):
            admin.send_user_message(command, uid)
            self.assertIn(response, self.wait(admin, "text_message")["message"])
            time.sleep(0.45)
        self.assertIsNone(bot.current)
        manager._do_stop(sid)
        self.assertFalse(bot._thread.is_alive())
        self.assertNotIn("TeamTalk5", sys.modules)
        self.assertNotIn(self.password, str(manager.drain_logs()))

    def test_media_bot_pcm(self):
        import wave
        from media_bot.voice_playback import VoicePlayback
        sender = self.login("Bot")
        peer = self.login("Listener")
        self.wait(sender, "adduser")
        bridge = VoicePlayback(sender)
        self.addCleanup(bridge.player.stop)
        errors = []
        bridge.player.on_error = lambda track, error: errors.append(error)
        source = self.temp / "synthetic.wav"
        import numpy as np
        with wave.open(str(source), "wb") as audio:
            audio.setparams((1, 2, 48000, 0, "NONE", ""))
            tone = np.sin(np.arange(48000) * math.tau / 96) * 9000
            audio.writeframes(tone.astype("<i2").tobytes())
        bridge.player.play({"url": str(source), "duration": 1})
        frames = []
        deadline = time.monotonic() + 6
        while len(frames) < 25 and time.monotonic() < deadline and not errors:
            sender.poll()
            bridge.pump()
            packet = peer.receive_voice()
            if packet:
                frames.append(packet["pcm"])
        self.assertFalse(errors, errors)
        self.assertEqual(len(frames), 25)
        self.assertGreater(max(frames[5]), 1000)
        bridge.player.stop()
        self.assertFalse(bridge.pump())
        self.assertTrue(bridge.offer(bytes(3840)))
        self.assertTrue(bridge.offer(bytes(3840)))
        sender.leave_channel()
        self.wait(sender, "left")
        with self.assertRaisesRegex(RuntimeError, "supported voice room"):
            bridge.pump()
        self.assertFalse(bridge.offer(bytes(3840)))
        self.assertNotIn("TeamTalk5", sys.modules)

    def test_manage_channel(self):
        client = self.enterContext(IndependentSession(DLL))
        client.connect("127.0.0.1", self.port, encrypted=False)
        client.do_login("Manager", "manager", self.password)
        self.wait(client, "end")
        root = client.channels()[0]["channel_id"]
        client.command("makechannel", name="Workshop", topic="", password="", parentid=root, type=1,
                       audiocodec=[3,48000,1,2048,10,1,0,32000,1,0,1920,1], maxusers=5)
        cid = int(self.wait(client, "addchannel")["chanid"])
        self.wait(client, "end")
        client.command("updatechannel", chanid=cid, topic="Team meeting")
        self.wait(client, "updatechannel")
        self.wait(client, "end")
        self.assertEqual(next(c for c in client.channels() if c["channel_id"] == cid)["topic"], "Team meeting")
        self.assertTrue(client.join_channel_by_path("/Workshop/"))
        self.wait(client, "joined")
        self.wait(client, "end")
        client.leave_channel()
        self.wait(client, "end")
        client.command("removechannel", chanid=cid)
        self.wait(client, "removechannel")
        self.assertEqual(len(client.channels()), 1)

    def test_admin_and_subscription_events(self):
        from independent_client import IndependentClient
        peer = self.login("Participant")
        events = []
        client = IndependentClient(None, events.append)
        self.addCleanup(client.stop)
        client.start_connect("127.0.0.1", self.port, self.port)

        def until(condition):
            deadline = time.monotonic() + 4
            while not condition() and time.monotonic() < deadline:
                QTest.qWait(10)
                errors = [e["message"] for e in events if e["_name"] == "transport_notice"]
                self.assertFalse(errors, errors)
            self.assertTrue(condition())

        until(lambda: client.connected)
        client.do_login("Manager", "manager", self.password)
        until(lambda: client.logged_in)
        client.begin_list_user_accounts()
        until(lambda: client._cmd_complete)
        self.assertEqual({"manager", "tester", "listener"}, {u["username"] for u in client._user_accounts})
        self.assertTrue(all("password" not in u for u in client._user_accounts))
        for count in (1, 2):
            client._query("listaccounts", index=0, count=count)
            until(lambda: client._cmd_complete)
            self.assertFalse(client._query_failed)
            self.assertEqual({"tester", "listener", "manager"}, {u["username"] for u in client._user_accounts})
        client.create_user_account("temporary", secrets.token_hex(16), 1)
        until(lambda: any(e.get("message") == "User account created temporary" for e in events))
        client.delete_user_account("temporary")
        until(lambda: any(e.get("message") == "User account removed temporary" for e in events))
        client.update_server(dict(szServerName="Local", szMOTD="Local test", nMaxUsers=30))
        until(lambda: client.get_server_properties().get("szServerName") == "Local")
        self.assertEqual(client.get_server_properties()["szMOTD"], "Local test")
        limits = dict(nMaxLoginAttempts=7, nMaxLoginsPerIPAddress=12, nLoginDelayMSec=20,
                      nUserTimeout=72, nMaxVoiceTxPerSecond=65536, nMaxVideoCaptureTxPerSecond=100000,
                      nMaxMediaFileTxPerSecond=80000, nMaxDesktopTxPerSecond=110000,
                      nMaxTotalTxPerSecond=500000, bAutoSave=1, uServerLogEvents=0x7fffffe)
        client.update_server(limits)
        until(lambda: client.get_server_properties().get("nUserTimeout") == 72)
        self.assertEqual(limits, {k: client.get_server_properties()[k] for k in limits})
        self.assertEqual(client.get_server_properties()["szServerName"], "Local")
        client.doSaveConfig()
        until(lambda: any(e.get("message") == "Server configuration saved" for e in events))
        client.begin_query_server_stats()
        until(lambda: client._cmd_complete)
        self.assertGreaterEqual(client._server_stats["users_peak"], 2)
        self.assertTrue({"video_rx", "files_tx", "desktop_rx", "media_tx", "uptime_ms"} <= client._server_stats.keys())
        with self.assertRaises(ValueError):
            client.add_ban(channel_id=999, username="absent")
        with self.assertRaises(ValueError):
            client.add_ban(ip_address="bad address")
        client.add_ban(ip_address="192.0.2.111")
        client.begin_list_bans()
        until(lambda: client._cmd_complete)
        self.assertEqual(client._bans[0]["ip_address"], "192.0.2.111")
        client.unban_banned_entry(client._bans[0])
        client.begin_list_bans()
        until(lambda: client._cmd_complete)
        self.assertFalse(client._bans)
        client.unsubscribe_user(peer.user_id, 16)
        until(lambda: not client.get_user(peer.user_id)["local_subscriptions"] & 16)
        client.subscribe_user(peer.user_id, 16)
        until(lambda: client.get_user(peer.user_id)["local_subscriptions"] & 16)
        client.create_channel("Breakout", permanent=True)
        until(lambda: len(client.channels()) == 2)
        cid = next(c["channel_id"] for c in client.channels() if c["name"] == "Breakout")
        self.assertEqual(client.channel_details(cid)["parent_id"], peer.channel_id)
        until(lambda: any(e.get("message") == "Channel created Breakout" for e in events))
        client.update_channel(cid, {"name": "Studio", "topic": "Recording", "max_users": 8})
        until(lambda: client.channel_details(cid)["name"] == "Studio")
        client.update_channel(cid, {"password": self.password})
        until(lambda: client.channel_details(cid).get("has_password"))
        self.assertNotIn(self.password, str(client.channels()))
        self.assertTrue(client.channel_details(cid).get("can_join_directly"))
        client.update_channel(cid, {"password": ""})
        until(lambda: not client.channel_details(cid).get("has_password"))
        client.move_user(peer.user_id, cid)
        until(lambda: client.get_user(peer.user_id)["channel_id"] == cid)
        client.set_user_transmit_allowed(cid, peer.user_id, 1, False)
        until(lambda: not client.is_user_transmit_allowed(cid, peer.user_id, 1))
        client.set_user_transmit_allowed(cid, peer.user_id, 1, True)
        until(lambda: client.is_user_transmit_allowed(cid, peer.user_id, 1))
        client.ban_user(peer.user_id, cid)
        client.begin_list_bans(0)
        client.begin_list_bans(cid)
        until(lambda: client._cmd_complete)
        self.assertFalse(client._query_failed)
        ban, = client._bans
        client.unban_banned_entry(ban)
        client.begin_list_bans(cid)
        until(lambda: client._cmd_complete)
        self.assertEqual(client._bans, [])
        client.kick_user(peer.user_id, cid)
        until(lambda: not client.get_user(peer.user_id)["channel_id"])
        client.doRemoveChannel(cid)
        until(lambda: len(client.channels()) == 1)

    def test_admin_dialog_and_initial_roster_preferences(self):
        from ui.main_window import MainWindow
        from store import ServerEntry
        from teamtalk_values import SUBSCRIBE_ALL, SUBSCRIBE_USER_MSG
        from PySide6.QtWidgets import QDialog, QLineEdit, QMessageBox
        self.enterContext(patch("ui.speech.speak"))
        self.enterContext(patch("sounds.play_event"))
        self.enterContext(patch("independent_client.sound_devices", return_value=([], 0, 0)))
        self.enterContext(patch("monitor.MonitorService.start_service"))
        device = self.enterContext(patch("independent_audio._device"))
        peer = self.login("Early arrival")
        window = MainWindow(independent=True)
        self.addCleanup(window.close)
        window.show()
        key = f"127.0.0.1:{self.port}::tester"
        for setting, value in (("user_audio", {"muted_voice": True}),
                               ("user_subscriptions", SUBSCRIBE_ALL ^ SUBSCRIBE_USER_MSG)):
            self.addCleanup(window.settings_store.set, setting, window.settings_store.get(setting, {}))
            window.settings_store.set(setting, {key: value})
        window.connect_to_server(ServerEntry(name="Test", host="127.0.0.1", tcp_port=self.port,
            udp_port=self.port, username="manager", password=self.password))
        client, page = window.client, window.server_page

        def until(condition):
            deadline = time.monotonic() + 5
            while not condition() and time.monotonic() < deadline:
                QTest.qWait(15)
            self.assertTrue(condition())

        until(lambda: client.logged_in and client.my_channel_id)
        self.assertTrue(client.get_user(peer.user_id)["local_subscriptions"] & SUBSCRIBE_USER_MSG)
        self.assertFalse(client.get_user(peer.user_id)["is_muted"])
        page._show_server_management()
        dialog = page.server_management_page
        table = dialog.accounts_table
        until(lambda: table.rowCount() == 3)

        def submit(form):
            username = form.findChild(QLineEdit, "accountUsername")
            password = form.findChild(QLineEdit, "accountPassword")
            from ui.admin_fields import AccountOptions
            opts = form.findChild(AccountOptions)
            if not username.isReadOnly():
                username.setText("temporary")
                opts.rights.item(12).setCheckState(Qt.CheckState.Checked)
                opts.inputs["note"].setText("Tester")
                opts.inputs["initchan"].setText("/")
                opts.inputs["audiocodeclimit"].setValue(48000)
                opts.inputs["commands"].setValue(10)
                opts.inputs["interval"].setValue(1200)
                opts.rooms.item(0).setCheckState(Qt.CheckState.Checked)
            else:
                self.assertFalse(password.text())
                self.assertEqual(opts.rights.value(), 4096)
                opts.rights.item(22).setCheckState(Qt.CheckState.Checked)
            password.setText(secrets.token_hex(16))
            return QDialog.DialogCode.Accepted

        with patch.object(QDialog, "exec", submit), patch.object(window, "_announce") as announce:
            dialog._add_account()
            until(lambda: table.rowCount() == 4)
            announce.assert_any_call("User account created temporary")
        row = next(i for i in range(4) if table.item(i, 0).text() == "temporary")
        table.selectRow(row)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), \
                patch.object(window, "_announce") as announce:
            with patch.object(QDialog, "exec", submit):
                dialog._edit_account()
            until(lambda: table.item(row, 2).text() == str(4096 | (1 << 22)))
            announce.assert_any_call("User account updated temporary")
            saved = next(u for u in client._user_accounts if u["username"] == "temporary")
            for k, v in dict(audiocodeclimit=48000, initchan="/", note="Tester",
                             cmdflood=(10, 1200), opchannels=(1,)).items():
                self.assertEqual(saved[k], v)
            table.selectRow(row)
            dialog._delete_account()
            until(lambda: table.rowCount() == 3)
            announce.assert_any_call("User account removed temporary")
        dialog.nav_list.setCurrentRow(2)
        dialog.online_table.selectRow(0)
        with patch("ui.user_actions.UserActions.exec_menu") as show:
            dialog._online_actions()
            show.assert_called_once()
        dialog.nav_list.setCurrentRow(3)
        dialog.info_motd.setPlainText("First line\nSecond line")
        dialog.limits["nUserTimeout"].setValue(73)
        dialog.log_events.item(0).setCheckState(Qt.CheckState.Unchecked)
        dialog._save_server_info()
        until(lambda: dialog.original["nUserTimeout"] == 73)
        self.assertEqual(client.get_server_properties()["szMOTDRaw"], "First line\nSecond line")
        self.assertEqual(client.get_server_properties()["uServerLogEvents"], 0x7fffffe)
        dialog.limits["nUserTimeout"].setValue(60)
        dialog._save_server_info()
        until(lambda: client.get_server_properties()["nUserTimeout"] == 60)
        dialog.close()
        from ui.channel_dialogs import ChannelPropertiesDialog, TransmissionControlDialog, ChannelBannedUsersDialog
        from ui.user_actions import UserActions
        from ui.channel_codec import CodecDialog
        custom = CodecDialog(page, [3,16000,1,2048,8,0,0,24000,0,0,320,3])
        client.create_channel("Moderation", permanent=True, audiocodec=custom.profile())
        until(lambda: len(client.channels()) == 2)
        cid = next(c["channel_id"] for c in client.channels() if c["name"] == "Moderation")
        self.assertEqual(client.channel_details(cid)["voice_samples"], 2880)
        self.assertIn("24000", client.channel_details(cid)["audiocodec"])
        props = ChannelPropertiesDialog(page, page, cid)
        props.show()
        props.topic_edit.setText("Test updates")
        props.modes.item(0).setCheckState(Qt.CheckState.Checked)
        props.extra["switchdelay"][0].setValue(650)
        props.extra["voicetot"][0].setValue(12000)
        props.extra["mediafiletot"][0].setValue(13000)
        props.quota.setText("7654321")
        props.codec.setCurrentIndex(2)
        self.assertNotIn("audiocfg", props._advanced_values())
        props.channel_agc.setChecked(True)
        props.gain_target.setValue(12000)
        self.assertIn("gain", props.gain_target.accessibleName())
        props.op_password.setText(self.password)
        QTest.keyClick(props.save_btn, Qt.Key_Space)
        until(lambda: client.channel_details(cid).get("topic") == "Test updates")
        room = client.channel_details(cid)
        for key, value in dict(channel_type=3, switchdelay=650, disk_quota=7654321,
                               voicetot=12000, mediafiletot=13000).items():
            self.assertEqual(room[key], value)
        self.assertIn("128000", room["audiocodec"])
        self.assertEqual(room["audiocfg"], (1, 12000))
        updated = ChannelPropertiesDialog(page, page, cid)
        self.assertTrue(updated.channel_agc.isChecked())
        self.assertNotIn("audiocfg", updated._advanced_values())
        updated.channel_agc.setChecked(False)
        self.assertFalse(updated.gain_target.isEnabled())
        updated._save()
        until(lambda: client.channel_details(cid).get("audiocfg") == (0, 0))
        page.toggle_select_for_move(client.get_user(peer.user_id))
        page.channel_sidebar._move_selected_here(cid)
        until(lambda: client.get_user(peer.user_id)["channel_id"] == cid)
        participant = client.get_user(peer.user_id)
        from ui.accessibility import AccessibleMenu
        for label, enabled in (("Grant channel operator", True), ("Remove channel operator", False)):
            menu = AccessibleMenu(page)
            UserActions(page, participant, page).build_menu(menu)
            next(a for a in menu.actions() if a.text() == label).trigger()
            until(lambda: (peer.user_id in client.channel_details(cid)["operators"]) == enabled)
        peer.command("op", userid=peer.user_id, chanid=cid, opstatus=1, oppassword=self.password)
        until(lambda: peer.user_id in client.channel_details(cid)["operators"])
        client.set_channel_operator(cid, peer.user_id, False)
        until(lambda: peer.user_id not in client.channel_details(cid)["operators"])
        for allowed in (False, True):
            control = TransmissionControlDialog(page, page, participant)
            control.show()
            self.assertNotEqual(control._boxes[1].isChecked(), allowed)
            QTest.keyClick(control._boxes[1], Qt.Key_Space)
            QTest.keyClick(control.save_btn, Qt.Key_Space)
            until(lambda: client.is_user_transmit_allowed(cid, peer.user_id, 1) == allowed)
        stale = TransmissionControlDialog(page, page, participant)
        stale.show()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            UserActions(page, participant, page)._kick_and_ban(True)
        until(lambda: not client.get_user(peer.user_id)["channel_id"])
        with patch.object(client, "set_user_transmit_allowed") as change:
            stale._boxes[1].setChecked(False)
            stale._save()
            change.assert_not_called()
        bans = ChannelBannedUsersDialog(page, page, cid)
        bans.show()
        until(lambda: bans.table.rowCount() == 1)
        QTest.keyClick(bans.unban_btn, Qt.Key_Space)
        self.assertEqual(bans.table.rowCount(), 1)
        self.assertFalse(bans.unban_btn.isEnabled())
        until(lambda: bans.table.rowCount() == 0)
        self.assertEqual(client._bans, [])
        from PySide6.QtWidgets import QInputDialog
        with patch.object(QInputDialog, "getItem", return_value=("Username", True)), \
                patch.object(QInputDialog, "getText", return_value=("absent", True)), \
                patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            bans._add_ban()
        until(lambda: bans.table.rowCount() == 1)
        self.assertEqual(client._bans[0]["username"], "absent")
        self.assertEqual(client._bans[0]["ban_types"], 5)
        bans._unban_selected()
        until(lambda: bans.table.rowCount() == 0)
        bans.close()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            page.channel_sidebar._delete_channel(cid)
        until(lambda: len(client.channels()) == 1)
        device.assert_not_called()
        window.navigate_home()

    def test_shared_account_dms_and_moderation(self):
        from ui.main_window import MainWindow
        from ui.user_actions import UserActions
        from store import ServerEntry
        from backend import dm_store
        from independent_audio import Audio
        self.enterContext(patch('ui.speech.speak'))
        self.enterContext(patch('sounds.play_event'))
        self.enterContext(patch('monitor.MonitorService.start_service'))
        self.enterContext(patch('independent_client.sound_devices', return_value=([], 0, 0)))
        self.enterContext(patch.object(Audio, 'play'))
        directory = self.temp / 'history'
        directory.mkdir()
        self.enterContext(patch.object(dm_store, '_DM_DIR', str(directory)))
        first, second = self.login('Guest'), self.login('Guest')
        a, b = first.user_id, second.user_id
        window = MainWindow(independent=True)
        self.addCleanup(window.close)
        window.show()
        window.connect_to_server(ServerEntry(name='Local DM fixture', host='127.0.0.1', tcp_port=self.port,
            udp_port=self.port, username='manager', password=self.password))
        client, page = window.client, window.server_page

        def until(check):
            deadline = time.monotonic() + 5
            while not check() and time.monotonic() < deadline:
                QTest.qWait(15)
            self.assertTrue(check())

        until(lambda: client.logged_in and client.my_channel_id and client.get_user(a) and client.get_user(b))
        self.assertNotEqual(client.get_user(a)['connection_id'], client.get_user(b)['connection_id'])
        first.send_user_message('First only', client.my_user_id)
        second.send_user_message('Second only', client.my_user_id)
        until(lambda: all(uid in page._dm_windows and page._dm_windows[uid].messages for uid in (a,b)))
        one, two = page._dm_windows[a], page._dm_windows[b]
        self.assertIn('First only', one.history.toPlainText())
        self.assertNotIn('Second only', one.history.toPlainText())
        self.assertIn('Second only', two.history.toPlainText())
        self.assertNotIn('First only', two.history.toPlainText())
        self.assertIn(f'client {a}', one.accessibleName())
        self.assertIn(f'client {b}', two.accessibleName())
        self.assertEqual(len(dm_store.conversations(one.history_scope)), 2)
        one.msg_input.setText('Reply only to first')
        one._send()
        until(lambda: 'Reply only to first' in one.history.toPlainText())
        deadline = time.monotonic() + 5
        reply = None
        while time.monotonic() < deadline and reply is None:
            frame = first.poll()
            if frame and frame[0] == 'text_message' and frame[1]['message'] == 'Reply only to first':
                reply = frame[1]
        self.assertIsNotNone(reply)
        deadline = time.monotonic() + .4
        while time.monotonic() < deadline:
            frame = second.poll()
            if frame and frame[0] == 'text_message':
                self.assertNotEqual(frame[1]['message'], 'Reply only to first')
        page.close_conversation(a)
        page.open_dm(a)
        self.assertIn('First only', page._dm_windows[a].history.toPlainText())
        self.assertNotIn('Second only', page._dm_windows[a].history.toPlainText())
        client.create_channel('Separate room', permanent=True)
        until(lambda: len(client.channels()) == 2)
        cid = next(c['channel_id'] for c in client.channels() if c['name'] == 'Separate room')
        root = client.get_user(b)['channel_id']
        self.assertTrue(client.set_channel_operator(root, a, True))
        until(lambda: a in client.channel_details(root)['operators'])
        self.assertNotIn(b, client.channel_details(root)['operators'])
        self.assertTrue(client.set_channel_operator(root, a, False))
        until(lambda: a not in client.channel_details(root)['operators'])
        client.move_user(a, cid)
        until(lambda: client.get_user(a)['channel_id'] == cid)
        self.assertEqual(client.get_user(b)['channel_id'], root)
        UserActions(page, client.get_user(a), page)._kick_from_server()
        until(lambda: not client.get_user(a))
        self.assertIsNotNone(client.get_user(b))
        self.assertIn(b, page._dm_windows)
        window.navigate_home()

    def test_no_auto_join_opt_out(self):
        from ui.main_window import MainWindow
        from store import ServerEntry
        self.enterContext(patch("ui.speech.speak"))
        self.enterContext(patch("sounds.play_event"))
        self.enterContext(patch("independent_client.sound_devices", return_value=([], 0, 0)))
        self.enterContext(patch("monitor.MonitorService.start_service"))
        device = self.enterContext(patch("independent_audio._device"))
        window = MainWindow(independent=True)
        self.addCleanup(window.close)
        self.addCleanup(window.settings_store.set, "auto_join_channel", True)
        window.settings_store.set("auto_join_channel", False)
        entry = ServerEntry(name="Loopback", host="127.0.0.1", tcp_port=self.port,
                            udp_port=self.port, channel="", username="tester", password=self.password)
        window.connect_to_server(entry)
        client = window.client
        deadline = time.monotonic() + 5
        while not client.logged_in and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertTrue(client.logged_in)
        client.change_nickname("Still outside")
        while client.get_user(client.my_user_id).get("nickname") != "Still outside" and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertEqual(client.get_user(client.my_user_id)["nickname"], "Still outside")
        self.assertEqual(client.my_channel_id, 0)
        self.assertFalse(client.set_mic_enabled(True))
        device.assert_not_called()
        window.navigate_home()

    def test_desktop_bitmap_formats_over_loopback(self):
        from independent_desktop import Viewer, clock
        from independent_video import field
        from test_desktop_formats import start, block
        for fmt, width, pixel, expected in (
                (1, 120, bytes([51]), bytes.fromhex("336699ff")),
                (2, 102, bytes.fromhex("e003"), bytes.fromhex("00f800ff")),
                (3, 85, b"abc", b"abc\xff")):
            with self.subTest(fmt=fmt):
                sender, receiver = self.login("Bitmap source"), self.login("Bitmap viewer")
                try:
                    body = start(width * 2, fmt) + block(0, pixel * width) + field(7, bytes.fromhex("001000ff0f"))
                    sender.send_media(11, clock(), body)
                    viewer = Viewer()
                    deadline = time.monotonic() + 3
                    while time.monotonic() < deadline and viewer.seq < 2:
                        packet = receiver.receive_packet()
                        if packet and packet.get("kind") == 11 and packet["user_id"] == sender.user_id:
                            ack = viewer.receive(sender.user_id, packet["timestamp"], packet["body"])
                            if ack:
                                receiver.send_media(13, clock(), ack)
                        else:
                            time.sleep(.005)
                    self.assertEqual(viewer.seq, 2)
                    self.assertEqual(viewer.presentation()["data"], expected * width * 2)
                finally:
                    sender.close()
                    receiver.close()

    def test_desktop_input_routing_without_system_input(self):
        from independent_desktop import encode, clock
        from independent_video import fields
        import numpy as np
        import struct

        owner, viewer = self.login("Owner"), self.login("Viewer")
        owner.command("subscribe", userid=viewer.user_id, sublocal=128)
        self.wait(owner, "end")
        owner.send_media(11, clock(), encode(np.zeros((20, 51, 4), np.uint8), 6, None)[0])

        def receive(client, kind):
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                packet = client.receive_packet()
                if packet and packet.get("kind") == kind:
                    return packet
                time.sleep(.005)
            self.fail(f"No desktop packet of type {kind}")

        self.assertEqual(receive(viewer, 11)["user_id"], owner.user_id)
        viewer.desktop_input_packet(owner.user_id, 6, 42, [(10, 5, 0xffffffff, 0)])
        packet = receive(owner, 19)
        self.assertEqual(packet["user_id"], viewer.user_id)
        self.assertEqual(struct.unpack("<BBHHII", fields(packet["body"])[1]), (6, 42, 10, 5, 0xffffffff, 0))
        owner.desktop_input_packet(viewer.user_id, 6, 42)
        ack = receive(viewer, 21)
        self.assertEqual(ack["user_id"], owner.user_id)
        self.assertEqual(fields(ack["body"])[1], bytes([6, 42]))

    def test_desktop_audio_privacy(self):
        import desktop_audio as audio
        source = audio.DesktopAudioCapture(exclude_screen_reader=True)
        with (patch.object(audio, "_co_initialize", return_value=False),
              patch.object(audio, "debug_log"), patch.object(audio, "_process_snapshot") as processes,
              patch.object(source, "_capture_default_loopback") as fallback,
              patch.object(source, "_capture_process_loopback", side_effect=RuntimeError("unsupported")) as capture):
            processes.return_value = {}
            source._run(Mock(), 1)
            capture.assert_not_called()
            self.assertIn("Cannot isolate", source.error)
            processes.return_value = {123: (1, "nvda.exe")}
            source._run(Mock(), 1)
            self.assertEqual(source.error, "unsupported")
            capture.assert_called_once()
            source.error = None
            consume = Mock()

            def change_reader(callback, pid, exclude):
                self.assertEqual((pid, exclude), (123, True))
                processes.return_value = {456: (1, "nvda.exe")}
                callback(bytes(4), 48000, 2, 1)

            capture.side_effect = change_reader
            with patch.object(audio.time, "monotonic", side_effect=[0, 1, 1]):
                source._run(consume, 1)
            self.assertIn("Screen reader changed", source.error)
            consume.assert_not_called()
            fallback.assert_not_called()
        source.set_volume(0)
        self.assertEqual(source._to_pcm16(bytes([127]*4), audio.WAVE_FORMAT_PCM, 16, 2, 48000), bytes(4))

    def test_mute_menu_isolated_for_clients_sharing_one_account(self):
        from independent_audio import Audio
        from store import ServerEntry
        from ui.accessibility import AccessibleMenu
        from ui.main_window import MainWindow
        from ui.user_actions import UserActions

        self.enterContext(patch("ui.speech.speak"))
        self.enterContext(patch("ui.user_actions.announce"))
        self.enterContext(patch("sounds.play_event"))
        self.enterContext(patch("independent_client.sound_devices", return_value=([], 0, 0)))
        self.enterContext(patch.object(Audio, "play"))
        self.enterContext(patch("monitor.MonitorService.start_service"))
        first, second = self.login("Streaming client"), self.login("Speaking client")
        window = MainWindow(independent=True)
        self.addCleanup(window.close)
        previous = window.settings_store.get("user_audio", {})
        self.addCleanup(window.settings_store.set, "user_audio", previous)
        # The previous format was ambiguous, even for accounts with the same
        # nickname and client software. Never restore it onto both users.
        window.settings_store.set("user_audio", {f"127.0.0.1:{self.port}::tester":
                                  {"muted_voice": True, "muted_media": True}})
        window.show()
        window.connect_to_server(ServerEntry(name="Local mute fixture", host="127.0.0.1", tcp_port=self.port,
            udp_port=self.port, username="manager", password=self.password))
        client, page = window.client, window.server_page
        a, b = first.user_id, second.user_id
        mix = client.audio.mixer

        def until(check):
            deadline = time.monotonic() + 5
            while not check() and time.monotonic() < deadline:
                QTest.qWait(15)
            self.assertTrue(check())

        def mute_action(uid, label):
            menu = AccessibleMenu(page)
            UserActions(page, client.get_user(uid), page).build_menu(menu)
            submenu = next(action.menu() for action in menu.actions() if action.text() == "Mute")
            return menu, next(action for action in submenu.actions() if action.text() == label)

        def state(uid, field):
            return client.get_user(uid)[field]

        until(lambda: client.logged_in and client.audio.active and client.get_user(a) and client.get_user(b))
        self.assertEqual(client.get_user(a)["username"], client.get_user(b)["username"])
        self.assertEqual(client.get_user(a)["client_name"], client.get_user(b)["client_name"])
        self.assertFalse(state(a, "is_muted") or state(b, "is_muted"))
        self.assertFalse(state(a, "is_media_muted") or state(b, "is_media_muted"))
        initial_subscriptions = (client.get_user(a)["local_subscriptions"], client.get_user(b)["local_subscriptions"])

        menu, action = mute_action(a, "Mute Media File")
        self.assertFalse(action.isChecked())
        action.trigger()
        self.assertTrue(state(a, "is_media_muted"))
        self.assertFalse(state(b, "is_media_muted"))
        self.assertFalse(state(a, "is_muted"))
        menu, action = mute_action(b, "Mute Media File")
        self.assertFalse(action.isChecked())
        tile = next(tile for tile in page.voice_grid._tiles if tile.user["user_id"] == a)
        self.assertIn("Media file muted", tile.accessibleName())

        late = self.login("Another client on the same account")
        until(lambda: client.get_user(late.user_id))
        self.assertFalse(state(late.user_id, "is_media_muted"))
        samples = mix.samples
        pcm = [int(6000 * math.sin(i / 12)) for i in range(samples)]
        first.send_media_audio(pcm)
        second.send_media_audio(pcm)
        until(lambda: -a in mix.sequence and -b in mix.frames)
        self.assertNotIn(-a, mix.frames)
        self.assertGreater(mix.mix().max(), 500)

        menu, action = mute_action(a, "Mute Media File")
        self.assertTrue(action.isChecked())
        action.trigger()
        self.assertFalse(state(a, "is_media_muted"))
        first.send_media_audio(pcm)
        second.send_media_audio(pcm)
        until(lambda: -a in mix.frames and -b in mix.frames)
        self.assertGreater(mix.mix().max(), 500)

        menu, action = mute_action(b, "Mute Voice")
        action.trigger()
        self.assertTrue(state(b, "is_muted"))
        self.assertFalse(state(a, "is_muted") or state(b, "is_media_muted"))
        first.send_voice(pcm)
        second.send_voice(pcm)
        until(lambda: a in mix.frames and b in mix.sequence)
        self.assertNotIn(b, mix.frames)
        menu, action = mute_action(b, "Mute Voice")
        self.assertTrue(action.isChecked())
        action.trigger()
        second.send_voice(pcm)
        until(lambda: b in mix.frames)
        self.assertFalse(state(b, "is_muted"))
        self.assertEqual((client.get_user(a)["local_subscriptions"], client.get_user(b)["local_subscriptions"]),
                         initial_subscriptions)
        self.assertTrue(client.connected)
        self.assertIs(window.client, client)

    def test_volume_and_subscriptions_isolated_for_shared_account(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QCheckBox, QGroupBox, QPushButton, QSlider
        from independent_audio import Audio
        from store import ServerEntry
        from teamtalk_values import SUBSCRIBE_ALL, SUBSCRIBE_MEDIAFILE, SUBSCRIBE_USER_MSG, SUBSCRIBE_VOICE
        from ui.accessibility import AccessibleMenu
        from ui.main_window import MainWindow
        from ui.user_actions import UserActions

        self.enterContext(patch("ui.speech.speak"))
        self.enterContext(patch("ui.user_actions.announce"))
        self.enterContext(patch("sounds.play_event"))
        self.enterContext(patch("independent_client.sound_devices", return_value=([], 0, 0)))
        self.enterContext(patch.object(Audio, "play"))
        self.enterContext(patch("monitor.MonitorService.start_service"))
        first, second = self.login("Volume client"), self.login("Other client")
        window = MainWindow(independent=True)
        self.addCleanup(window.close)
        previous = window.settings_store.get("user_subscriptions", {})
        self.addCleanup(window.settings_store.set, "user_subscriptions", previous)
        window.settings_store.set("user_subscriptions", {f"127.0.0.1:{self.port}::tester": SUBSCRIBE_ALL ^ SUBSCRIBE_MEDIAFILE})
        window.show()
        window.connect_to_server(ServerEntry(name="Local subscription fixture", host="127.0.0.1", tcp_port=self.port,
            udp_port=self.port, username="manager", password=self.password))
        client, page = window.client, window.server_page
        a, b = first.user_id, second.user_id
        mix = client.audio.mixer

        def until(check):
            deadline = time.monotonic() + 5
            while not check() and time.monotonic() < deadline:
                QTest.qWait(15)
            self.assertTrue(check())

        def edit_volume(uid, change):
            failures = []
            def interact():
                dialog = QApplication.activeModalWidget()
                try:
                    groups = dialog.findChildren(QGroupBox)
                    change(groups[0], groups[1])
                    next(button for button in dialog.findChildren(QPushButton) if button.text() == "OK").click()
                except Exception as error:
                    failures.append(error)
                    if dialog:
                        dialog.reject()
            QTimer.singleShot(0, interact)
            UserActions(page, client.get_user(uid), page)._show_volume_dialog()
            if failures:
                raise failures[0]

        def choose_first(voice, media):
            voice.findChild(QSlider).setValue(0)
            media.findChild(QSlider).setValue(35)
            media.findChildren(QCheckBox)[0].setChecked(True)

        def choose_second(voice, media):
            self.assertEqual(voice.findChild(QSlider).value(), 50)
            self.assertEqual(media.findChild(QSlider).value(), 50)
            self.assertFalse(any(box.isChecked() for box in media.findChildren(QCheckBox)))
            voice.findChild(QSlider).setValue(60)
            voice.findChildren(QCheckBox)[1].setChecked(True)

        def subscription(uid, label):
            menu = AccessibleMenu(page)
            UserActions(page, client.get_user(uid), page).build_menu(menu)
            submenu = next(action.menu() for action in menu.actions() if action.text() == "Subscriptions")
            return menu, next(action for action in submenu.actions() if action.text() == label)

        until(lambda: client.logged_in and client.audio.active and client.get_user(a) and client.get_user(b))
        self.assertEqual(client.get_user(a)["username"], client.get_user(b)["username"])
        initial_a, initial_b = client.subscription_mask(a), client.subscription_mask(b)
        self.assertTrue(initial_a & SUBSCRIBE_MEDIAFILE and initial_b & SUBSCRIBE_MEDIAFILE)
        edit_volume(a, choose_first)
        edit_volume(b, choose_second)
        self.assertEqual(client.get_user(a)["volume_voice"], 0)
        self.assertEqual(client.get_user(b)["volume_media"], 1000)
        self.assertGreater(client.get_user(b)["volume_voice"], 1000)
        self.assertFalse(client.get_user(a)["stereo_media_left"])
        self.assertTrue(client.get_user(b)["stereo_media_left"])
        self.assertFalse(client.get_user(b)["stereo_voice_right"])
        self.assertTrue(client.get_user(a)["stereo_voice_right"])

        pcm = [int(6000 * math.sin(i / 12)) for i in range(mix.samples)]
        first.send_voice(pcm)
        until(lambda: a in mix.frames)
        self.assertFalse(mix.mix().any())
        first.send_media_audio(pcm)
        until(lambda: -a in mix.frames)
        stereo = mix.mix()
        self.assertFalse(stereo[:, 0].any())
        self.assertGreater(stereo[:, 1].max(), 100)
        second.send_voice(pcm)
        until(lambda: b in mix.frames)
        stereo = mix.mix()
        self.assertGreater(stereo[:, 0].max(), 500)
        self.assertFalse(stereo[:, 1].any())
        client.set_user_volume(a, .731, "media")
        edit_volume(a, lambda voice, media: voice.findChild(QSlider).setValue(20))
        self.assertEqual(client.get_user(a)["volume_media"], 731)
        self.assertFalse(client.get_user(a)["stereo_media_left"])

        menu, action = subscription(a, "Media Files")
        self.assertTrue(action.isChecked())
        action.trigger()
        self.assertFalse(client.subscription_mask(a) & SUBSCRIBE_MEDIAFILE)
        menu, action = subscription(b, "Media Files")
        self.assertTrue(action.isChecked())
        until(lambda: not client.get_user(a)["local_subscriptions"] & SUBSCRIBE_MEDIAFILE)
        self.assertEqual(client.subscription_mask(b), initial_b)
        self.assertTrue(client.subscription_mask(a) & SUBSCRIBE_VOICE)
        first.send_media_audio(pcm)
        second.send_media_audio(pcm)
        until(lambda: -b in mix.frames)
        self.assertNotIn(-a, mix.frames)
        mix.mix()
        menu, action = subscription(a, "User Messages")
        self.assertTrue(action.isChecked())
        action.trigger()
        self.assertFalse(page.accepts_message(dict(from_user_id=a, msg_type=1)))
        self.assertTrue(page.accepts_message(dict(from_user_id=b, msg_type=1)))
        until(lambda: not client.get_user(a)["local_subscriptions"] & SUBSCRIBE_USER_MSG)
        late = self.login("Late shared-account client")
        until(lambda: client.get_user(late.user_id))
        self.assertTrue(client.subscription_mask(late.user_id) & SUBSCRIBE_MEDIAFILE)
        self.assertTrue(client.subscription_mask(late.user_id) & SUBSCRIBE_USER_MSG)

        for label, bit in (("Media Files", SUBSCRIBE_MEDIAFILE), ("User Messages", SUBSCRIBE_USER_MSG)):
            menu, action = subscription(a, label)
            self.assertFalse(action.isChecked())
            action.trigger()
            until(lambda: client.get_user(a)["local_subscriptions"] & bit)
        self.assertTrue(page.accepts_message(dict(from_user_id=a, msg_type=1)))
        first.send_media_audio(pcm)
        until(lambda: -a in mix.frames)
        self.assertGreater(mix.mix()[:, 1].max(), 100)
        self.assertEqual(client.subscription_mask(a), initial_a)
        self.assertEqual(client.subscription_mask(b), initial_b)
        self.assertIs(window.client, client)

    def test_synthetic_camera_and_media_file(self):
        from ui.main_window import MainWindow
        from store import ServerEntry
        from independent_video import Encoder, Decoder
        from independent_audio import Audio
        import numpy as np
        import wave
        self.enterContext(patch("ui.speech.speak"))
        self.enterContext(patch("sounds.play_event"))
        self.enterContext(patch("independent_client.sound_devices", return_value=([], 0, 0)))
        self.enterContext(patch.object(Audio, "play"))
        self.enterContext(patch("monitor.MonitorService.start_service"))
        peer = self.login("Synthetic")
        window = MainWindow(independent=True)
        self.addCleanup(window.close)
        window.show()
        window.connect_to_server(ServerEntry(name="Test", host="127.0.0.1", tcp_port=self.port,
            udp_port=self.port, username="tester", password=self.password))
        client, grid = window.client, window.server_page.voice_grid

        def until(check):
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                if check():
                    return
                QTest.qWait(15)
            self.fail(f"Timed out waiting for {check.__name__}")

        until(lambda: len(grid._tiles) == 2)
        from ui.desktop_audio_dialog import DesktopAudioShareDialog
        with patch("ui.desktop_audio_dialog.list_audio_apps", return_value=[{"pid": 123, "title": "Tone"}]) as apps:
            dialog = DesktopAudioShareDialog(window.settings_store, window)
            self.assertEqual(dialog.options(), {"mode": "desktop", "target_pid": None, "exclude_screen_reader": True})
            dialog.silent.setChecked(True)
            self.assertIsNone(dialog.options())
            dialog.single_radio.setChecked(True)
            self.assertEqual(dialog.options()["target_pid"], 123)
            apps.return_value = [{"pid": 234, "title": "Other"}]
            dialog._refresh_apps()
            self.assertFalse(dialog.ok_btn.isEnabled())
            dialog.reject()
        grid._tiles[1].setFocus()
        frame = np.zeros((240, 320, 4), dtype=np.uint8)
        frame[10:65, 20:100] = np.random.default_rng(45).integers(0, 255, (55, 80, 4), dtype=np.uint8)
        fragments = list(Encoder(2).encode(frame))
        self.assertGreater(len(fragments), 1)
        for packet in reversed(fragments):
            peer.send_media(5, 100, packet)
        until(lambda: client.acquire_user_video_frame(peer.user_id))
        self.assertEqual(client.acquire_user_video_frame(peer.user_id)["width"], 320)
        self.assertTrue(grid._tiles[1]._camera_on)
        self.assertIs(self.app.focusWidget(), grid._tiles[1])
        client.media.camera = Mock()
        client.media.video(frame, Encoder(3), 5, client.media.camera, client.my_channel_id)
        decoder = Decoder()
        received = []
        def video_received():
            packet = peer.receive_packet()
            if packet and packet.get("kind") == 5:
                image = decoder.feed(packet["body"])
                if image:
                    received.append(image["width"])
            return received
        until(video_received)
        self.assertEqual(received, [320])
        client.stop_camera()
        pcm = [int(6000 * math.sin(i/12)) for i in range(1920)]
        peer.send_media_audio(pcm)
        until(lambda: -peer.user_id in client.audio.mixer.frames)
        self.assertNotIn(peer.user_id, client._talking)
        client.set_user_muted(peer.user_id, True, "media")
        self.assertNotIn(-peer.user_id, client.audio.mixer.frames)
        self.assertNotIn(peer.user_id, client.audio.mixer.muted)
        path = self.temp / "tone.wav"
        with wave.open(str(path), "wb") as file:
            file.setparams((1, 2, 48000, 0, "NONE", ""))
            file.writeframes(np.array(pcm * 16, dtype="<i2").tobytes())
        self.assertTrue(client.start_media_stream(str(path)))
        def audio_received():
            packet = peer.receive_packet()
            return bool(packet and packet.get("media") and max(packet["pcm"]) > 500)
        until(audio_received)
        self.assertFalse(client.audio.enabled)
        until(lambda: not client.current_media_stream())
        import imageio_ffmpeg
        movie = self.temp / "generated.mp4"
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-f", "lavfi", "-i",
                        "color=c=red:s=160x120:r=10:d=1", "-c:v", "mpeg4", str(movie)],
                       check=True, creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertTrue(client.start_media_stream(str(movie)))
        movie_decoder = Decoder()
        def got_movie():
            packet = peer.receive_packet()
            return packet and packet.get("kind") == 9 and movie_decoder.feed(packet["body"])
        until(got_movie)
        self.assertTrue(client.stop_media_stream())
        self.assertFalse(client.current_media_stream())
        from independent_desktop import Viewer, encode
        screen = np.ascontiguousarray(frame[:40, :102])
        for body in encode(screen, 4, None):
            peer.send_media(11, 710, body)
        until(lambda: client.desktop_sessions().get(peer.user_id, {}).get("seq", 0) >= 4)
        self.assertEqual(client.take_desktop_frame(peer.user_id)["data"], screen.tobytes())
        desktop = client.media.desktop
        with patch.object(desktop, "capture", return_value=screen):
            self.assertTrue(client.start_desktop_share())
            viewer = Viewer()
            def screen_received():
                packet = peer.receive_packet()
                if packet and packet.get("kind") == 11:
                    ack = viewer.receive(packet["user_id"], packet["timestamp"], packet["body"])
                    if ack:
                        peer.send_media(13, 950, ack)
                return viewer.seq == 4
            until(screen_received)
            self.assertEqual(viewer.surface.frame()["data"], screen.tobytes())
            until(lambda: not desktop.pending)
            from independent_video import fields, field
            import struct
            uid = peer.user_id
            def input_record(sequence, x=10, key=0xffffffff):
                return field(1, struct.pack("<BBHHII", desktop.session, sequence, x, 5, key, 0))
            desktop.pointer_input(uid, 19, input_record(40))
            self.assertIsNone(desktop.marker)
            controls = window.server_page.desktop_viewer
            from PySide6.QtCore import QTimer
            from ui.desktop_viewer import PointerPermission
            def choose():
                dialog = self.app.activeModalWidget()
                if isinstance(dialog, PointerPermission):
                    QTest.keyClick(dialog.people, Qt.Key.Key_Down)
                    dialog.legacy.setChecked(True)
                    dialog.allow.setFocus()
                    QTest.keyClick(dialog.allow, Qt.Key.Key_Space)
            timeout = QTimer()
            timeout.timeout.connect(lambda: self.app.activeModalWidget().reject()
                                    if isinstance(self.app.activeModalWidget(), PointerPermission) else None)
            timeout.start(1500)
            def stale(dialog):
                dialog.people.setCurrentIndex(1)
                dialog.legacy.setChecked(True)
                client.media.forget(uid + 1)
                return True
            with patch.object(PointerPermission, "exec", stale):
                controls.grant.click()
                self.assertIsNone(desktop.controller)
            QTimer.singleShot(20, choose)
            controls.grant.click()
            timeout.stop()
            self.assertEqual(desktop.controller, uid)
            controls.sync_controls(client, -1)
            self.assertEqual(controls.grant.text(), "Revoke pointing")
            self.assertIn(str(uid), controls.grant.accessibleName())
            desktop.pointer_input(uid, 19, input_record(40, key=65))
            desktop.pointer_input(uid, 19, input_record(40, x=999))
            desktop.pointer_input(uid+1, 19, input_record(40))
            self.assertIsNone(desktop.marker)
            # Wait for the server to process the preceding subscription on
            # this same control connection before sending a UDP pointer.
            client.send_user_message("Pointer ready", uid)
            self.assertEqual(self.wait(peer, "text_message")["message"], "Pointer ready")
            peer.desktop_input_packet(client.my_user_id, desktop.session, 42, [(10, 5, 0xffffffff, 0)])
            def acknowledged():
                packet = peer.receive_packet()
                return packet and packet.get("kind") == 21 and fields(packet["body"])[1] == bytes([desktop.session, 42])
            until(acknowledged)
            self.assertEqual(desktop.marker[:2], (10, 5))
            desktop.next_point = 0
            desktop.pointer_input(uid, 19, input_record(42, x=0))
            self.assertEqual(desktop.marker[:2], (10, 5))
            desktop.expires = 0
            until(lambda: desktop.controller is None)
            self.assertIsNone(desktop.marker)
            self.assertTrue(desktop.grant(uid, None))
            controls.grant.click()
            self.assertIsNone(desktop.controller)
            self.assertTrue(desktop.grant(uid, None))
            chat = window.server_page.chat_panel.chat_input
            window.activateWindow()
            chat.setFocus()
            until(chat.hasFocus)
            QTest.keyClick(chat, Qt.Key.Key_F12, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
            self.assertIsNone(desktop.controller)
            self.assertTrue(chat.hasFocus())
            grid._tiles[1].setFocus()
            from marker_auth import MarkerGrant, unpack
            signer = viewer.signer
            self.assertTrue(desktop.grant(uid, signer.code))
            invitation = self.wait(peer, "text_message")
            self.assertEqual(invitation["msg_type"], 4)
            tag, data = unpack(invitation["message"])
            self.assertEqual(tag, "challenge")
            self.assertTrue(signer.challenge(data, client.my_channel_id, client.my_user_id, uid, desktop.session))
            tag, signed = unpack(self.wait(peer, "text_message")["message"])
            self.assertEqual(tag, "screen")
            self.assertTrue(signer.accept_screen(signed))
            self.assertIn("blocked", viewer.presentation())
            self.assertTrue(signer.verify_owner(desktop.auth.identity.code))
            self.assertEqual(viewer.presentation()["data"], screen.tobytes())
            # The receiver must have processed the server's confirmation of
            # the new subscription before accepting pointer packets again.
            until(lambda: client.subscription_mask(uid) & 128)
            peer.desktop_input_packet(client.my_user_id, desktop.session, 61, [(10, 5, 0xffffffff, 0)])
            until(lambda: 61 in desktop.auth.marks)
            self.assertIsNone(desktop.marker)
            proof = signer.proof(desktop.session, 61, 10, 5)
            peer.command("message", type=4, destuserid=client.my_user_id, content=proof)
            self.wait(peer, "end")
            until(lambda: desktop.marker is not None)
            self.assertEqual(desktop.marker[:2], (10, 5))
            tag, receipt = unpack(self.wait(peer, "text_message")["message"])
            self.assertEqual(tag, "receipt")
            self.assertTrue(signer.receipt(receipt, 61))
            modal = PointerPermission(controls, [client.get_user(uid)])
            modal.open()
            until(modal.people.hasFocus)
            QTest.keyClick(modal.people, Qt.Key.Key_F12,
                           Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
            self.assertIsNone(desktop.controller)
            self.assertTrue(modal.people.hasFocus())
            modal.reject()
            window.activateWindow()
            grid._tiles[1].setFocus()
            tag, end_context = unpack(self.wait(peer, "text_message")["message"])
            self.assertEqual(tag, "end")
            self.assertTrue(signer.end(end_context))
            self.assertIsNone(signer.proof(desktop.session, 62, 10, 5))
            self.assertNotIn("CTPOINT2|", window.server_page.chat_panel.chat_display.toPlainText())
            peer.command("subscribe", userid=client.my_user_id, sublocal=128)
            self.wait(peer, "end")
            view = desktop.views[uid]
            grant = MarkerGrant(view.signer.code, client.my_channel_id, uid, client.my_user_id, view.session)
            peer.command("message", type=4, destuserid=client.my_user_id, content=grant.challenge)
            self.wait(peer, "end")
            until(lambda: view.signer.context is not None)
            self.assertTrue(view.signer.verify_owner(grant.identity.code))
            self.assertIn("blocked", client.take_desktop_frame(uid))
            self.assertFalse(desktop.point(uid, view, 2, 3))
            proof = grant.screen(710, 102, 40, screen.tobytes())
            peer.command("message", type=4, destuserid=client.my_user_id, content=proof)
            self.wait(peer, "end")
            until(lambda: client.take_desktop_frame(uid).get("verification") == "Verified screen")
            self.assertEqual(client.take_desktop_frame(uid)["data"], screen.tobytes())
            self.assertTrue(desktop.point(uid, desktop.views[uid], 2, 3))
            tag, evidence = unpack(self.wait(peer, "text_message")["message"])
            self.assertEqual(tag, "proof")
            self.assertIsNone(grant.match(evidence, proof=True))
            def pointed():
                packet = peer.receive_packet()
                if packet and packet.get("kind") == 19:
                    self.assertEqual(grant.match(fields(packet["body"])[1]), fields(packet["body"])[1])
                    self.assertEqual(struct.unpack("<BBHHII", fields(packet["body"])[1]),
                                     (4, desktop.sequence, 2, 3, 0xffffffff, 0))
                    peer.desktop_input_packet(client.my_user_id, 4, desktop.sequence)
                    return True
            until(pointed)
            QTest.qWait(100)
            self.assertIsNotNone(desktop.awaiting)
            peer.command("message", type=4, destuserid=client.my_user_id, content=grant.receipt(desktop.sequence))
            self.wait(peer, "end")
            until(lambda: desktop.awaiting is None)
            peer.command("message", type=4, destuserid=client.my_user_id, content=grant.end_notice)
            self.wait(peer, "end")
            until(lambda: view.signer.ended)
            self.assertIn("blocked", client.take_desktop_frame(uid))
            self.assertFalse(desktop.point(uid, view, 2, 3))
            desktop.receive(dict(kind=15, user_id=uid))
            for body in encode(screen, 6, None):
                desktop.receive(dict(kind=11, user_id=uid, timestamp=800, body=body))
            self.assertIn("blocked", client.take_desktop_frame(uid))
            with (patch.object(window.server_page, "selected_desktop_sharer", return_value=uid),
                  patch("ui.desktop_viewer.QMessageBox.question") as confirm):
                from PySide6.QtWidgets import QMessageBox
                confirm.return_value = QMessageBox.StandardButton.No
                controls._resume_unsigned()
                self.assertIn("blocked", client.take_desktop_frame(uid))
                confirm.return_value = QMessageBox.StandardButton.Yes
                controls._resume_unsigned()
                self.assertEqual(client.take_desktop_frame(uid)["verification"], "Unsigned screen")
            with patch("desktop_audio.DesktopAudioCapture") as factory:
                source = factory.return_value
                source.error = None
                self.assertTrue(client.start_desktop_audio_share(.5, "application", 123, False))
                factory.assert_called_once_with("application", 123, False)
                self.assertFalse(client.start_media_stream(str(path)))
                feed = source.start.call_args.args[0]
                stereo = np.repeat(np.array(pcm * 3, dtype="<i2"), 2).tobytes()
                feed(stereo[:200], 48000, 2, 0)
                feed(stereo[200:], 48000, 2, .001)
                until(audio_received)
                self.assertFalse(client.audio.enabled)
                client.set_desktop_audio_volume(0)
                source.set_volume.assert_called_once_with(0)
                client.stop_desktop_share()
                source.stop.assert_called_once()
                self.assertFalse(client.is_desktop_audio_sharing())
                client.media.send.clear()
                feed(stereo, 48000, 2, 1)
                self.assertFalse(client.media.send)
            self.assertFalse(client.is_desktop_sharing())
        until(lambda: not grid._tiles[1]._camera_on)
        self.assertIs(self.app.focusWidget(), grid._tiles[1])

    def test_window_connect_chat_and_leave(self):
        from ui.main_window import MainWindow
        from store import ServerEntry
        from independent_audio import Audio
        self.enterContext(patch("ui.speech.speak"))
        self.enterContext(patch("sounds.play_event"))
        self.enterContext(patch("independent_client.sound_devices", return_value=([], 0, 0)))
        self.enterContext(patch("PySide6.QtWidgets.QMessageBox.warning"))
        self.enterContext(patch.object(Audio, "play"))
        self.enterContext(patch("monitor.MonitorService.start_service"))
        peer = self.login("Sam")
        window = MainWindow(independent=True)
        self.addCleanup(window.close)
        window.show()
        entry = ServerEntry(name="Loopback", host="127.0.0.1", tcp_port=self.port,
                            udp_port=self.port, channel="", username="tester", password=self.password)
        window.connect_to_server(entry)
        page = window.server_page

        def until(condition):
            deadline = time.monotonic() + 5
            while not condition() and time.monotonic() < deadline:
                QTest.qWait(15)
            self.assertTrue(condition())

        until(lambda: len(page.voice_grid._tiles) == 2)
        self.assertTrue(window.client.logged_in)
        self.assertTrue(window.client.audio.active)
        self.assertFalse(window.client.audio.enabled)
        self.assertIsNone(window.client.audio.source)
        home = window.home_page
        session = window.client
        self.assertTrue(home.icon_bar.isVisible())
        self.assertIn("Loopback", home.current_btn.accessibleName())
        for button, mode in ((home.dms_btn, "dms"), (home.servers_btn, "servers")):
            button.setFocus()
            QTest.keyClick(button, Qt.Key_Return)
            self.assertIs(window.stack.currentWidget(), home)
            self.assertEqual(home._view_mode, mode)
            self.assertIs(session, window.client)
            QTest.keyClick(home.current_btn, Qt.Key_Space)
            self.assertIs(window.stack.currentWidget(), page)
            self.assertIs(self.app.focusWidget(), page.channel_sidebar.tree)
        window.connect_to_server(entry)
        self.assertIs(session, window.client)
        fake_format = SimpleNamespace(channelCount=lambda: 1)
        self.enterContext(patch("independent_audio._device", return_value=(None, fake_format)))
        self.enterContext(patch("independent_audio.QAudioSource"))
        client = window.client
        self.assertTrue(client.set_mic_enabled(True))
        from independent_audio import pcm16, SAMPLES
        tone = [int(7500 * math.sin(i * math.tau / 120)) for i in range(SAMPLES)]
        client.set_voice_activation(True)
        client.audio.reader.readAll.return_value = bytes(2*SAMPLES)
        client.audio.read_input()
        self.assertFalse(client.outgoing)
        client.audio.reader.readAll.return_value = pcm16(tone)
        client.audio.read_input()
        packets = []
        def received():
            packet = peer.receive_voice()
            if packet:
                packets.append(packet)
            return bool(packets)
        until(received)
        self.assertGreater(max(packets[0]["pcm"]), 500)
        client.set_output_muted(True)
        self.assertIsNone(client.audio.source)
        self.assertFalse(client.set_mic_enabled(True))
        client.set_output_muted(False)
        self.assertFalse(client.audio.enabled)
        peer.send_voice(tone)
        until(lambda: client.get_user(peer.user_id)["is_talking"])
        client.set_user_stereo(peer.user_id, mute_left=True)
        client.set_user_volume(peer.user_id, 0.5)
        stereo = client.audio.mixer.mix()
        self.assertFalse(stereo[:, 0].any())
        self.assertGreater(stereo[:, 1].max(), 500)
        client.set_user_muted(peer.user_id, True)
        self.assertTrue(client.get_user(peer.user_id)["is_muted"])
        import wave
        recording = self.temp / "recording.wav"
        room = client._channels[client.my_channel_id]
        flags = room["channel_type"]
        room["channel_type"] |= 32
        self.assertFalse(client.start_recording(recording))
        self.assertFalse(recording.exists())
        room["channel_type"] = flags
        self.assertTrue(client.start_recording(recording))
        self.assertTrue(client.stop_recording())
        with wave.open(str(recording)) as audio:
            self.assertEqual((audio.getframerate(), audio.getnchannels()), (48000, 2))
        from backend import profile
        from PIL import Image
        from io import BytesIO
        buffer = BytesIO()
        Image.new("RGB", (192, 192), "blue").save(buffer, "JPEG")
        image = buffer.getvalue()
        self.enterContext(patch.object(profile, "get_wire_bytes", return_value=image))
        save = self.enterContext(patch.object(profile, "save_avatar", return_value=True))
        window.settings_store.set("share_profile_picture", False)
        self.assertFalse(client.send_profile_picture(force=True))
        window.settings_store.set("share_profile_picture", True)
        self.assertTrue(client.send_profile_picture(force=True))
        for _ in range(200):
            message = self.wait(peer, "text_message")
            if message["msg_type"] != 4:
                continue
            chunk = message["message"]
            peer.command("message", type=4, destuserid=client.my_user_id, content=chunk)
            idx, total = chunk.split("|")[2].split("/")
            if idx == total:
                break
        until(lambda: save.called)
        save.assert_called_once_with(profile.participant_avatar_key(client.get_user(peer.user_id)), image)
        self.assertNotIn("CTPFP|", page.chat_panel.chat_display.toPlainText())
        panel = page.chat_panel
        panel._switch_tab("Files")
        panel.files_table.setFocus()
        panel.update_transfer("transfer_progress", dict(command_id=99, transferred=5, size=10, inbound=True))
        self.assertIs(self.app.focusWidget(), panel.files_table)
        progress = QAccessible.queryAccessibleInterface(panel.transfer_progress)
        self.assertEqual(progress.valueInterface().currentValue(), 50)
        self.assertEqual(panel.transfer_progress.accessibleName(), "Download progress")
        with patch.object(client, "cancel_transfer") as cancel:
            panel.cancel_transfer.setFocus()
            QTest.keyClick(panel.cancel_transfer, Qt.Key_Space)
            cancel.assert_called_once_with(99)
            self.assertIs(self.app.focusWidget(), panel.files_table)
        panel.update_transfer("transfer_cancelled", {})
        self.assertTrue(panel.cancel_transfer.isHidden())
        panel.update_transfer("transfer_failed", {"retry_upload": True})
        self.assertEqual(panel.upload_btn.text(), "Retry upload")
        with patch("ui.chat_files_panel.QFileDialog.getOpenFileName", return_value=("", "")), patch.object(client, "send_file") as upload:
            QTest.keyClick(panel.upload_btn, Qt.Key_Space)
            upload.assert_not_called()
        panel._switch_tab("Chat")
        page.leave_btn.setFocus()
        QTest.keyClick(page.leave_btn, Qt.Key_Tab)
        self.assertIs(self.app.focusWidget(), page.voice_grid._tiles[0])
        QTest.keyClick(window, Qt.Key_H, Qt.ControlModifier)
        view = page.chat_panel.chat_display
        self.assertIs(self.app.focusWidget(), view)
        before = view.textCursor().position()
        dm = "Direct " + "\u03bb" * 520
        with patch("backend.dm_store.append_dm") as persist, patch("backend.dm_store.load_dm", return_value=[]) as history:
            peer.send_user_message(dm, client.my_user_id)
            until(lambda: peer.user_id in page._dm_windows)
            win = page._dm_windows[peer.user_id]
            self.assertEqual([m["message"] for m in win.messages], [dm])
            self.assertIs(self.app.focusWidget(), view)
            self.assertNotIn(dm, panel.log_display.toPlainText())
            self.assertNotIn(dm, view.toPlainText())
            # Same-account connections cannot be uniquely attributed.
            persist.assert_not_called()
            history.assert_not_called()
            with patch.object(client, "get_user", return_value=dict(username="different")):
                first = win._conversation_key()
                with patch.object(entry, "tcp_port", self.port+1):
                    self.assertNotEqual(first, win._conversation_key())
            win.history.setFocus()
            QTest.keyClick(win.history, Qt.Key_End, Qt.ControlModifier)
            before_dm = win.history.textCursor().position()
            QTest.keyClick(win.history, Qt.Key_Left)
            self.assertEqual(before_dm-1, win.history.textCursor().position())
            win.msg_input.setText("private reply")
            QTest.keyClick(win.msg_input, Qt.Key_Return)
            self.assertNotIn("private reply", panel.log_display.toPlainText())
            self.assertEqual(self.wait(peer, "text_message")["message"], "private reply")
            persist.assert_not_called()
            page._on_dm(dict(from_user_id=peer.user_id, more=True, message="interrupted"))
        peer.send_channel_message("Welcome to the loopback room")
        until(lambda: "Welcome to the loopback room" in view.toPlainText())
        self.assertEqual(before, view.textCursor().position())
        QTest.keyClick(view, Qt.Key_End, Qt.ControlModifier)
        QTest.keyClick(view, Qt.Key_Left)
        self.assertEqual(view.textCursor().position(), len(view.toPlainText()) - 1)
        page.chat_panel.chat_input.setText("Sent from the main window")
        QTest.keyClick(page.chat_panel.chat_input, Qt.Key_Return)
        until(lambda: "Sent from the main window" in view.toPlainText())
        QTest.keyClick(window, Qt.Key_L, Qt.ControlModifier)
        self.assertIs(self.app.focusWidget(), page.channel_sidebar.tree)
        root = client.my_channel_id
        with patch("ui.channel_sidebar.QInputDialog.getText", return_value=("Temporary", True)):
            page.channel_sidebar._create_subchannel(root)
        until(lambda: client.my_channel_id not in (0, root) and client.is_channel_operator(client.my_channel_id))
        temporary = client.my_channel_id
        self.assertFalse(client.channel_details(temporary)["permanent"])
        self.assertFalse(client.audio.enabled)
        with self.assertRaises(ValueError):
            client.create_channel("Temporary", parent_id=root)
        client.join_channel(root)
        until(lambda: client.my_channel_id == root and not client.channel_details(temporary))
        self.assertIsNotNone(window.settings_page)
        follow = window.settings_page.channel_gain_cb
        self.assertFalse(follow.isChecked())
        window.settings_page.agc_cb.setChecked(False)
        self.assertFalse(follow.isEnabled())
        for control in (window.settings_page.agc_cb, window.settings_page.denoise_cb, window.settings_page.echo_cb):
            self.assertTrue(control.isEnabled())
            control.setChecked(True)
        self.assertTrue(follow.isEnabled())
        QTest.keyClick(follow, Qt.Key_Space)
        self.assertTrue(follow.isChecked())
        self.addCleanup(window.settings_store.set, "follow_channel_agc", False)
        with patch("PySide6.QtWidgets.QMessageBox.information"):
            window.settings_page._apply_sound_settings()
        self.assertTrue(window.client.follow_channel_agc)
        self.assertTrue(window.client.set_mic_enabled(True))
        old = window.client
        self.assertIsNotNone(old.audio.processor)
        self.stop_server()
        until(lambda: window._reconnecting)
        self.assertFalse(page._dm_windows)
        self.assertFalse(page._dm_parts)
        self.assertFalse(page.voice_grid._tiles)
        self.assertFalse(page.channel_sidebar.tree.topLevelItemCount())
        self.assertFalse(page.is_admin)
        panel.chat_input.setText("unsent draft")
        QTest.keyClick(panel.chat_input, Qt.Key_Return)
        self.assertEqual(panel.chat_input.text(), "unsent draft")
        old.events.put(("text_message", {"message": dict(message="stale event", msg_type=2)}))
        old._deliver()
        self.assertFalse(old.audio.enabled)
        self.assertIsNone(old.audio.source)
        self.assertIsNone(old.audio.processor)
        self.server = subprocess.Popen(self.server.args, cwd=self.temp, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        until(lambda: window.client is not None and window.client.my_channel_id != 0)
        self.assertIsNot(window.client, old)
        self.assertNotIn("stale event", view.toPlainText())
        self.assertIn("Welcome to the loopback room", view.toPlainText())
        self.assertEqual(panel.chat_input.text(), "unsent draft")
        self.assertEqual(len(page.voice_grid._tiles), 1)
        self.assertFalse(window._reconnecting)
        self.assertFalse(window.client.audio.enabled)
        self.assertIsNone(window.client.audio.source)
        worker = window.client._thread
        page.leave_btn.click()
        worker.join(timeout=1)
        self.assertFalse(worker.is_alive())
        self.assertIsNone(window.client)
        self.assertIs(window.stack.currentWidget(), window.home_page)
        self.assertNotIn("TeamTalk5", sys.modules)

    def local_tls_server(self):
        openssl = shutil.which("openssl") or Path(os.getenv("ProgramFiles", "C:/Program Files")) / "Git/usr/bin/openssl.exe"
        if not Path(openssl).is_file():
            self.skipTest("OpenSSL required for temporary TLS certificate")
        subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                        "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1",
                        "-keyout", "temp.key", "-out", "temp.crt", "-days", "1"],
                       cwd=self.temp, check=True, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(self.temp / "temp.crt", self.temp / "temp.key")
        return context

    def test_large_tls_transfer_cancel_and_retry(self):
        from tls_relay import Relay
        relay = Relay(self.local_tls_server(), self.port)
        self.addCleanup(relay.close)
        client = self.enterContext(IndependentSession(DLL))
        client.connect("127.0.0.1", relay.port, encrypted=True, ca_pem=(self.temp / "temp.crt").read_text())
        client.do_login("Transfer", "tester", self.password)
        self.wait(client, "end")
        client.join_channel_by_path("/")
        self.wait(client, "joined")
        self.wait(client, "end")
        src = self.temp / "large.bin"
        with src.open("wb") as stream:
            for i in range(256):
                stream.write(bytes([i]) * 65536)
        relay.delay = 0.004
        upload = client.send_file(src)
        progress = self.wait(client, "transfer_progress")
        if not progress["transferred"]:
            progress = self.wait(client, "transfer_progress")
        self.assertFalse(progress["inbound"])
        self.assertTrue(0 < progress["transferred"] < src.stat().st_size)
        client.cancel_transfer(upload)
        self.wait(client, "transfer_cancelled")
        relay.delay = 0
        # Let the throttled relay forward the upload socket closure before reusing the name.
        relay.workers[1].join(3)
        self.assertFalse(relay.workers[1].is_alive())
        client.change_nickname("Retry upload")
        self.wait(client, "updateuser")
        # The server may process socket close after the control connection's
        # next command. Simulate another manual selection only on confirmed 3009.
        relay.turn_delay = .12
        for attempt in range(4):
            self.assertFalse(client.channel_files())
            command = client.send_file(src)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                frame = client.poll()
                if frame and frame[0] in ("file_complete", "transfer_failed", "error"):
                    break
            else:
                self.fail("No acknowledgement for upload retry")
            event, result = frame
            self.assertEqual(result["command_id"], command)
            if event == "file_complete":
                break
            self.assertEqual(event, "transfer_failed")
            self.assertTrue(result.get("retry_upload"), result.get("reason"))
            self.assertIn("3009", result["reason"])
            self.wait(client, "end")
            time.sleep(.25 * (attempt + 1))
        else:
            self.fail("Server never released cancelled upload")
        if not client.channel_files():
            self.wait(client, "addfile")
        fid = client.channel_files()[0]["file_id"]
        dst = self.temp / "copy.bin"
        relay.turn_delay = 0
        relay.delay = 0.004
        command = client.recv_file(fid, dst)
        progress = self.wait(client, "transfer_progress")
        if not progress["transferred"]:
            progress = self.wait(client, "transfer_progress")
        self.assertTrue(0 < progress["transferred"] < src.stat().st_size)
        self.assertFalse(dst.exists())
        client.cancel_transfer(command)
        self.wait(client, "transfer_cancelled")
        self.assertFalse(dst.exists())
        self.assertFalse(list(self.temp.glob(".collidertalk-*")))
        relay.delay = 0
        relay.turn_delay = .12
        client.change_nickname("Retry")
        self.wait(client, "updateuser")
        client.recv_file(fid, dst)
        self.wait(client, "transfer_progress")
        client.send_channel_message("Chat during delayed transfer")
        self.assertEqual(self.wait(client, "text_message")["message"], "Chat during delayed transfer")
        self.wait(client, "file_complete")
        import filecmp
        self.assertTrue(filecmp.cmp(src, dst, shallow=False))

    def test_encrypted_voice_two_peers(self):
        # The relay only forwards ciphertext. Both endpoints are independent clients.
        from contextlib import ExitStack
        context = self.local_tls_server()
        listener = self.enterContext(socket.socket())
        udp = self.enterContext(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
        for sock in (listener, udp):
            sock.bind(("127.0.0.1", 0))
            sock.settimeout(5)
        listener.listen()
        stop = threading.Event()
        errors = []

        def relay():
            try:
                with ExitStack() as stack:
                    key = secrets.token_hex(32)
                    addresses = []
                    for uid in (7, 8):
                        conn = stack.enter_context(listener.accept()[0])
                        control = stack.enter_context(context.wrap_socket(conn, server_side=True))
                        control.sendall(f"teamtalk userid={uid} usertimeout=60\r\n".encode())
                        hello, addr = udp.recvfrom(256)
                        addresses.append(addr)
                        udp.sendto(hello[:1] + bytes(3) + hello[4:], addr)
                        control.sendall(b"addchannel chanid=1 audiocodec=[3,48000,1,2048,10,1,0,32000,1,0,1920,1]\r\n"
                                        + f'joined chanid=1 cryptkey="{key}"\r\n'.encode())
                    for _ in range(12):
                        packet, addr = udp.recvfrom(2048)
                        self.assertEqual(packet[0], 4)
                        udp.sendto(packet, addresses[1 - addresses.index(addr)])
                    stop.wait(5)
            except Exception as exc:
                errors.append(exc)

        worker = threading.Thread(target=relay, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 6)
        self.addCleanup(stop.set)
        peers = [self.enterContext(IndependentSession(DLL)) for _ in range(2)]
        for peer in peers:
            peer.connect("127.0.0.1", listener.getsockname()[1], encrypted=True,
                         ca_pem=(self.temp / "temp.crt").read_text())
            peer.open_voice(udp.getsockname()[1])
            self.wait(peer, "joined")
        for i in range(12):
            sender, receiver = peers[i%2], peers[1-i%2]
            sender.send_voice([int(7000 * math.sin(j / (12+i%2))) for j in range(1920)])
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                frame = receiver.receive_voice()
                if frame or errors:
                    break
                time.sleep(.005)
            if errors:
                raise errors[0]
            self.assertIsNotNone(frame)
            self.assertEqual(frame["user_id"], sender.user_id)
            self.assertEqual(len(frame["pcm"]), 1920)
            self.assertGreater(max(frame["pcm"]), 1000)

    def test_tls_channel_key_and_encrypted_udp(self):
        # A synthetic TLS/UDP peer, independent of the installed Standard server.
        context = self.local_tls_server()
        listener = self.enterContext(socket.socket())
        udp = self.enterContext(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
        for sock in (listener, udp):
            sock.bind(("127.0.0.1", 0))
            sock.settimeout(3)
        listener.listen()
        key = secrets.token_hex(32)
        sent = threading.Event()
        done = threading.Event()
        result = []

        def peer():
            with listener.accept()[0] as conn, context.wrap_socket(conn, server_side=True) as control:
                control.sendall(b"teamtalk userid=7 usertimeout=60\r\n")
                hello, addr = udp.recvfrom(256)
                udp.sendto(hello[:1] + bytes(3) + hello[4:], addr)
                control.sendall(b"addchannel chanid=1 audiocodec=[3,48000,1,2048,10,1,0,32000,1,0,1920,1]\r\n"
                                + f'joined chanid=1 cryptkey="{key}"\r\n'.encode())
                packet, _ = udp.recvfrom(2048)
                result.append(packet[0])
                udp.sendto(packet, addr)
                sent.wait(3)
                control.sendall(b'updatechannel chanid=1 cryptkey="invalid"\r\n')
                done.wait(3)

        worker = threading.Thread(target=peer, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 4)
        self.addCleanup(done.set)
        self.addCleanup(sent.set)
        client = self.enterContext(IndependentSession(DLL))
        client.connect("127.0.0.1", listener.getsockname()[1], encrypted=True,
                       ca_pem=(self.temp / "temp.crt").read_text())
        client.open_voice(udp.getsockname()[1])
        joined = self.wait(client, "joined")
        self.assertNotIn("cryptkey", joined)
        self.assertNotIn("cryptkey", client.channels()[0])
        self.assertTrue(client.channels()[0]["media_ready"])
        client.send_voice([int(7000 * math.sin(i / 16)) for i in range(1920)])
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            frame = client.receive_voice()
            if frame:
                break
            time.sleep(.005)
        self.assertEqual(result, [4])
        self.assertIsNotNone(frame)
        self.assertGreater(max(frame["pcm"]), 1000)
        sent.set()
        self.wait(client, "updatechannel")
        self.assertFalse(client.channels()[0]["media_ready"])
        with self.assertRaisesRegex(TransportError, "missing encrypted channel key"):
            client.send_voice([0] * 1920)

    def test_authenticated_control_and_file_tls(self):
        from tls_relay import Relay
        context = self.local_tls_server()
        ca = (self.temp / "temp.crt").read_text()
        relay = Relay(context, self.port)
        self.addCleanup(relay.close)
        client = self.enterContext(IndependentSession(DLL))
        client.connect("127.0.0.1", relay.port, encrypted=True, ca_pem=ca)
        client.open_voice(self.port)
        client.do_login("Secure", "tester", self.password)
        self.wait(client, "end")
        client.join_channel_by_path("/")
        self.wait(client, "joined")
        self.wait(client, "end")
        self.assertFalse(client.channels()[0]["media_ready"])
        with self.assertRaisesRegex(TransportError, "missing encrypted channel key"):
            client.send_voice([0] * 1920)
        src = self.temp / "secure.bin"
        src.write_bytes(bytes(range(256)) * 1024)
        client.send_file(src)
        self.wait(client, "file_complete")
        if not client.channel_files():
            self.wait(client, "addfile")
        fid = client.channel_files()[0]["file_id"]
        dst = self.temp / "copy.bin"
        client.recv_file(fid, dst)
        self.wait(client, "file_complete")
        self.assertEqual(src.read_bytes(), dst.read_bytes())
        self.assertEqual(relay.established, 3)
        # Rotate only the relay's certificate. Reject a new file connection
        # and keep using the already authenticated control connection.
        relay.context = self.local_tls_server()
        rejected = self.temp / "untrusted.bin"
        client.recv_file(fid, rejected)
        self.wait(client, "transfer_failed")
        self.assertFalse(rejected.exists())
        client.change_nickname("Still connected")
        self.wait(client, "updateuser")
        relay.context = context
        other = self.enterContext(IndependentSession(DLL))
        with self.assertRaisesRegex(TransportError, "TLS connection failed"):
            other.connect("127.0.0.1", relay.port, encrypted=True)

    def test_monitor_tls(self):
        from monitor_client import TTClient
        context = self.local_tls_server()
        for trusted, correct_name in ((False, True), (True, False), (True, True)):
            with self.subTest(trusted=trusted, correct_name=correct_name):
                listener = self.enterContext(socket.socket())
                listener.bind(("127.0.0.1", 0))
                listener.listen(1)
                listener.settimeout(4)
                frames = []

                def serve():
                    with listener.accept()[0] as sock:
                        sock.settimeout(3)
                        try:
                            with context.wrap_socket(sock, server_side=True) as stream:
                                stream.sendall(b"teamtalk userid=123 usertimeout=60\r\n")
                                frames.append(stream.recv(100))
                        except (ssl.SSLError, ConnectionError):
                            pass

                thread = threading.Thread(target=serve, daemon=True)
                thread.start()
                # Only trust the ephemeral test certificate in this SSLContext.
                client_ctx = ssl.create_default_context(cafile=str(self.temp / "temp.crt") if trusted else None)
                host = "127.0.0.1" if correct_name else "wrong.invalid"
                client = TTClient(dict(host=host, port=listener.getsockname()[1], encrypted=True))
                raw = socket.create_connection(listener.getsockname())
                with patch("monitor_client.ssl.create_default_context", return_value=client_ctx), \
                        patch("monitor_client.socket.create_connection", return_value=raw):
                    client.connect()
                if trusted and correct_name:
                    self.assertEqual(client.state, client.STATE_CONNECTED)
                    client.disconnect()
                else:
                    self.assertEqual(client.state, client.STATE_DISCONNECTED)
                    self.assertIsNone(client.sock)
                thread.join(4)
                self.assertFalse(thread.is_alive())
                if not (trusted and correct_name):
                    self.assertFalse(frames)

    def test_encrypted_monitor_refuses_plaintext(self):
        from monitor_client import TTClient
        client = TTClient(dict(host="127.0.0.1", port=self.port, encrypted=True))
        client.connect()
        self.assertEqual(client.state, client.STATE_DISCONNECTED)
        self.assertIsNone(client.sock)

    def test_reject_untrusted_tls(self):
        context = self.local_tls_server()
        listener = self.enterContext(socket.socket())
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(3)
        results = []

        def serve():
            with listener.accept()[0] as conn:
                conn.settimeout(3)
                try:
                    # Windows can finish the handshake before applying its
                    # certificate policy. No application data may be sent.
                    with context.wrap_socket(conn, server_side=True) as stream:
                        results.append("sent data" if stream.recv(1) else "rejected")
                except (ssl.SSLError, ConnectionResetError):
                    results.append("rejected")

        worker = threading.Thread(target=serve, daemon=True)
        worker.start()
        client = self.enterContext(IndependentSession(DLL))
        with self.assertRaisesRegex(TransportError, "TLS connection failed"):
            client.connect("127.0.0.1", listener.getsockname()[1], encrypted=True)
        worker.join(4)
        self.assertEqual(results, ["rejected"])

    def test_no_plaintext_fallback(self):
        client = self.enterContext(IndependentSession(DLL))
        with self.assertRaises(TransportError):
            client.connect("127.0.0.1", self.port, encrypted=True)

    def test_greeting_retry_before_login_only(self):
        from independent_client import IndependentClient
        events = []
        client = IndependentClient(None, events.append)
        self.addCleanup(client.stop)
        listener = self.enterContext(socket.socket())
        listener.bind(("127.0.0.1", 0))
        listener.listen(2)
        listener.settimeout(10)
        port = listener.getsockname()[1]
        client.start_connect("127.0.0.1", port, port)
        with listener.accept()[0] as first:
            first.settimeout(10)
            self.assertEqual(first.recv(64), b"")
        with listener.accept()[0] as second:
            second.sendall(b"teamtalk userid=7 usertimeout=60\r\n")
            deadline = time.monotonic() + 4
            while not client.connected and time.monotonic() < deadline:
                QTest.qWait(20)
            self.assertTrue(client.connected)
            self.assertFalse(client.logged_in)
            self.assertTrue(any("Retrying" in e.get("message", "") for e in events))
            client.stop()

    def test_silent_control_connection(self):
        listener = self.enterContext(socket.socket())
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(3)
        done = threading.Event()
        def serve():
            with listener.accept()[0] as conn:
                conn.sendall(b"teamtalk userid=1 usertimeout=2\r\n")
                conn.settimeout(3)
                if conn.recv(32).startswith(b"ping"):
                    time.sleep(0.2)
                    conn.sendall(b"po")
                    time.sleep(0.1)
                    conn.sendall(b"ng\r\n")
                done.wait(10)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(done.set)
        client = self.enterContext(IndependentSession(DLL))
        client.connect("127.0.0.1", listener.getsockname()[1], encrypted=False)
        self.wait(client, "pong")
        start = time.monotonic()
        with self.assertRaisesRegex(TransportError, "stopped responding"):
            while time.monotonic() - start < 8:
                client.poll()
        self.assertGreaterEqual(time.monotonic() - start, 5.9)

    def test_rejected_login(self):
        client = self.enterContext(IndependentSession(DLL))
        client.connect("127.0.0.1", self.port, encrypted=False)
        client.do_login("Ada", "tester", "deliberately-invalid-test-value")
        error = self.wait(client, "error")
        self.assertIn("number", error)
        self.assertFalse(client.channels())
        self.assertFalse(client.my_channel())

    def test_private_and_broadcast_permissions(self):
        admin = self.enterContext(IndependentSession(DLL))
        admin.connect("127.0.0.1", self.port, encrypted=False)
        admin.do_login("Manager", "manager", self.password)
        self.wait(admin, "end")
        a, b = self.login("Alice"), self.login("Bob")
        a.send_broadcast_message("denied")
        self.assertIn("number", self.wait(a, "error"))
        self.wait(a, "end")
        private = "private " + "\u03bb" * 550
        admin.send_user_message(private, a.user_id)
        admin.send_broadcast_message("marker")
        parts = []
        for _ in range(5):
            msg = self.wait(a, "text_message")
            self.assertEqual((1, admin.user_id), (msg["msg_type"], msg["from_user_id"]))
            parts.append(msg["message"])
            if not msg["more"]:
                break
        self.assertEqual(private, "".join(parts))
        for recipient in (a, b):
            msg = self.wait(recipient, "text_message")
            self.assertEqual((3, "marker"), (msg["msg_type"], msg["message"]))

    def test_delegated_moderation_scope(self):
        from independent_client import IndependentClient
        manager = self.enterContext(IndependentSession(DLL))
        manager.connect("127.0.0.1", self.port, encrypted=False)
        manager.do_login("Manager", "manager", self.password)
        self.wait(manager, "end")
        rights = 2 | 64 | 256 | 2048
        manager.command("newaccount", username="delegate", password=self.password, usertype=1, userrights=rights)
        self.wait(manager, "end")
        user = self.login("Participant")
        events = []
        client = IndependentClient(None, events.append)
        self.addCleanup(client.stop)
        client.start_connect("127.0.0.1", self.port, self.port)

        def until(check):
            deadline = time.monotonic() + 5
            while not check() and time.monotonic() < deadline:
                QTest.qWait(10)
            self.assertTrue(check())

        until(lambda: client.connected)
        client.do_login("Delegate", "delegate", self.password)
        until(lambda: client.logged_in)
        self.assertEqual(client.my_account_info()["user_rights"], rights)
        client.update_server({"szServerName": "Delegated"})
        until(lambda: client.get_server_properties()["szServerName"] == "Delegated")
        client.set_channel_operator(user.channel_id, user.user_id, True)
        until(lambda: user.user_id in client.channel_details(user.channel_id).get("operators", ()))
        client.add_ban(username="offline")
        client.begin_list_bans()
        until(lambda: client._cmd_complete)
        self.assertEqual(client._bans[0]["username"], "offline")
        client.unban_banned_entry(client._bans[0])
        client.begin_list_bans()
        until(lambda: client._cmd_complete)
        self.assertFalse(client._bans)
        for query in (client.begin_list_user_accounts, client.begin_query_server_stats):
            query()
            until(lambda: client._cmd_complete)
            self.assertTrue(client._query_failed)
        self.assertFalse(client._user_accounts)
        self.assertFalse(client._server_stats)

    def test_broadcast_only_account_and_rejected_admin_action(self):
        from independent_client import IndependentClient
        admin = self.enterContext(IndependentSession(DLL))
        admin.connect("127.0.0.1", self.port, encrypted=False)
        admin.do_login("Manager", "manager", self.password)
        self.wait(admin, "end")
        password = secrets.token_hex(16)
        admin.command("newaccount", username="announcer", password=password, usertype=1, userrights=16)
        self.wait(admin, "end")
        events = []
        client = IndependentClient(None, events.append)
        self.addCleanup(client.stop)
        client.start_connect("127.0.0.1", self.port, self.port)

        def until(check):
            deadline = time.monotonic() + 4
            while not check() and time.monotonic() < deadline:
                QTest.qWait(10)
            self.assertTrue(check())

        until(lambda: client.connected)
        client.do_login("Announcer", "announcer", password)
        until(lambda: client.logged_in)
        self.assertEqual(client.my_account_info()["user_type"], 1)
        self.assertEqual(client.my_account_info()["user_rights"], 16)
        client.begin_list_user_accounts()
        until(lambda: client._cmd_complete)
        self.assertTrue(client._query_failed)
        self.assertFalse(client._user_accounts)
        events.clear()
        client.delete_user_account("listener")
        until(lambda: any(e["_name"] == "server_command_error" for e in events))
        failures = [e for e in events if e["_name"] == "server_command_error"]
        self.assertEqual(len(failures), 1)
        self.assertIn("permission", failures[0]["reason"])
        self.assertIn("2006", failures[0]["reason"])
        self.assertFalse(any(e["_name"] == "transport_notice" for e in events))
        client.send_broadcast_message("Bulletin")
        msg = self.wait(admin, "text_message")
        self.assertEqual((msg["msg_type"], msg["message"]), (3, "Bulletin"))
        self.assertFalse(any(e["_name"] == "admin_confirmed" for e in events))
        self.assertNotIn(password, str(events))

    def test_account_lifecycle_and_permissions(self):
        admin = self.enterContext(IndependentSession(DLL))
        admin.connect("127.0.0.1", self.port, encrypted=False)
        admin.do_login("Manager", "manager", self.password)
        self.wait(admin, "end")
        guest = self.login("Guest")
        password = secrets.token_hex(16)
        for client in (guest, admin):
            client.command("newaccount", username="limited", password=password, usertype=1, userrights=0)
            if client is guest:
                self.assertIn("number", self.wait(client, "error"))
            self.wait(client, "end")
        limited = self.enterContext(IndependentSession(DLL))
        limited.connect("127.0.0.1", self.port, encrypted=False)
        limited.do_login("Limited", "limited", password)
        self.wait(limited, "end")
        self.assertEqual(0, limited.account["user_rights"])
        limited.command("listaccounts", index=0, count=100)
        self.assertIn("number", self.wait(limited, "error"))
        self.wait(limited, "end")
        limited.send_user_message("denied", guest.user_id)
        self.assertIn("number", self.wait(limited, "error"))
        limited.close()
        admin.command("delaccount", username="limited")
        self.wait(admin, "end")
        retry = self.enterContext(IndependentSession(DLL))
        retry.connect("127.0.0.1", self.port, encrypted=False)
        retry.do_login("Limited", "limited", password)
        self.assertIn("number", self.wait(retry, "error"))

    def test_presence_and_multi_part_text(self):
        a = self.login("Alice")
        b = self.login("Bob")
        self.wait(a, "adduser")
        b.change_nickname("Charlie")
        self.wait(a, "updateuser")
        self.assertEqual(a.get_user(b.user_id)["nickname"], "Charlie")
        b.change_status(1, "Back soon")
        self.wait(a, "updateuser")
        self.assertEqual(a.get_user(b.user_id)["status_message"], "Back soon")
        content = "sample " + "\u03bb" * 550
        b.send_channel_message(content)
        pieces = []
        for _ in range(3):
            message = self.wait(a, "text_message")
            pieces.append(message["message"])
            if not message["more"]:
                break
        self.assertEqual("".join(pieces), content)
        self.assertFalse(message["more"])

    def test_refused_upload_manual_retry(self):
        client = self.enterContext(IndependentSession(DLL))
        src = self.temp / "retry.bin"
        src.write_bytes(b"test")
        client.channel_id = 1
        with patch.object(client, "_request") as request:
            cmd = client.send_file(src)
            request.side_effect = [
                dict(event="begin", fields={"id": str(cmd)}),
                dict(event="error", fields={"number": "3009"}),
                dict(event="end", fields={"id": str(cmd)}),
                None,
            ]
            failure = self.wait(client, "transfer_failed")
            self.assertTrue(failure["retry_upload"])
            self.assertIn("3009", failure["reason"])
            self.wait(client, "end")
            self.assertEqual(request.call_count, 4)
            self.assertNotEqual(client.send_file(src), cmd)
            with self.assertRaisesRegex(TransportError, "current transfer"):
                client.send_file(src)

    def test_upload_exceeds_real_local_channel_quota(self):
        admin = self.enterContext(IndependentSession(DLL))
        admin.connect("127.0.0.1", self.port, encrypted=False)
        admin.do_login("Manager", "manager", self.password)
        self.wait(admin, "end")
        root = admin.channels()[0]["channel_id"]
        admin.command("makechannel", name="Quota limit", parentid=root, type=1,
                       diskquota=8, maxusers=5,
                       audiocodec=[3,48000,1,2048,10,1,0,64000,1,0,1920,1])
        room = int(self.wait(admin, "addchannel")["chanid"])
        self.wait(admin, "end")
        self.assertEqual(next(c for c in admin.channels() if c["channel_id"] == room)["disk_quota"], 8)
        client = self.login("Uploader")
        client.join_channel(room)
        self.wait(client, "joined")
        self.wait(client, "end")
        path = self.temp / "over-quota.dat"
        path.write_bytes(b"x" * 32)
        command = client.send_file(path)
        failure = self.wait(client, "transfer_failed")
        self.assertEqual(failure["command_id"], command)
        self.assertEqual(str(failure["number"]), "2008")
        self.assertIn("disk quota", failure["reason"])
        self.assertFalse(failure["retry_upload"])
        self.wait(client, "end")
        self.assertFalse(client.channel_files())

    def test_file_round_trip(self):
        client = self.login("Ada")
        src = self.temp / "example file.bin"
        dst = self.temp / "download.bin"
        src.write_bytes(bytes(range(256)) * 256)
        cmd = client.send_file(src)
        self.assertEqual(self.wait(client, "file_complete")["command_id"], cmd)
        if not client.channel_files():
            self.wait(client, "addfile")
        file, = client.channel_files()
        self.assertEqual(file["name"], src.name)
        with self.assertRaisesRegex(TransportError, "already"):
            client.send_file(src)
        client.recv_file(file["file_id"], dst)
        self.wait(client, "file_complete")
        self.assertEqual(src.read_bytes(), dst.read_bytes())
        dst.write_bytes(b"existing")
        client.recv_file(file["file_id"], dst)
        self.wait(client, "transfer_failed")
        self.assertEqual(dst.read_bytes(), b"existing")
        client.delete_file(file["file_id"])
        self.wait(client, "removefile")
        self.assertFalse(client.channel_files())

    def test_saved_configuration_and_mixed_traffic_after_restart(self):
        from independent_audio import Mixer
        admin = self.enterContext(IndependentSession(DLL))
        admin.connect("127.0.0.1", self.port, encrypted=False)
        admin.do_login("Manager", "manager", self.password)
        self.wait(admin, "end")
        admin.command("updateserver", servername="Saved local", motdraw="After restart", maxusers=27)
        self.wait(admin, "end")
        root = admin.channels()[0]["channel_id"]
        admin.command("makechannel", name="Persistent", parentid=root, type=1, topic="Saved topic",
                      audiocodec=[3,48000,1,2048,10,1,0,32000,1,0,1920,1], maxusers=8)
        self.wait(admin, "end")
        admin.command("saveconfig")
        self.wait(admin, "ok")
        self.wait(admin, "end")
        admin.close()
        for epoch in range(2):
            with self.subTest(epoch=epoch):
                if epoch:
                    self.stop_server()
                    self.server = subprocess.Popen(self.server.args, cwd=self.temp, stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
                    deadline = time.monotonic() + 5
                    while True:
                        try:
                            with socket.create_connection(("127.0.0.1", self.port), timeout=.2):
                                break
                        except OSError:
                            if time.monotonic() > deadline:
                                raise
                            time.sleep(.05)
                sender = self.login("Sender")
                self.assertEqual(sender.server["szServerName"], "Saved local")
                self.assertEqual(sender.server["szMOTD"], "After restart")
                self.assertEqual(sender.server["nMaxUsers"], 27)
                self.assertTrue(any(c.get("topic") == "Saved topic" for c in sender.channels()))
                receiver = self.enterContext(IndependentSession(DLL))
                receiver.connect("127.0.0.1", self.port, encrypted=False)
                relay = self.enterContext(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
                relay.bind(("127.0.0.1", 0))
                relay.settimeout(2)
                server = ("127.0.0.1", self.port)
                route = []
                def hello():
                    request, address = relay.recvfrom(128)
                    route.append(address)
                    relay.sendto(request, server)
                    relay.sendto(relay.recv(128), address)
                handshake = threading.Thread(target=hello, daemon=True)
                handshake.start()
                receiver.open_voice(relay.getsockname()[1])
                handshake.join(3)
                receiver.do_login("Receiver", "tester", self.password)
                self.wait(receiver, "end")
                receiver.join_channel_by_path("/")
                self.wait(receiver, "joined")
                self.wait(receiver, "end")
                self.wait(sender, "adduser")
                mixer = Mixer()
                tone = [int(8000 * math.sin(math.tau * i / 96)) for i in range(mixer.samples)]
                start = time.monotonic()
                previous = None
                received = []
                packet_count = 500 if os.getenv("COLLIDER_STRESS") == "1" else 100
                for n in range(packet_count):
                    time.sleep(max(0, start + n * .04 - time.monotonic()))
                    sender.send_voice(tone)
                    packet = relay.recv(2048)
                    if n % 10 == 0:
                        message = f"epoch {epoch} message {n}"
                        sender.send_channel_message(message)
                        self.assertEqual(self.wait(receiver, "text_message")["message"], message)
                    if n % 20 == 5:
                        continue  # dropped
                    if n % 20 == 10:
                        previous = packet
                        continue  # hold until the following packet
                    batch = [packet]
                    if previous:
                        batch.append(previous)
                        previous = None
                    if n % 20 == 14:
                        batch.append(packet)
                    for i, raw in enumerate(batch):
                        relay.sendto(raw, route[0])
                        frame = receiver.receive_voice()
                        if i:
                            self.assertIsNone(frame)
                            continue
                        deadline = time.monotonic() + .2
                        while not frame and time.monotonic() < deadline:
                            time.sleep(.001)
                            frame = receiver.receive_voice()
                        self.assertIsNotNone(frame)
                        received.append(frame["sequence"])
                        mixer.push(frame)
                    if n % 20 in (6, 11):
                        self.assertFalse(mixer.mix().any())
                    self.assertGreater(mixer.mix().max(), 500)
                self.assertEqual(received, [n for n in range(packet_count) if n % 20 not in (5, 10)])
                receiver.close()
                sender.close()
                relay.close()

    def test_two_way_opus_without_devices(self):
        a = self.login("Ada")
        b = self.login("Sam")
        self.wait(a, "adduser")
        for sender, receiver, frequency in [(a, b, 500), (b, a, 750)]:
            tone = [int(8000 * math.sin(math.tau * frequency * i / 48000)) for i in range(1920)]
            for sequence in range(3):
                sender.send_voice(tone)
                deadline = time.monotonic() + 1
                while not (packet := receiver.receive_voice()) and time.monotonic() < deadline:
                    time.sleep(0.002)
                self.assertIsNotNone(packet)
                self.assertEqual(packet["user_id"], sender.user_id)
                self.assertEqual(packet["sequence"], sequence)
                samples = packet["pcm"]
                self.assertEqual(len(samples), 1920)
                self.assertGreater(max(samples), 1000)
                time.sleep(0.04)
            crossings = sum(x < 0 <= y for x, y in zip(samples, samples[1:]))
            self.assertAlmostEqual(crossings / 0.04, frequency, delta=50)
        a.leave_channel()
        self.wait(a, "left")
        with self.assertRaises(TransportError):
            a.send_voice(tone)

    def test_real_server_and_accessible_chat(self):
        self.assertNotIn("TeamTalk5", sys.modules)
        first = self.login("Ada")
        second = self.login("Sam")
        self.wait(first, "adduser")
        self.assertEqual(len(first.channel_users(first.channel_id)), 2)
        settings = SimpleNamespace(get={}.get, set=lambda *args: None)
        page = ServerPage(SimpleNamespace(client=first, settings_store=settings))
        self.addCleanup(page.close)
        page.my_user_id = first.user_id
        page.current_channel_id = first.channel_id
        page.channel_sidebar.refresh()
        page.voice_grid.refresh()
        page.resize(1450, 820)
        page.show()
        self.app.processEvents()
        self.assertEqual(len(page.voice_grid._tiles), 2)
        view = page.chat_panel.chat_display
        with patch("ui.chat_files_panel.speak_event") as announce:
            for message in ('Hello "Ada"', 'other message'):
                second.send_channel_message(message)
                event = self.wait(first, "text_message")
                self.assertEqual(event["message"], message)
                page.on_text_message(event)
            self.assertEqual(announce.call_count, 2)
        page.focus_chat_history()
        self.assertIs(self.app.focusWidget(), view)
        text = QAccessible.queryAccessibleInterface(view).textInterface()
        end = text.cursorPosition()
        QTest.keyClick(view, Qt.Key_Left)
        self.assertEqual(text.cursorPosition(), end-1)
        QTest.keyClick(view, Qt.Key_Up)
        self.assertLessEqual(text.cursorPosition(), view.toPlainText().index("\n"))
        QTest.keyClick(view, Qt.Key_Right, Qt.ShiftModifier)
        position = text.cursorPosition()
        selection = view.textCursor().selectedText()
        self.assertTrue(selection)
        second.send_channel_message("another message")
        with patch("ui.chat_files_panel.speak_event"):
            page.on_text_message(self.wait(first, "text_message"))
        self.assertEqual(position, text.cursorPosition())
        self.assertEqual(selection, view.textCursor().selectedText())
        first.send_user_message("private", second.user_id)
        event = self.wait(second, "text_message")
        while event["msg_type"] == 2:
            event = self.wait(second, "text_message")
        self.assertEqual(event["message"], "private")
        second.leave_channel()
        self.wait(second, "left")
        self.assertFalse(second.channel_id)
        self.assertNotIn("TeamTalk5", sys.modules)
