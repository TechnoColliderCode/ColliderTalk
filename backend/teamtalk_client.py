"""TeamTalk5 client wrapper for ColliderTalk.

Wraps the official BearWare TeamTalk5 Python bindings in a thread-safe,
event-driven facade for the tkinter UI.

The poll loop runs on a background thread. SDK events are pushed onto a
thread-safe queue as plain dicts; the UI drains them from the main thread.
"""

import ctypes
import os
import queue
import threading
import time
import urllib.parse

from TeamTalk5 import (
    TeamTalk,
    buildTextMessage,
    TextMsgType,
    AudioFileFormat,
    SoundDeviceEffects,
    AudioPreprocessor,
    WebRTCAudioPreprocessor,
    SpeexDSP,
    VideoCodec,
    WebMVP8Codec,
    VideoFormat,
    VideoCaptureDevice,
    RemoteFile,
    FileTransfer,
    FileTransferStatus,
    _InitSoundDuplexDevices,
    _SetSoundDeviceEffects,
    _SetSoundInputPreprocessEx,
    _GetSoundInputPreprocessEx,
    _SetSoundInputGainLevel,
    _GetSoundInputGainLevel,
    _SetSoundOutputVolume,
    _SetSoundOutputMute,
    _EnableVoiceTransmission,
    _EnableVoiceActivation,
    _SetVoiceActivationLevel,
    _StartRecordingMuxedAudioFileEx,
    _StopRecordingMuxedAudioFileEx,
    _SetSoundInputPreprocess,
    _GetChannelFiles,
    _CancelFileTransfer,
    _GetFileTransferInfo,
    _GetVideoCaptureDevices,
    _InitVideoCaptureDevice,
    _CloseVideoCaptureDevice,
    _StartVideoCaptureTransmission,
    _StopVideoCaptureTransmission,
    _AcquireUserVideoCaptureFrame,
    _ReleaseUserVideoCaptureFrame,
    _DoSendFile,
    _DoRecvFile,
    _DoDeleteFile,
    _SendDesktopWindowFromHWND,
    _CloseDesktopWindow,
    _AcquireUserDesktopWindow,
    _ReleaseUserDesktopWindow,
    DesktopWindow,
    MediaFilePlayback,
    _StartStreamingMediaFileToChannelEx,
    AudioBlock,
    _EnableAudioBlockEvent,
    _InsertAudioBlock,
    _AcquireUserAudioBlock,
    _ReleaseUserAudioBlock,
)

from voice_changer import VoiceChanger, normalize_effect
from desktop_audio import DesktopAudioCapture, LivePcmStream, debug_log, reset_debug_log

# WebRTC/VP8 video codec constants (not exposed by the official bindings)
WEBM_VP8_CODEC = 128
WEBM_VPX_DL_REALTIME = 1

USERSTATE_VIDEOCAPTURE = 0x00000010
USERSTATE_DESKTOP = 0x00000008

# StatusMode flags (not exposed by the official bindings; from TeamTalk SDK)
STATUSMODE_AVAILABLE = 0
STATUSMODE_AWAY = 1
STATUSMODE_BUSY = 2
STATUSMODE_QUESTION = 4
STATUSMODE_VOICE = 8
STATUSMODE_MIC_MUTED = 16
STATUSMODE_MEDIAFILE_AUDIO = 32
STATUSMODE_MEDIAFILE_VIDEO = 64
STATUSMODE_VIDEOCAPTURE = 128
STATUSMODE_DESKTOP = 256
STATUSMODE_STREAM_MEDIAFILE = 512
STATUSMODE_FEMALE = 1024
STATUSMODE_MALE = 2048
STATUSMODE_NO_IMAUDIO = 4096
STATUSMODE_FOURSOME = 8192
STATUSMODE_MEETING = 16384
STATUSMODE_CLASSROOM = 32768
STATUSMODE_AGENT = 65536
STATUSMODE_MAPMAKER = 131072

# Subscription flags (from the TeamTalk SDK's Subscription enum). Controls
# which messages/streams are received from each remote user.
SUBSCRIBE_NONE = 0x00000000
SUBSCRIBE_USER_MSG = 0x00000001
SUBSCRIBE_CHANNEL_MSG = 0x00000002
SUBSCRIBE_BROADCAST_MSG = 0x00000004
SUBSCRIBE_CUSTOM_MSG = 0x00000008
SUBSCRIBE_VOICE = 0x00000010
SUBSCRIBE_VIDEOCAPTURE = 0x00000020
SUBSCRIBE_DESKTOP = 0x00000040
SUBSCRIBE_DESKTOPINPUT = 0x00000080
SUBSCRIBE_MEDIAFILE = 0x00000100
SUBSCRIBE_ALL = (SUBSCRIBE_USER_MSG | SUBSCRIBE_CHANNEL_MSG | SUBSCRIBE_BROADCAST_MSG
                 | SUBSCRIBE_CUSTOM_MSG | SUBSCRIBE_VOICE | SUBSCRIBE_VIDEOCAPTURE
                 | SUBSCRIBE_DESKTOP | SUBSCRIBE_DESKTOPINPUT | SUBSCRIBE_MEDIAFILE)

# Menu order for the Subscriptions submenu (matches the official client).
SUBSCRIPTION_ITEMS = [
    ("user_msg", SUBSCRIBE_USER_MSG, "User Messages"),
    ("channel_msg", SUBSCRIBE_CHANNEL_MSG, "Channel Messages"),
    ("broadcast_msg", SUBSCRIBE_BROADCAST_MSG, "Broadcast Messages"),
    ("voice", SUBSCRIBE_VOICE, "Voice"),
    ("video", SUBSCRIBE_VIDEOCAPTURE, "Video Webcam"),
    ("desktop", SUBSCRIBE_DESKTOP, "Desktop Streams"),
    ("media", SUBSCRIBE_MEDIAFILE, "Media Files"),
]

STATUS_LABELS = {
    STATUSMODE_AWAY: "Away",
    STATUSMODE_BUSY: "Busy",
    STATUSMODE_QUESTION: "Question",
    STATUSMODE_MEETING: "Meeting",
    STATUSMODE_CLASSROOM: "Classroom",
    STATUSMODE_AGENT: "Agent",
    STATUSMODE_MAPMAKER: "Map maker",
    STATUSMODE_FOURSOME: "Foursome",
}

STREAMTYPE_VOICE = 0x00000001
STREAMTYPE_MEDIAFILE_AUDIO = 0x00000004
MUXED_STREAM_TYPES = STREAMTYPE_VOICE | STREAMTYPE_MEDIAFILE_AUDIO

# Desktop sharing (DESKTOPPROTOCOL_ZLIB_1 in the TeamTalk SDK)
DESKTOPPROTOCOL_ZLIB_1 = 1
DESKTOP_BITMAP_FORMAT = 2  # BMP_RGB16_555 (faster than RGB24)

SOUND_GAIN_DEFAULT = 1000  # maps 0..1 float gain -> 0..1000 SDK level
SOUND_VOLUME_MAX = 32000    # SDK hard maximum (+32x gain)
SOUND_VOLUME_DEFAULT = 1000  # SDK "normal" level (1.0x, permille gain scale)
USERSTATE_MEDIAFILE_AUDIO = 0x00000020


def _num(value):
    """Coerce a ctypes scalar (or plain number) to a Python int."""
    value = getattr(value, "value", value)
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _s(x):
    return (x or "").strip()


def _is_collidertalk_client_name(name):
    """True only for the ColliderTalk desktop client, not TTCom/PowerCom."""
    cleaned = _clean(name).lower()
    return cleaned.startswith("collidertalk") and "monitor" not in cleaned


class TTLinkError(Exception):
    pass


class TTLink:
    """A TeamTalk link: tt://host:port[/channel] or teamtalk://..."""

    def __init__(self, host="", tcp_port=10333, udp_port=10333,
                 channel="", username="", password="", encrypted=False):
        self.host = host
        self.tcp_port = int(tcp_port or 10333)
        self.udp_port = int(udp_port or 10333)
        self.channel = channel
        self.username = username
        self.password = password
        self.encrypted = bool(encrypted)

    @classmethod
    def parse(cls, link):
        link = link.strip()
        scheme = None
        for s in ("tt://", "teamtalk://"):
            if link.lower().startswith(s):
                scheme = s
                break
        if not scheme:
            raise TTLinkError("Not a TeamTalk link (expected tt:// or teamtalk://)")
        rest = link[len(scheme):]

        # Split query string from the rest (e.g. host?tcpport=4248)
        base = rest
        query = ""
        if "?" in rest:
            base, query = rest.split("?", 1)

        # Parse query parameters: ?tcpport=4248&udpport=4248&username=foo&...
        qparams = {}
        if query:
            for key, val in urllib.parse.parse_qsl(query):
                qparams[key.lower()] = val

        if "@" in base:
            userinfo, base = base.split("@", 1)
            if ":" in userinfo:
                username, password = userinfo.split(":", 1)
            else:
                username, password = userinfo, ""
            username = urllib.parse.unquote(username)
            password = urllib.parse.unquote(password)
        else:
            username, password = "", ""

        # Query params override userinfo from the URL path
        if "username" in qparams:
            username = qparams["username"]
        if "password" in qparams:
            password = qparams["password"]

        hostpart = base
        channel = ""
        if "/" in base:
            hostpart, channel = base.split("/", 1)
            if channel.startswith("$"):
                channel = channel[1:]
            # TT_GetChannelIDFromPath requires a leading '/' for channel
            # paths.  TT-link format uses "$" to prefix the channel
            # relative to root (e.g. tt://host:port/$/channel), and
            # after stripping '$' the leading slash must be restored.
            if channel and not channel.startswith("/"):
                channel = "/" + channel

        host = hostpart
        tcp_port = 10333
        udp_port = 10333
        encrypted = False
        if ":" in hostpart:
            host, _, portpart = hostpart.rpartition(":")
            if portpart.lower().endswith("s"):
                encrypted = True
                portpart = portpart[:-1]
            try:
                tcp_port = int(portpart)
            except ValueError:
                raise TTLinkError("Invalid port in link")
            udp_port = tcp_port
        elif hostpart.lower().endswith("s"):
            encrypted = True
            host = hostpart[:-1]

        # Query params override port/encrypted/channel from path
        if "tcpport" in qparams:
            try:
                tcp_port = int(qparams["tcpport"])
            except ValueError:
                pass
        if "udpport" in qparams:
            try:
                udp_port = int(qparams["udpport"])
            except ValueError:
                pass
        if "encrypted" in qparams:
            encrypted = qparams["encrypted"] in ("1", "true", "yes")
        if "channel" in qparams:
            ch = qparams["channel"]
            if not ch.startswith("/"):
                ch = "/" + ch
            channel = ch

        if not host:
            raise TTLinkError("Missing host in link")

        return cls(host=host, tcp_port=tcp_port, udp_port=udp_port,
                   channel=channel, username=username, password=password,
                   encrypted=encrypted)

    def __str__(self):
        return "tt://{}{}:{}/{}".format(
            (self.username + "@") if self.username else "",
            self.host, self.tcp_port, self.channel)


def strip_wav_wrapper(path):
    """If path is a RIFF/WAVE file holding MP3 frames, rewrite it as raw MP3.

    Returns True when the file was converted, False when it was not a
    WAV container (for example already a plain MP3).
    """
    with open(path, "rb") as f:
        head = f.read(12)
        if len(head) < 12 or head[:4] != b"RIFF" or head[8:12] != b"WAVE":
            return False
        while True:
            chunk = f.read(8)
            if len(chunk) < 8:
                return False
            cid = chunk[:4]
            size = int.from_bytes(chunk[4:8], "little")
            if cid == b"data":
                remaining = os.path.getsize(path) - f.tell()
                if size == 0 or size > remaining:
                    size = remaining
                data = f.read(size)
                break
            if size & 1:
                size += 1
            f.seek(size, 1)
    if not data:
        return False
    tmp = path + ".tmp"
    with open(tmp, "wb") as out:
        out.write(data)
    os.replace(tmp, path)
    return True


def status_label(mode):
    if mode == STATUSMODE_AVAILABLE:
        return "Available"
    return STATUS_LABELS.get(mode, "")


def volume_debug_log(msg):
    """Temporary diagnostics: append volume events to a temp-file log.

    Never raises - logging failures must not affect the app.
    """
    try:
        path = os.path.join(os.environ.get("TEMP", os.getcwd()),
                            "collider_volume_debug.log")
        with open(path, "a", encoding="utf-8") as f:
            f.write(time.strftime("[%Y-%m-%d %H:%M:%S] ") + str(msg) + "\n")
    except Exception:
        pass


class Client(TeamTalk):
    """Event-driven TeamTalk client."""

    def __init__(self, hwnd=None, event_msg=0):
        super().__init__(hwnd=hwnd, uMsg=event_msg)
        self._events = queue.Queue()
        # uid -> gain factor, for media-volume writes the DLL ignores while
        # the target user has no active media stream (retried on stream start)
        self._pending_media_volume = {}
        self._running = False
        self._thread = None
        self.my_user_id = 0
        self.nickname = ""
        self.username = ""
        self.connected = False
        self.logged_in = False
        self.my_channel_id = 0
        self._channels = {}  # channel_id -> channel dict, built from events
        self._user_accounts = []
        # In-memory only: raw account passwords from admin listings, used to
        # preserve the existing password when an account is edited.
        self._account_passwords = {}
        # In-memory only: channel passwords known to an admin, used to join
        # private channels without asking for the password again.
        self._channel_passwords = {}
        self._bans = []
        self._server_stats = {}
        self._cmd_complete = True  # no server command in flight initially
        self._streaming_media_file = None
        self._recording_channel_id = 0
        self._recording_path = None
        self._pending_join_cmd_id = 0
        self._pending_join_channel_id = 0
        self._desktop_sharing = False
        self._desktop_share_stop = None
        self._desktop_sessions = {}
        self._desktop_seq = 0
        self._desktop_pending = {}
        self._desktop_pending_lock = threading.Lock()
        self._desktop_last_event = {}
        self._desktop_transfer_remain = 0
        self._desktop_transfer_session = 0
        self._pfp_accum = {}
        self._pfp_last_sent = 0.0
        self._pfp_from_uid = 0
        self._known_peers = set()  # other ColliderTalk clients seen this session
        self._voice_changer = VoiceChanger()
        self._voice_lock = threading.RLock()
        self._voice_block_active = False
        self._voice_block_event_enabled = False
        self._voice_input_active = False
        self._voice_fallback_requested = False
        self._voice_engine_failed_effect = None
        self._voice_input_stream_id = 0
        self._input_device_id = None
        self._qt_mic_source = None
        self._qt_mic_io = None
        self._qt_mic_timer = None
        self._qt_mic_pending = bytearray()
        self._qt_mic_channels = 1
        self._qt_mic_sample_rate = 48000
        self._qt_mic_last_ts = 0.0
        self._qt_mic_device_desc = ""
        self._mic_enabled = True
        self._voice_activation_enabled = False
        self._voice_activation_level = 0.05
        self._voice_jobs = queue.Queue(maxsize=200)
        self._voice_fail_count = 0
        self._voice_worker_stop = False
        self._voice_worker = threading.Thread(target=self._voice_worker_loop, daemon=True)
        self._voice_worker.start()
        self._desktop_audio = None
        self._desktop_audio_stream = None
        self._desktop_audio_streaming = False
        self._desktop_audio_self_muted = False
        self._desktop_audio_starting = False
        self._desktop_audio_gen = 0
        self._desktop_audio_volume = 1.0
        self._desktop_audio_mode = "desktop"
        self._desktop_audio_pid = None
        self._desktop_audio_exclude_screen_reader = False

    def start(self):
        if not self._running:
            self._running = True
            self._thread = threading.Thread(target=self._poll_loop, daemon=True)
            self._thread.start()

    def stop(self):
        self._running = False
        if self._thread:
            self._thread.join(timeout=1.0)
            self._thread = None
        try:
            self.stop_camera()
        except Exception:
            pass
        try:
            self.stop_desktop_share()
        except Exception:
            pass
        self._desktop_sessions = {}
        try:
            self.stop_desktop_audio_share()
        except Exception:
            pass
        try:
            with self._voice_lock:
                self._stop_qt_mic_locked(restore_mic=False)
        except Exception:
            pass
        self._voice_worker_stop = True
        try:
            self._voice_jobs.put_nowait(None)
        except Exception:
            pass
        try:
            if self._voice_worker is not None:
                self._voice_worker.join(timeout=0.5)
        except Exception:
            pass
        try:
            self.disconnect()
        except Exception:
            pass
        try:
            self.closeTeamTalk()
        except Exception:
            return

    def _poll_loop(self):
        while self._running:
            try:
                self.runEventLoop(50)
            except Exception:
                time.sleep(0.05)
            try:
                self._flush_desktop_pending()
            except Exception:
                pass

    def pump_messages(self, wait_ms=0, max_events=100):
        processed = 0
        while processed < max_events:
            try:
                self.runEventLoop(wait_ms if processed == 0 else 0)
            except Exception:
                return processed
            else:
                processed += 1
                if processed < max_events:
                    pass
        return processed

    def drain_events(self):
        out = []
        while True:
            try:
                out.append(self._events.get_nowait())
            except queue.Empty:
                return out

    def _emit(self, name, **payload):
        self._events.put((name, payload))

    def start_connect(self, host, tcp_port, udp_port, encrypted=False):
        self.connected = False
        self._channels = {}
        self._channel_passwords.clear()
        return self.connect(host, int(tcp_port), int(udp_port), 0, 0, bool(encrypted))

    def do_login(self, nickname, username, password, clientname='ColliderTalk'):
        self.nickname = nickname
        self.username = username
        self.logged_in = False
        return self.doLogin(nickname, username or '', password or '', clientname)

    def do_logout(self):
        self.logged_in = False
        return self.doLogout()

    def join_channel(self, channel_id, password=''):
        password = str(password or '')
        if not password:
            # Admins receive the channel password from the server, so fill
            # it in automatically for private channels.
            try:
                password = self.admin_channel_password(channel_id)
            except Exception:
                password = ''
        cmd_id = self.doJoinChannelByID(_num(channel_id), password)
        self._pending_join_cmd_id = _num(cmd_id)
        self._pending_join_channel_id = _num(channel_id)
        return cmd_id

    def join_channel_by_path(self, path, password=''):
        cid = self.getChannelIDFromPath(path)
        if not cid:
            return 0
        return self.join_channel(cid, password)

    def leave_channel(self):
        self.stop_camera()
        self.stop_desktop_audio_share()
        self.stop_desktop_share()
        try:
            with self._voice_lock:
                self._stop_qt_mic_locked(restore_mic=True)
        except Exception:
            pass
        self.my_channel_id = 0
        return self.doLeaveChannel()

    def my_channel(self):
        return _num(self.getMyChannelID())

    def send_channel_message(self, content, channel_id=0):
        if not channel_id:
            channel_id = self.my_channel()
        for msg in buildTextMessage(content, TextMsgType.MSGTYPE_CHANNEL, nChannelID=channel_id):
            self.doTextMessage(msg)
        return True

    def send_user_message(self, content, to_user_id):
        for msg in buildTextMessage(content, TextMsgType.MSGTYPE_USER, nToUserID=int(to_user_id)):
            self.doTextMessage(msg)
        return True

    def send_broadcast_message(self, content):
        for msg in buildTextMessage(content, TextMsgType.MSGTYPE_BROADCAST):
            self.doTextMessage(msg)
        return True

    PFP_PREFIX = 'CTPFP|'
    _PFP_CHUNK = 380
    def send_profile_picture(self, force=False):
        import base64
        import hashlib
        try:
            import profile as profile_mod
            data = profile_mod.get_wire_bytes()
        except Exception:
            return False
        if not data:
            return False
        now = time.time()
        if not force:
            if now - getattr(self, '_pfp_last_sent', 0) < 5.0:
                return True
        self._pfp_last_sent = now
        digest = hashlib.md5(data).hexdigest()[:8]
        b64 = base64.b64encode(data).decode('ascii')
        total = max(1, -(-len(b64) // self._PFP_CHUNK))
        payloads = []
        for idx in range(total):
            chunk = b64[idx * self._PFP_CHUNK:(idx + 1) * self._PFP_CHUNK]
            payloads.append(f'{self.PFP_PREFIX}{digest}|{idx + 1}/{total}|{chunk}')
        return self._send_avatar_chunks(payloads)

    def _avatar_targets(self):
        '''User IDs of other ColliderTalk clients that should receive avatars.'''

        me = int(self.my_user_id or 0)
        try:
            me = me or _num(self.getMyUserID())
        except Exception:
            pass
        candidates = {uid for uid in self._known_peers if uid if uid != me}
        try:
            for u in self.channel_users(self.my_channel()):
                uid = int(u.get('user_id', 0) or 0)
                if uid and uid != me:
                    candidates.add(uid)
        except Exception:
            pass

        # TeamTalk message type 4 (custom) is also how TTCom/PowerCom sends
        # "custom private messages".  TTCom shows any type-4 message that is
        # not a typing notification as a DM.  Send avatar chunks only to
        # other ColliderTalk clients so TTCom/PowerCom users do not get them.
        targets = set()
        for uid in candidates:
            try:
                info = self.user(uid)
            except Exception:
                info = None
            if not info:
                continue
            if _is_collidertalk_client_name(info.get('client_name', '')):
                targets.add(uid)
        return sorted(targets)

    def _send_avatar_chunks(self, payloads):
        targets = self._avatar_targets()
        sent_any = False
        for uid in targets:
            for payload in payloads:
                try:
                    for msg in buildTextMessage(payload, TextMsgType.MSGTYPE_CUSTOM, nToUserID=int(uid)):
                        self.doTextMessage(msg)
                    sent_any = True
                except Exception:
                    return sent_any
        return sent_any

    def _handle_pfp_message(self, message):
        '''Returns True if the message was an avatar chunk and was consumed.'''

        import base64
        prefix = self.PFP_PREFIX
        if not message.startswith(prefix):
            return False
        try:
            rest = message[len(prefix):]
            digest, seq_part, chunk = rest.split('|', 2)
            idx, total = seq_part.split('/')
            idx, total = int(idx), int(total)
            if total < 1 or total > 200 or idx < 1 or idx > total:
                return True
            key = int(getattr(self, '_pfp_from_uid', 0)), str(digest)
            accum = self._pfp_accum.setdefault(key, {'parts': {}, 'total': total})
            accum['parts'][idx] = chunk
            uid = key[0]
            if len(accum['parts']) < accum['total']:
                return True
            b64 = ''.join((accum['parts'][i] for i in range(1, accum['total'] + 1)))
            del self._pfp_accum[key]
            data = base64.b64decode(b64, validate=False)
            if not data:
                return True
            import profile as profile_mod
            username = ''
            try:
                info = self.user(uid)
                if info:
                    username = info.get('username') or info.get('nickname') or ''
            except Exception:
                pass
            else:
                if not username:
                    return True
                if profile_mod.save_avatar(username, data):
                    self._emit('avatar_updated', user_id=uid, username=username)
        except Exception:
            pass
        return True

    def change_nickname(self, nickname):
        return self.doChangeNickname(nickname)

    def change_status(self, mode, message=''):
        return self.doChangeStatus(int(mode), message or '')

    def init_duplex(self, input_device_id, output_device_id):
        in_id = int(input_device_id or 0)
        out_id = int(output_device_id or 0)
        prev_in = getattr(self, "_input_device_id", None)
        self._input_device_id = in_id
        if in_id or out_id:
            result = bool(_InitSoundDuplexDevices(self._tt, in_id, out_id))
        else:
            try:
                from TeamTalk5 import _InitSoundInputDevice, _InitSoundOutputDevice
                in_ok = bool(_InitSoundInputDevice(self._tt, in_id))
                out_ok = bool(_InitSoundOutputDevice(self._tt, out_id))
            except Exception:
                result = bool(_InitSoundDuplexDevices(self._tt, in_id, out_id))
            else:
                result = in_ok or out_ok
        if prev_in is not None and prev_in != in_id:
            try:
                with self._voice_lock:
                    if self._qt_mic_source is not None or self._voice_input_active:
                        self._stop_qt_mic_locked(restore_mic=True)
                        if self._voice_effect_active() and self._mic_enabled and self._in_voice_channel():
                            self._start_qt_mic_locked()
            except Exception:
                pass
        return result

    def set_mic_enabled(self, enabled):
        with self._voice_lock:
            self._mic_enabled = bool(enabled)
            if self._voice_effect_active() and (self._qt_mic_source is not None or self._voice_input_active):
                if not enabled:
                    self._stop_qt_mic_locked(restore_mic=False)
                    try:
                        _EnableVoiceTransmission(self._tt, False)
                    except Exception:
                        pass
                    try:
                        _EnableVoiceActivation(self._tt, False)
                    except Exception:
                        pass
                    return True
                if not self._in_voice_channel():
                    return True
                if self._qt_mic_source is None:
                    self._start_qt_mic_locked()
                return True
            ok = bool(_EnableVoiceTransmission(self._tt, bool(enabled)))
            if enabled and self._voice_effect_active() and self._in_voice_channel():
                if self._qt_mic_source is None:
                    self._start_qt_mic_locked()
            return ok

    def set_output_muted(self, muted):
        return bool(_SetSoundOutputMute(self._tt, bool(muted)))

    def set_input_gain(self, gain_float):
        level = max(0, min(1.0, float(gain_float)))
        return bool(_SetSoundInputGainLevel(self._tt, int(level * SOUND_GAIN_DEFAULT)))

    def set_output_volume(self, volume_float):
        vol = max(0.0, min(1.0, float(volume_float)))
        return bool(_SetSoundOutputVolume(self._tt, int(vol * SOUND_VOLUME_MAX)))

    def set_voice_activation(self, enabled, level_float=0.05):
        with self._voice_lock:
            self._voice_activation_enabled = bool(enabled)
            self._voice_activation_level = float(level_float)
            if self._voice_effect_active() and (self._qt_mic_source is not None or self._voice_input_active):
                return True
            ok = bool(_EnableVoiceActivation(self._tt, bool(enabled)))
            if ok and enabled:
                _SetVoiceActivationLevel(self._tt, int(max(0.0, min(1.0, level_float)) * SOUND_GAIN_DEFAULT))
            return ok

    def apply_audio_settings(self, settings):
        effects = SoundDeviceEffects()
        effects.bEnableAGC = bool(settings.get('agc', True))
        effects.bEnableDenoise = bool(settings.get('denoise', True))
        effects.bEnableEchoCancellation = bool(settings.get('echo_cancellation', True))
        _SetSoundDeviceEffects(self._tt, effects)
        pre = AudioPreprocessor()
        webrtc = WebRTCAudioPreprocessor()
        webrtc.preamplifier_bEnable = True
        webrtc.preamplifier_fFixedGainFactor = max(0.0, min(10.0, float(settings.get('input_gain', 1.0) or 1.0)))
        webrtc.echocanceller_bEnable = bool(settings.get('echo_cancellation', True))
        webrtc.noisesuppression_bEnable = bool(settings.get('denoise', True))
        webrtc.noisesuppression_nLevel = 1
        webrtc.gaincontroller2_bEnable = bool(settings.get('agc', True))
        webrtc.gaincontroller2_fixeddigital_fGainDB = 0.0
        webrtc.gaincontroller2_adaptivedigital_bEnable = True
        webrtc.gaincontroller2_adaptivedigital_fHeadRoomDB = 3.0
        webrtc.gaincontroller2_adaptivedigital_fMaxGainDB = 30.0
        webrtc.gaincontroller2_adaptivedigital_fInitialGainDB = 15.0
        pre.nPreprocessor = 4
        pre.u.webrtc = webrtc
        _SetSoundInputPreprocessEx(self._tt, pre)
        self.set_input_gain(float(settings.get('input_gain', 1.0)))
        self.set_output_volume(float(settings.get('output_volume', 100)) / 100.0)

    def _legacy_set_voice_effect(self, effect_name):
        '''Deprecated WebRTC parameter based effect (kept for reference).
        
        Available effects map to WebRTC audio preprocessor parameter adjustments.
        True effects like chorus, flanger, vibrato, 8-bit, alien, monster require
        DSP algorithms not exposed in the TeamTalk5 SDK; these mappings create
        perceptual voice changes using available gain/preprocessor parameters.
        
        Args:
            effect_name: One of: none, robot, deep, pitch_up, pitch_down, 
                         echo, telephone, chipmunk, walkie_talkie, megaphone,
                         whisper, and other perceptual effect names.
        '''

        EFFECT_PARAMETERS = {'none': {'preamplifier_fFixedGainFactor': 1.0, 'noisesuppression_nLevel': 1, 'echocanceller_bEnable': True, 'gaincontroller2_bEnable': True, 'gaincontroller2_fixeddigital_fGainDB': 0.0, 'gaincontroller2_adaptivedigital_fMaxGainDB': 30.0, 'gaincontroller2_adaptivedigital_fHeadRoomDB': 3.0}, 'robot': {'preamplifier_fFixedGainFactor': 2.0, 'noisesuppression_nLevel': 3, 'echocanceller_bEnable': False, 'gaincontroller2_bEnable': True, 'gaincontroller2_fixeddigital_fGainDB': -10.0, 'gaincontroller2_adaptivedigital_fMaxGainDB': 20.0, 'gaincontroller2_adaptivedigital_fHeadRoomDB': 2.0}, 'deep': {'preamplifier_fFixedGainFactor': 1.5, 'noisesuppression_nLevel': 1, 'echocanceller_bEnable': True, 'gaincontroller2_bEnable': True, 'gaincontroller2_fixeddigital_fGainDB': 5.0, 'gaincontroller2_adaptivedigital_fMaxGainDB': 25.0, 'gaincontroller2_adaptivedigital_fHeadRoomDB': 5.0}, 'pitch_up': {'preamplifier_fFixedGainFactor': 2.0, 'noisesuppression_nLevel': 1, 'echocanceller_bEnable': True, 'gaincontroller2_bEnable': True, 'gaincontroller2_fixeddigital_fGainDB': 0.0, 'gaincontroller2_adaptivedigital_fMaxGainDB': 10.0, 'gaincontroller2_adaptivedigital_fHeadRoomDB': 3.0}, 'pitch_down': {'preamplifier_fFixedGainFactor': 0.5, 'noisesuppression_nLevel': 1, 'echocanceller_bEnable': True, 'gaincontroller2_bEnable': True, 'gaincontroller2_fixeddigital_fGainDB': 0.0, 'gaincontroller2_adaptivedigital_fMaxGainDB': 5.0, 'gaincontroller2_adaptivedigital_fHeadRoomDB': 3.0}, 'echo': {'preamplifier_fFixedGainFactor': 1.0, 'noisesuppression_nLevel': 1, 'echocanceller_bEnable': False, 'gaincontroller2_bEnable': True, 'gaincontroller2_fixeddigital_fGainDB': 3.0, 'gaincontroller2_adaptivedigital_fMaxGainDB': 15.0, 'gaincontroller2_adaptivedigital_fHeadRoomDB': 5.0}, 'telephone': {'preamplifier_fFixedGainFactor': 1.0, 'noisesuppression_nLevel': 1, 'echocanceller_bEnable': True, 'gaincontroller2_bEnable': True, 'gaincontroller2_fixeddigital_fGainDB': -5.0, 'gaincontroller2_adaptivedigital_fMaxGainDB': 10.0, 'gaincontroller2_adaptivedigital_fHeadRoomDB': 2.0}, 'chipmunk': {'preamplifier_fFixedGainFactor': 3.0, 'noisesuppression_nLevel': 2, 'echocanceller_bEnable': True, 'gaincontroller2_bEnable': True, 'gaincontroller2_fixeddigital_fGainDB': 10.0, 'gaincontroller2_adaptivedigital_fMaxGainDB': 15.0, 'gaincontroller2_adaptivedigital_fHeadRoomDB': 3.0}, 'walkie_talkie': {'preamplifier_fFixedGainFactor': 1.5, 'noisesuppression_nLevel': 2, 'echocanceller_bEnable': True, 'gaincontroller2_bEnable': True, 'gaincontroller2_fixeddigital_fGainDB': 3.0, 'gaincontroller2_adaptivedigital_fMaxGainDB': 10.0, 'gaincontroller2_adaptivedigital_fHeadRoomDB': 3.0}, 'megaphone': {'preamplifier_fFixedGainFactor': 3.0, 'noisesuppression_nLevel': 1, 'echocanceller_bEnable': False, 'gaincontroller2_bEnable': True, 'gaincontroller2_fixeddigital_fGainDB': 8.0, 'gaincontroller2_adaptivedigital_fMaxGainDB': 15.0, 'gaincontroller2_adaptivedigital_fHeadRoomDB': 3.0}, 'whisper': {'preamplifier_fFixedGainFactor': 0.3, 'noisesuppression_nLevel': 3, 'echocanceller_bEnable': True, 'gaincontroller2_bEnable': True, 'gaincontroller2_fixeddigital_fGainDB': -20.0, 'gaincontroller2_adaptivedigital_fMaxGainDB': 5.0, 'gaincontroller2_adaptivedigital_fHeadRoomDB': 2.0}}
        if effect_name in EFFECT_PARAMETERS:
            params = EFFECT_PARAMETERS[effect_name]
        else:
            params = EFFECT_PARAMETERS['none']
        from TeamTalk5 import WebRTCAudioPreprocessor, AudioPreprocessor
        pre = AudioPreprocessor()
        ok = bool(_GetSoundInputPreprocessEx(self._tt, ctypes.byref(pre)))
        applied = False
        if ok:
            pre.nPreprocessor = 4
            if hasattr(pre, 'u') and hasattr(pre.u, 'webrtc'):
                wp = pre.u.webrtc
                for param_name, param_value in params.items():
                    setattr(wp, param_name, param_value)
                _SetSoundInputPreprocessEx(self._tt, pre)
                applied = True
        return applied

    # Voice changer (ported from TeamTalk X)
    # ------------------------------------------------------------------
    def _voice_effect_active(self):
        try:
            return bool(self._voice_changer.is_active())
        except Exception:
            return False

    def _log_voice(self, message):
        try:
            print(message, flush=True)
        except Exception:
            pass

    def _clear_voice_jobs(self):
        try:
            while True:
                self._voice_jobs.get_nowait()
        except queue.Empty:
            pass

    def _in_voice_channel(self):
        try:
            if bool(self.my_channel()):
                return True
        except Exception:
            pass
        return bool(getattr(self, "my_channel_id", 0))

    def _restore_normal_mic(self):
        try:
            if self._voice_activation_enabled:
                ok = bool(_EnableVoiceActivation(self._tt, True))
                if ok:
                    _SetVoiceActivationLevel(
                        self._tt,
                        int(max(0.0, min(1.0, self._voice_activation_level)) * SOUND_GAIN_DEFAULT))
            else:
                _EnableVoiceTransmission(self._tt, bool(self._mic_enabled))
        except Exception:
            pass

    def _find_qt_input_device(self):
        from PySide6.QtMultimedia import QMediaDevices
        devices = QMediaDevices.audioInputs()
        default = QMediaDevices.defaultAudioInput()
        wanted = ""
        try:
            devs, _din, _dout = self.get_sound_devices()
            dev_id = getattr(self, "_input_device_id", None)
            if dev_id is not None:
                for d in devs:
                    if int(d.get("device_id", -1)) == int(dev_id):
                        wanted = (d.get("name") or "").strip()
                        break
        except Exception:
            pass
        if wanted:
            low = wanted.lower()
            for d in devices:
                if (d.description() or "").strip().lower() == low:
                    return d
            for d in devices:
                if (d.description() or "").strip().lower().startswith(low[:24]):
                    return d
        return default

    def _start_qt_mic_locked(self):
        """Capture the mic with Qt and feed processed audio into TeamTalk.

        This is the same route TeamTalk X uses: QAudioSource for the raw
        microphone, DSP in the worker thread, then TT_InsertAudioBlock.
        TeamTalk's normal microphone stays active until captured audio is
        ready, so any failure leaves the microphone working.
        """
        if not self._mic_enabled or not self._voice_effect_active():
            return False
        if self._qt_mic_source is not None:
            return True
        if self._voice_engine_failed_effect == self._voice_changer.effect:
            return False
        try:
            from PySide6.QtCore import QCoreApplication, QTimer
            from PySide6.QtMultimedia import QAudioSource, QAudioFormat, QAudio
        except Exception as exc:
            self._log_voice(f"[VoiceChanger] QtMultimedia not available: {exc}")
            self._voice_engine_failed_effect = self._voice_changer.effect
            return False
        try:
            device = self._find_qt_input_device()
            if device is None or device.isNull():
                self._log_voice("[VoiceChanger] no microphone device for capture")
                self._voice_engine_failed_effect = self._voice_changer.effect
                return False
            fmt = QAudioFormat()
            fmt.setSampleRate(48000)
            fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
            ch = 1
            fmt.setChannelCount(ch)
            if not device.isFormatSupported(fmt):
                ch = 2
                fmt.setChannelCount(ch)
                if not device.isFormatSupported(fmt):
                    pref = device.preferredFormat()
                    fmt.setSampleRate(int(pref.sampleRate() or 48000))
                    ch = 1
                    fmt.setChannelCount(ch)
                    if not device.isFormatSupported(fmt):
                        ch = 2
                        fmt.setChannelCount(ch)
                        if not device.isFormatSupported(fmt):
                            self._log_voice("[VoiceChanger] microphone format not supported")
                            self._voice_engine_failed_effect = self._voice_changer.effect
                            return False
            src = QAudioSource(device, fmt)
            try:
                src.setBufferSize(int(fmt.sampleRate() * 2 * ch // 10))
            except Exception:
                pass
            io = src.start()
            if io is None or getattr(src.error(), 'value', src.error()) != 0:
                try:
                    src.stop()
                except Exception:
                    pass
                self._log_voice("[VoiceChanger] could not start microphone capture")
                self._voice_engine_failed_effect = self._voice_changer.effect
                return False
            self._qt_mic_source = src
            self._qt_mic_io = io
            self._qt_mic_channels = ch
            self._qt_mic_sample_rate = int(fmt.sampleRate())
            self._qt_mic_device_desc = (device.description() or "")
            self._qt_mic_pending = bytearray()
            self._qt_mic_last_ts = time.monotonic()
            self._voice_input_active = False
            self._voice_block_active = False
            self._voice_fallback_requested = False
            self._voice_input_stream_id = (self._voice_input_stream_id + 1) or 1
            self._voice_changer._reset_state()
            io.readyRead.connect(self._on_qt_mic_ready)
            if QCoreApplication.instance() is not None:
                if self._qt_mic_timer is None:
                    timer = QTimer()
                    timer.setInterval(400)
                    timer.timeout.connect(self._qt_mic_tick)
                    self._qt_mic_timer = timer
                self._qt_mic_timer.start()
            return True
        except Exception as exc:
            self._log_voice(f"[VoiceChanger] mic capture start failed: {exc}")
            self._voice_engine_failed_effect = self._voice_changer.effect
            try:
                self._stop_qt_mic_locked(restore_mic=False)
            except Exception:
                pass
            return False

    def _stop_qt_mic_locked(self, restore_mic=True):
        was_input = self._voice_input_active or self._voice_block_active
        self._voice_input_active = False
        self._voice_block_active = False
        self._voice_fallback_requested = False
        self._voice_fail_count = 0
        self._clear_voice_jobs()
        io = self._qt_mic_io
        src = self._qt_mic_source
        self._qt_mic_io = None
        self._qt_mic_source = None
        self._qt_mic_pending = bytearray()
        timer = self._qt_mic_timer
        if timer is not None:
            try:
                timer.stop()
            except Exception:
                pass
        if io is not None:
            try:
                io.readyRead.disconnect(self._on_qt_mic_ready)
            except Exception:
                pass
        if src is not None:
            try:
                src.stop()
            except Exception:
                pass
        if was_input:
            try:
                _InsertAudioBlock(self._tt, None)
            except Exception:
                pass
        if restore_mic:
            self._restore_normal_mic()

    def _on_qt_mic_ready(self):
        try:
            io = self._qt_mic_io
            if io is None:
                return
            data = io.readAll()
            if data is None:
                return
            raw = bytes(data)
            if not raw:
                return
            now = time.monotonic()
            with self._voice_lock:
                if not (self._mic_enabled and self._voice_effect_active()):
                    return
                self._qt_mic_last_ts = now
                self._qt_mic_pending.extend(raw)
                sr = int(self._qt_mic_sample_rate or 48000)
                ch = max(1, int(self._qt_mic_channels or 1))
                block_frames = max(1, sr // 100)  # 10 ms blocks, like TeamTalk X
                block_bytes = block_frames * 2 * ch
                if not self._voice_input_active:
                    # Wait for ~40 ms of audio before replacing the normal mic.
                    if len(self._qt_mic_pending) < block_bytes * 4:
                        return
                    try:
                        _EnableVoiceTransmission(self._tt, False)
                    except Exception:
                        pass
                    try:
                        _EnableVoiceActivation(self._tt, False)
                    except Exception:
                        pass
                    self._voice_input_active = True
                    self._voice_block_active = True
                    self._voice_fail_count = 0
                pending = self._qt_mic_pending
                while len(pending) >= block_bytes:
                    block = bytes(pending[:block_bytes])
                    del pending[:block_bytes]
                    job = (block, block_frames, sr, ch, self._voice_input_stream_id)
                    if self._voice_jobs.full():
                        try:
                            self._voice_jobs.get_nowait()
                        except queue.Empty:
                            pass
                    try:
                        self._voice_jobs.put_nowait(job)
                    except queue.Full:
                        pass
        except Exception as exc:
            self._log_voice(f"[QtMic] readyRead error: {exc}")

    def _qt_mic_tick(self):
        # UI-thread watchdog: fall back to the normal mic if capture/insert fails.
        try:
            with self._voice_lock:
                src = self._qt_mic_source
                if src is None:
                    return
                if self._voice_fallback_requested:
                    self._log_voice("[VoiceChanger] audio input rejected, restoring normal mic")
                    self._stop_qt_mic_locked(restore_mic=True)
                    return
                try:
                    from PySide6.QtMultimedia import QAudio
                    if getattr(src.error(), 'value', src.error()) != 0:
                        self._log_voice("[VoiceChanger] mic capture error, restoring normal mic")
                        self._stop_qt_mic_locked(restore_mic=True)
                        return
                    if getattr(src.state(), 'value', src.state()) == getattr(QAudio.State.StoppedState, 'value', QAudio.State.StoppedState):
                        self._log_voice("[VoiceChanger] mic capture stopped, restoring normal mic")
                        self._stop_qt_mic_locked(restore_mic=True)
                        return
                except Exception:
                    pass
                if self._qt_mic_last_ts and (time.monotonic() - self._qt_mic_last_ts) > 3.0:
                    self._log_voice("[VoiceChanger] mic capture stalled, restoring normal mic")
                    self._stop_qt_mic_locked(restore_mic=True)
        except Exception:
            pass

    def set_voice_effect(self, effect_name, echo_reverb=None):
        """Select a TeamTalk X voice effect.

        Raw mic audio is captured with Qt and processed audio is sent to
        TeamTalk as voice input (TT_InsertAudioBlock), like TeamTalk X.
        """
        name = normalize_effect(effect_name)
        with self._voice_lock:
            cfg = None
            if echo_reverb:
                cfg = dict(self._voice_changer.echo_reverb)
                cfg.update(echo_reverb)
            self._voice_changer.set_effect(name, cfg)
            self._voice_engine_failed_effect = None
            if not self._voice_effect_active():
                self._stop_qt_mic_locked(restore_mic=True)
                return True
            if self._qt_mic_source is not None or self._voice_input_active:
                self._stop_qt_mic_locked(restore_mic=True)
            if self._mic_enabled and self._in_voice_channel():
                self._start_qt_mic_locked()
            return True

    def set_voice_echo_reverb(self, config):
        """Update the Echo & Reverb settings (TeamTalk X dialog values)."""
        with self._voice_lock:
            self._voice_changer.set_echo_reverb(config)
            if self._voice_changer.effect == "echo_reverb":
                self.set_voice_effect("echo_reverb", config)
            return True

    def refresh_voice_processing(self):
        """Start (or re-start) voice changer audio after joining a channel."""
        with self._voice_lock:
            if self._voice_effect_active() and self._mic_enabled and self._in_voice_channel():
                if self._qt_mic_source is None and not self._voice_input_active:
                    self._voice_engine_failed_effect = None
                    self._start_qt_mic_locked()
            elif not self._voice_effect_active():
                if self._qt_mic_source is not None or self._voice_input_active:
                    self._stop_qt_mic_locked(restore_mic=True)

    def _voice_worker_process(self, job):
        raw, n_samples, sr, channels, stream_id = job
        with self._voice_lock:
            if not (self._voice_effect_active() and self._voice_input_active):
                return
            if not self._mic_enabled:
                return
            pcm = self._voice_changer.process_bytes(raw, sr, channels)
            if not pcm:
                return
            out_buf = ctypes.create_string_buffer(pcm, len(pcm))
            out_block = AudioBlock()
            out_block.nStreamID = stream_id if stream_id else 1
            out_block.nSampleRate = sr
            out_block.nChannels = channels
            out_block.lpRawAudio = ctypes.cast(out_buf, ctypes.c_void_p)
            out_block.nSamples = n_samples
            out_block.uSampleIndex = 0
            out_block.uStreamTypes = STREAMTYPE_VOICE
            try:
                ok = bool(_InsertAudioBlock(self._tt, ctypes.byref(out_block)))
            except Exception as exc:
                ok = False
                self._log_voice(f"[VoiceChanger] insert failed: {exc}")
            if ok:
                self._voice_fail_count = 0
                return
            self._voice_fail_count += 1
            if self._voice_fail_count >= 50:
                self._voice_fallback_requested = True

    def _voice_worker_loop(self):
        while not self._voice_worker_stop:
            try:
                job = self._voice_jobs.get(timeout=0.2)
            except queue.Empty:
                continue
            if job is None:
                break
            try:
                self._voice_worker_process(job)
            except Exception as exc:
                self._log_voice(f"[VoiceChanger] worker error: {exc}")

    def set_desktop_audio_volume(self, volume):
        try:
            self._desktop_audio_volume = float(volume)
            if self._desktop_audio:
                self._desktop_audio.set_volume(float(volume))
        except Exception:
            pass

    def start_desktop_audio_share(self, volume=1.0, mode="desktop",
                                  target_pid=None, exclude_screen_reader=False):
        """Start desktop audio capture and stream it as media-file audio.

        Runs in a background thread so the window never blocks while Windows
        audio capture and the media stream are set up. Receivers control the
        audio with Media File Volume (not Voice Volume).

        mode is "desktop" (entire desktop, optionally without the screen
        reader) or "application" (only target_pid and its child processes).
        """
        try:
            self._desktop_audio_volume = float(volume)
        except Exception:
            pass
        mode = "application" if str(mode).lower() == "application" and target_pid else "desktop"
        try:
            pid = int(target_pid) if mode == "application" and target_pid else None
        except Exception:
            pid = None
            mode = "desktop"
        with self._voice_lock:
            if self._desktop_audio_streaming or self._desktop_audio_starting:
                return True
            try:
                if not self.my_channel():
                    return False
            except Exception:
                return False
            self._desktop_audio_mode = mode
            self._desktop_audio_pid = pid
            self._desktop_audio_exclude_screen_reader = bool(exclude_screen_reader)
            self._desktop_audio_gen += 1
            gen = self._desktop_audio_gen
            self._desktop_audio_starting = True
        threading.Thread(
            target=self._desktop_audio_start_worker,
            args=(gen, mode, pid, bool(exclude_screen_reader)), daemon=True
        ).start()
        return True

    def _desktop_audio_start_worker(self, gen, mode="desktop", target_pid=None,
                                    exclude_screen_reader=False):
        stream = None
        capture = None
        url = ""
        ok = False
        reset_debug_log()
        debug_log(f"desktop audio share requested gen={gen} mode={mode} pid={target_pid} exclude_sr={exclude_screen_reader}")
        try:
            stream = LivePcmStream()
            capture = DesktopAudioCapture(
                mode=mode, target_pid=target_pid,
                exclude_screen_reader=exclude_screen_reader)

            def _on_pcm(pcm, sr, ch, ts_sec=None):
                stream.push(pcm, sr, ch, ts_sec)

            if not capture.start(_on_pcm, self._desktop_audio_volume):
                raise RuntimeError("desktop capture failed to start")
            if not capture.ready.wait(4.0) or capture.error:
                raise RuntimeError(capture.error or "desktop capture timed out")
            url = stream.start(capture.sample_rate or 48000, capture.channels or 2)
            playback = MediaFilePlayback()
            playback.uOffsetMSec = 0
            playback.bPaused = False
            ok = bool(_StartStreamingMediaFileToChannelEx(
                self._tt, url, ctypes.byref(playback), None))
            debug_log(f"StartStreamingMediaFileToChannelEx -> {ok}")
            if not ok:
                raise RuntimeError("streaming media file start failed")
        except Exception as exc:
            debug_log(f"desktop audio start failed: {exc}")
            self._log_voice(f"[DesktopAudio] {exc}")
            ok = False
        with self._voice_lock:
            current = self._desktop_audio_starting and gen == self._desktop_audio_gen
            if not ok or not current:
                if ok:
                    try:
                        self.stopStreamingMediaFileToChannel()
                    except Exception:
                        pass
                try:
                    if capture is not None:
                        capture.stop()
                except Exception:
                    pass
                try:
                    if stream is not None:
                        stream.stop()
                except Exception:
                    pass
                if current:
                    self._desktop_audio_starting = False
                return
            self._desktop_audio = capture
            self._desktop_audio_stream = stream
            self._desktop_audio_streaming = True
            self._desktop_audio_starting = False
            self._streaming_media_file = url
        # The sender already hears the desktop sound directly.  Mute the
        # media-file playback of our own user so it is not heard twice.
        try:
            me = int(self.my_user_id or 0)
            if me and self.set_user_muted(me, True, "media"):
                with self._voice_lock:
                    if self._desktop_audio_gen == gen and self._desktop_audio_streaming:
                        self._desktop_audio_self_muted = True
                        self._log_voice("[DesktopAudio] own media playback muted")
                    else:
                        self.set_user_muted(me, False, "media")
        except Exception:
            pass
        self._emit("desktop_audio_share_started")

    def stop_desktop_audio_share(self):
        with self._voice_lock:
            was = self._desktop_audio_streaming
            self._desktop_audio_gen += 1
            self._desktop_audio_starting = False
            self._desktop_audio_streaming = False
            capture = self._desktop_audio
            stream = self._desktop_audio_stream
            self._desktop_audio = None
            self._desktop_audio_stream = None
            self_muted = self._desktop_audio_self_muted
            self._desktop_audio_self_muted = False
        if self_muted:
            try:
                me = int(self.my_user_id or 0)
                if me:
                    self.set_user_muted(me, False, "media")
                    self._log_voice("[DesktopAudio] own media playback restored")
            except Exception:
                pass
        if capture is not None or stream is not None:
            debug_log("desktop audio share stopping")
            try:
                self.stopStreamingMediaFileToChannel()
            except Exception:
                pass
            try:
                if capture is not None:
                    capture.stop()
            except Exception:
                pass
            try:
                if stream is not None:
                    stream.stop()
            except Exception:
                pass
            if self._streaming_media_file and str(self._streaming_media_file).startswith("http://127.0.0.1"):
                self._streaming_media_file = None
        if was:
            self._emit("desktop_audio_share_stopped")
        return True

    def is_desktop_audio_sharing(self):
        return bool(self._desktop_audio_streaming or self._desktop_audio_starting)

    def set_user_volume(self, user_id, volume_float, stream="voice"):
        """Set per-user volume. volume_float is a GAIN FACTOR (1.0 = normal).

        SDK scale is permille gain: raw = factor * 1000, range [0..32000],
        SOUND_VOLUME_DEFAULT == 1000 (NOT 32000).
        """
        from TeamTalk5 import _SetUserVolume, StreamType
        vol = max(0.0, min(float(volume_float), SOUND_VOLUME_MAX / 1000.0))
        if str(stream) == "media":
            stream_type = int(StreamType.STREAMTYPE_MEDIAFILE_AUDIO)
        else:
            stream_type = int(StreamType.STREAMTYPE_VOICE)
        raw = int(vol * 1000)
        res = bool(_SetUserVolume(self._tt, int(user_id), stream_type, raw))
        try:
            from config import APP_VERSION
        except Exception:
            APP_VERSION = "?"
        if str(stream) == "media":
            # The DLL reports success but silently ignores media-volume
            # writes while the target has no active media stream. Verify,
            # and defer the request until their media playback starts.
            took = self._volume_took_effect(int(user_id), raw)
            volume_debug_log(
                f"v{APP_VERSION} set_user_volume uid={user_id} stream={stream} "
                f"factor={vol} raw={raw} tt_ok={res} took={took}")
            if took:
                self._pending_media_volume.pop(int(user_id), None)
            else:
                self._pending_media_volume[int(user_id)] = vol
                volume_debug_log(
                    f"deferred media volume uid={user_id} factor={vol} "
                    f"(applies when they start streaming media)")
        else:
            volume_debug_log(
                f"v{APP_VERSION} set_user_volume uid={user_id} stream={stream} "
                f"factor={vol} raw={raw} tt_ok={res}")
        return res

    def _volume_took_effect(self, user_id, expected_raw):
        """True if the user's stored media volume now matches expected."""
        try:
            u = self.getUser(user_id)
            return abs(int(u.nVolumeMediaFile) - int(expected_raw)) <= 10
        except Exception:
            return False

    def set_user_stereo(self, user_id, stream="voice", mute_left=False, mute_right=False):
        """Set per-user stereo playback enable bits.

        TT_SetUserStereo takes bLeftSpeaker/bRightSpeaker where TRUE
        means "play in that speaker", FALSE means "do not play" (= the
        channel is muted). So the mute flags are INVERTED before the
        SDK call.
        """
        from TeamTalk5 import _SetUserStereo, StreamType
        if str(stream) == "media":
            stream_type = int(StreamType.STREAMTYPE_MEDIAFILE_AUDIO)
        else:
            stream_type = int(StreamType.STREAMTYPE_VOICE)
        return bool(_SetUserStereo(self._tt, int(user_id), stream_type,
                                   not bool(mute_left), not bool(mute_right)))

    def set_user_muted(self, user_id, muted, stream="voice"):
        from TeamTalk5 import _SetUserMute, StreamType
        if str(stream) == "media":
            # The SDK registers the mute against the exact type of the stream
            # blocks being received. Media-file audio arrives as
            # STREAMTYPE_MEDIAFILE_AUDIO (0x04), NOT the STREAMTYPE_MEDIAFILE
            # aggregate (0x0C) - using the aggregate never matches and the
            # mute silently fails. Matches the official TeamTalk clients.
            stream_type = int(StreamType.STREAMTYPE_MEDIAFILE_AUDIO)
        else:
            stream_type = int(StreamType.STREAMTYPE_VOICE)
        # TT_SetUserMute takes separate left/right flags; a real mute must
        # silence BOTH stereo channels or stereo media keeps playing.
        return bool(_SetUserMute(self._tt, int(user_id), stream_type,
                                 bool(muted), bool(muted)))

    # ------------------------------------------------------------------
    # Subscriptions (what is received from each remote user)
    # ------------------------------------------------------------------
    def subscribe_user(self, user_id, subscriptions):
        """Start receiving the given message/stream types from a user."""
        try:
            return bool(self.doSubscribe(_num(user_id), _num(subscriptions)))
        except Exception:
            return False

    def unsubscribe_user(self, user_id, subscriptions):
        """Stop receiving the given message/stream types from a user."""
        try:
            return bool(self.doUnsubscribe(_num(user_id), _num(subscriptions)))
        except Exception:
            return False

    # ------------------------------------------------------------------
    # Recording
    # ------------------------------------------------------------------
    def start_recording(self, path, channel_id=None):
        # SDK signature: (instance, nChannelID, filename, AudioFileFormat)
        if channel_id is None:
            channel_id = self.my_channel()
        try:
            ok = bool(_StartRecordingMuxedAudioFileEx(
                self._tt, int(channel_id or 0), str(path),
                AudioFileFormat.AFF_MP3_64KBIT_FORMAT))
            if ok:
                self._recording_channel_id = int(channel_id or 0)
                self._recording_path = str(path)
            return ok
        except Exception:
            return False

    def stop_recording(self, channel_id=None):
        # Stop needs the same channel ID that start_recording used.
        if channel_id is None:
            channel_id = getattr(self, "_recording_channel_id", 0) or self.my_channel()
        path = getattr(self, "_recording_path", None)
        self._recording_path = None
        try:
            ok = bool(_StopRecordingMuxedAudioFileEx(self._tt, int(channel_id or 0)))
        except Exception:
            ok = False
        finally:
            self._recording_channel_id = 0
        # The SDK writes MP3 audio inside a WAV (RIFF) wrapper. Strip the
        # wrapper so the file is a real MP3 that players and Explorer see.
        if path:
            try:
                strip_wav_wrapper(path)
            except Exception:
                pass
        return ok

    # ------------------------------------------------------------------
    # Media file streaming
    # ------------------------------------------------------------------
    def start_media_stream(self, path):
        try:
            if self._desktop_audio_streaming or self._desktop_audio_starting:
                self.stop_desktop_audio_share()
            playback = MediaFilePlayback()
            playback.uOffsetMSec = 0
            playback.bPaused = False
            ok = bool(_StartStreamingMediaFileToChannelEx(
                self._tt, str(path), ctypes.byref(playback), None
            ))
            if ok:
                self._streaming_media_file = str(path)
            return ok
        except Exception:
            return False

    def stop_media_stream(self):
        try:
            ok = bool(self.stopStreamingMediaFileToChannel())
            self._streaming_media_file = None
            return ok
        except Exception:
            return False

    def current_media_stream(self):
        return self._streaming_media_file

    # ------------------------------------------------------------------
    # Desktop sharing
    # ------------------------------------------------------------------
    def start_desktop_share(self, fps=10):
        if self._desktop_sharing:
            return True
        try:
            if not self.my_channel():
                return False
        except Exception:
            return False

        stop_event = threading.Event()
        self._desktop_share_stop = stop_event
        self._desktop_sharing = True

        interval = 1.0 / max(1, min(10, int(fps)))
        desktop_hwnd = ctypes.windll.user32.GetDesktopWindow()

        tx_flag = 0x00000400  # CLIENT_TX_DESKTOP

        def _share_loop():
            while not stop_event.is_set():
                # Wait until the previous bitmap transmission is done.
                wait_start = time.time()
                while not stop_event.is_set() and (self.getFlags() & tx_flag):
                    if time.time() - wait_start > 30.0:
                        break
                    stop_event.wait(0.02)
                if stop_event.is_set():
                    break
                if self.getFlags() & tx_flag:
                    if stop_event.wait(0.1):
                        break
                    continue
                try:
                    _SendDesktopWindowFromHWND(
                        self._tt,
                        ctypes.c_void_p(int(desktop_hwnd)),
                        DESKTOP_BITMAP_FORMAT,
                        DESKTOPPROTOCOL_ZLIB_1,
                    )
                except Exception:
                    break
                # Wait for this bitmap transfer to finish before the next one.
                wait_start = time.time()
                while not stop_event.is_set() and (self.getFlags() & tx_flag):
                    if time.time() - wait_start > 30.0:
                        break
                    stop_event.wait(0.02)
                if stop_event.wait(interval):
                    break

        threading.Thread(target=_share_loop, daemon=True, name="DesktopShare").start()
        self._emit("desktop_share_started")
        return True

    def stop_desktop_share(self):
        was = self._desktop_sharing
        self._desktop_sharing = False
        if self._desktop_share_stop:
            self._desktop_share_stop.set()
            self._desktop_share_stop = None
        try:
            _CloseDesktopWindow(self._tt)
        except Exception:
            pass
        if was:
            self._emit("desktop_share_stopped")
        return True

    def is_desktop_sharing(self):
        return bool(self._desktop_sharing)

    # ------------------------------------------------------------------
    # File transfer
    # ------------------------------------------------------------------
    def channel_files(self, channel_id=0):
        if not channel_id:
            channel_id = self.my_channel()
        count = ctypes.c_int()
        try:
            _GetChannelFiles(self._tt, int(channel_id), None, ctypes.byref(count))
            files = (RemoteFile * count.value)()
            _GetChannelFiles(self._tt, int(channel_id), files, ctypes.byref(count))
        except Exception:
            return []
        return [remotefile_to_dict(f) for f in files]

    def send_file(self, local_path, channel_id=0):
        if not channel_id:
            channel_id = self.my_channel()
        return _num(_DoSendFile(self._tt, int(channel_id), str(local_path)))

    def recv_file(self, file_id, local_path, channel_id=0):
        if not channel_id:
            channel_id = self.my_channel()
        return _num(_DoRecvFile(self._tt, int(channel_id), int(file_id), str(local_path)))

    def delete_file(self, file_id, channel_id=0):
        if not channel_id:
            channel_id = self.my_channel()
        return _num(_DoDeleteFile(self._tt, int(channel_id), int(file_id)))

    def cancel_transfer(self, transfer_id):
        try:
            return bool(_CancelFileTransfer(self._tt, int(transfer_id)))
        except Exception:
            return False

    def transfer_info(self, transfer_id):
        try:
            ft = FileTransfer()
            if _GetFileTransferInfo(self._tt, int(transfer_id), ctypes.byref(ft)):
                return filetransfer_to_dict(ft)
        except Exception:
            pass
        return None

    # ------------------------------------------------------------------
    # Video capture (webcam send)
    # ------------------------------------------------------------------
    def get_video_capture_devices(self):
        count = ctypes.c_int()
        try:
            _GetVideoCaptureDevices(None, ctypes.byref(count))
            devs = (VideoCaptureDevice * count.value)()
            _GetVideoCaptureDevices(devs, ctypes.byref(count))
        except Exception:
            return []
        result = []
        for d in devs:
            formats = []
            for vf in d.videoFormats[:d.nVideoFormatsCount]:
                formats.append({"width": int(vf.nWidth),
                                "height": int(vf.nHeight),
                                "fps": int(vf.nFPS_Numerator),
                                "fps_denominator": int(vf.nFPS_Denominator),
                                "fourcc": int(vf.picFourCC)})
            result.append({
                "device_id": _s(d.szDeviceID),
                "name": _s(d.szDeviceName),
                "api": _s(d.szCaptureAPI),
                "formats": formats,
            })
        return result

    def start_camera(self, device, width=640, height=480, fps=15):
        try:
            device_id = device
            fmt_sel = None
            for d in self.get_video_capture_devices():
                if device in (d["device_id"], d["name"]):
                    device_id = d["device_id"]
                    if d["formats"]:
                        fmt_sel = min(d["formats"],
                                      key=lambda f: (abs(f["width"] - width)
                                                     + abs(f["height"] - height)))
                    break
            fmt = VideoFormat()
            if fmt_sel:
                fmt.nWidth = int(fmt_sel["width"])
                fmt.nHeight = int(fmt_sel["height"])
                fmt.nFPS_Numerator = int(fmt_sel["fps"])
                fmt.nFPS_Denominator = int(fmt_sel["fps_denominator"] or 1)
                fmt.picFourCC = int(fmt_sel["fourcc"])
            else:
                fmt.nWidth = int(width)
                fmt.nHeight = int(height)
                fmt.nFPS_Numerator = int(fps)
                fmt.nFPS_Denominator = 1
                fmt.picFourCC = 100  # FOURCC_I420
            ok = _InitVideoCaptureDevice(self._tt, str(device_id),
                                         ctypes.byref(fmt))
            if not ok:
                return False
            codec = VideoCodec()
            codec.nCodec = WEBM_VP8_CODEC
            codec.u.webm_vp8.rc_target_bitrate = 200000
            codec.u.webm_vp8.nEncodeDeadline = WEBM_VPX_DL_REALTIME
            return bool(_StartVideoCaptureTransmission(self._tt,
                                                       ctypes.byref(codec)))
        except Exception:
            return False

    def stop_camera(self):
        try:
            _StopVideoCaptureTransmission(self._tt)
        except Exception:
            pass
        try:
            _CloseVideoCaptureDevice(self._tt)
        except Exception:
            pass
        return True

    def acquire_user_video_frame(self, user_id=0):
        """Return the latest RGB32 webcam frame for a user as a dict.

        Pass user_id 0 for your own camera preview. Returns None when no
        frame is available. The frame bytes are copied before the SDK
        frame is released.
        """
        ptr = None
        try:
            ptr = _AcquireUserVideoCaptureFrame(self._tt, int(user_id or 0))
            if not ptr:
                return None
            frame = ptr.contents
            width = int(frame.nWidth)
            height = int(frame.nHeight)
            size = int(frame.nFrameBufferSize)
            if width <= 0 or height <= 0 or not frame.frameBuffer or size <= 0:
                return None
            expected = width * height * 4
            if size < expected:
                return None
            data = ctypes.string_at(frame.frameBuffer, expected)
            return {"width": width, "height": height,
                    "stream_id": int(frame.nStreamID), "bytes": data}
        except Exception:
            return None
        finally:
            if ptr:
                try:
                    _ReleaseUserVideoCaptureFrame(self._tt, ptr)
                except Exception:
                    pass


    # ------------------------------------------------------------------
    # Channel / user queries
    # ------------------------------------------------------------------
    def refresh_channels(self):
        # The channel tree is delivered via channel_new/update/remove events
        # after login; the local cache is read with channels().
        pass

    def channels(self):
        try:
            chans = self.getServerChannels() or []
        except Exception:
            chans = []
        if chans:
            result = [channel_to_dict(c) for c in chans]
        elif self._channels:
            result = list(self._channels.values())
        else:
            return []
        try:
            users = self.getServerUsers() or []
            counts = {}
            for u in users:
                cid = int(u.nChannelID)
                counts[cid] = counts.get(cid, 0) + 1
            for ch in result:
                ch["user_count"] = counts.get(ch["channel_id"], 0)
        except Exception:
            for ch in result:
                ch.setdefault("user_count", 0)
        return result

    def get_user(self, user_id):
        """Fresh snapshot of one user straight from the SDK (live volumes)."""
        try:
            u = self.getUser(int(user_id))
        except Exception as exc:
            volume_debug_log(f"get_user uid={user_id} EXC {exc!r}")
            return None
        try:
            d = user_to_dict(u)
        except Exception:
            volume_debug_log(f"get_user uid={user_id} dict failed")
            return None
        if d.get("user_id") != int(user_id):
            volume_debug_log(f"get_user uid={user_id} MISMATCH got uid={d.get('user_id')}")
            return None
        return d

    def channel_users(self, channel_id):
        try:
            users = self.getChannelUsers(int(channel_id)) or []
        except Exception:
            return []
        return [user_to_dict(u) for u in users]

    def server_users(self):
        try:
            users = self.getServerUsers() or []
        except Exception:
            return []
        return [user_to_dict(u) for u in users]

    def user(self, user_id):
        try:
            u = self.getUser(int(user_id))
        except Exception:
            return None
        return user_to_dict(u) if u else None

    def channels_need_refresh(self):
        # Overridden by UI flow after login; channel list is fetched live.
        pass

    def get_sound_devices(self):
        try:
            devs = self.getSoundDevices() or []
        except Exception:
            devs = []
        default_in, default_out = 0, 0
        try:
            default_in, default_out = self.getDefaultSoundDevices() or (0, 0)
        except Exception:
            pass
        if not devs:
            try:
                from TeamTalk5 import TeamTalk as RawTeamTalk
                temp_tt = RawTeamTalk()
                try:
                    devs = temp_tt.getSoundDevices() or []
                    default_in, default_out = temp_tt.getDefaultSoundDevices() or (default_in, default_out)
                finally:
                    try:
                        temp_tt.closeTeamTalk()
                    except Exception:
                        pass
            except Exception:
                pass
        result = []
        for d in devs:
            result.append({
                "device_id": int(d.nDeviceID),
                "name": (d.szDeviceName or "").strip(),
                "system": int(d.nSoundSystem),
                "max_input_channels": int(d.nMaxInputChannels),
                "max_output_channels": int(d.nMaxOutputChannels),
                "features": int(d.uSoundDeviceFeatures),
            })
        return result, _num(default_in), _num(default_out)

    # ------------------------------------------------------------------
    # Admin / moderation
    # ------------------------------------------------------------------
    def kick_user(self, user_id, channel_id=0):
        if not channel_id:
            channel_id = self.my_channel()
        return self.doKickUser(int(user_id), int(channel_id))

    def kick_user_from_server(self, user_id):
        return self.doKickUser(int(user_id), 0)

    def move_user(self, user_id, channel_id):
        return self.doMoveUser(int(user_id), int(channel_id))

    def ban_user(self, user_id, channel_id=0):
        if not channel_id:
            channel_id = self.my_channel()
        return self.doBanUser(int(user_id), int(channel_id))

    def ban_user_from_server(self, user_id):
        return self.doBanUser(int(user_id), 0)

    def ban_ip(self, ip, channel_id=0):
        if not channel_id:
            channel_id = self.my_channel()
        return self.doBanIPAddress(ip, int(channel_id))

    def unban_user(self, ip, channel_id=0):
        if not channel_id:
            channel_id = self.my_channel()
        return self.doUnBanUser(ip, int(channel_id))

    def set_channel_op(self, user_id, channel_id, is_operator):
        return self.doChannelOp(int(user_id), int(channel_id), bool(is_operator))

    def my_account_info(self):
        try:
            acc = self.getMyUserAccount()
        except Exception:
            return None
        if not acc:
            return None
        return {
            "username": _clean(acc.szUsername),
            "user_type": int(acc.uUserType),
            "user_rights": int(acc.uUserRights),
        }

    def is_admin_account(self):
        """True when the logged-in user has the TeamTalk admin user type."""
        try:
            acc = self.getMyUserAccount()
            if acc and (int(acc.uUserType) & 2):
                return True
        except Exception:
            pass
        try:
            info = self.my_account_info()
            if info and (int(info.get("user_type", 0) or 0) & 2):
                return True
        except Exception:
            pass
        return False

    def admin_channel_password(self, channel_id):
        """Return a channel password for admins only, or an empty string."""
        if not self.is_admin_account():
            return ""
        cid = int(channel_id or 0)
        if not cid:
            return ""
        try:
            c = self.getChannel(cid)
            if c and bool(c.bPassword):
                pw = _clean(c.szPassword)
                if pw:
                    self._channel_passwords[cid] = pw
                    return pw
        except Exception:
            pass
        return self._channel_passwords.get(cid, "")

    def is_channel_operator(self, channel_id, user_id=0):
        try:
            uid = int(user_id or 0) or int(self.my_user_id or 0) or _num(self.getMyUserID())
            return bool(self.isChannelOperator(int(uid), int(channel_id)))
        except Exception:
            return False

    # ------------------------------------------------------------------
    # Channel properties / sharing / transmission control
    # ------------------------------------------------------------------
    def channel_details(self, channel_id):
        try:
            c = self.getChannel(int(channel_id))
        except Exception:
            return None
        if not c:
            return None
        return {
            "channel_id": int(c.nChannelID),
            "parent_id": int(c.nParentID),
            "name": _clean(c.szName),
            "topic": _clean(c.szTopic),
            "has_password": bool(c.bPassword),
            "max_users": int(c.nMaxUsers),
            "type_flags": int(c.uChannelType),
            "permanent": bool(int(c.uChannelType) & 0x0001),
        }

    def create_channel(self, name, parent_id=0, topic="", password="",
                       max_users=0, permanent=False):
        from TeamTalk5 import Channel, ChannelType
        ch = Channel()
        ch.nParentID = int(parent_id or 0)
        ch.szName = str(name or "").strip()
        if topic:
            ch.szTopic = str(topic)
        if max_users:
            ch.nMaxUsers = int(max_users)
        if password:
            ch.szPassword = str(password)
            ch.bPassword = True
        if permanent:
            ch.uChannelType = int(ch.uChannelType) | int(ChannelType.CHANNEL_PERMANENT)
        return self.doMakeChannel(ch)

    def update_channel(self, channel_id, fields):
        from TeamTalk5 import ChannelType
        c = self.getChannel(int(channel_id))
        if "name" in fields:
            c.szName = str(fields["name"] or "")
        if "topic" in fields:
            c.szTopic = str(fields["topic"] or "")
        if "max_users" in fields:
            c.nMaxUsers = int(fields["max_users"] or 0)
        if "password" in fields:
            pw = str(fields["password"] or "")
            c.szPassword = pw
            c.bPassword = bool(pw)
            cid = int(channel_id)
            if pw:
                self._channel_passwords[cid] = pw
            else:
                self._channel_passwords.pop(cid, None)
        if "permanent" in fields:
            bit = int(ChannelType.CHANNEL_PERMANENT)
            flags = int(c.uChannelType)
            c.uChannelType = (flags | bit) if fields["permanent"] else (flags & ~bit)
        return self.doUpdateChannel(c)

    def channel_path(self, channel_id):
        cid = int(channel_id or 0)
        if not cid:
            return ""
        try:
            path = str(self.getChannelPath(cid) or "").strip()
            if path:
                return path if path.startswith("/") else "/" + path
        except Exception:
            pass
        try:
            by_id = {int(c.get("channel_id", 0)): c for c in self.channels()}
            parts = []
            seen = set()
            cur = cid
            while cur and cur in by_id and cur not in seen:
                seen.add(cur)
                ch = by_id[cur]
                parts.append(str(ch.get("name", "") or ""))
                cur = int(ch.get("parent_id", 0) or 0)
            if parts:
                return "/" + "/".join(reversed(parts))
        except Exception:
            pass
        return ""

    def is_user_transmit_allowed(self, channel_id, user_id, stream_type):
        try:
            from TeamTalk5 import ChannelType, TT_TRANSMITUSERS_MAX
            c = self.getChannel(int(channel_id))
            uid = int(user_id or 0)
            st = int(stream_type)
            classroom = bool(int(c.uChannelType) & int(ChannelType.CHANNEL_CLASSROOM))
            for i in range(int(TT_TRANSMITUSERS_MAX)):
                if int(c.transmitUsers[i][0]) == uid and (int(c.transmitUsers[i][1]) & st) == st:
                    return classroom
            return not classroom
        except Exception:
            return True

    def set_user_transmit_allowed(self, channel_id, user_id, stream_type, allow):
        from TeamTalk5 import ChannelType, TT_TRANSMITUSERS_MAX
        c = self.getChannel(int(channel_id))
        uid = int(user_id or 0)
        st = int(stream_type)
        n = int(TT_TRANSMITUSERS_MAX)
        classroom = bool(int(c.uChannelType) & int(ChannelType.CHANNEL_CLASSROOM))
        clear = (not allow) if classroom else bool(allow)
        if clear:
            for i in range(n):
                if int(c.transmitUsers[i][0]) == uid:
                    newmask = int(c.transmitUsers[i][1]) & ~st
                    c.transmitUsers[i][1] = newmask
                    if newmask == 0:
                        for j in range(i, n - 1):
                            c.transmitUsers[j][0] = c.transmitUsers[j + 1][0]
                            c.transmitUsers[j][1] = c.transmitUsers[j + 1][1]
                        c.transmitUsers[n - 1][0] = 0
                        c.transmitUsers[n - 1][1] = 0
                    break
        else:
            existing = False
            for i in range(n):
                if int(c.transmitUsers[i][0]) == uid:
                    c.transmitUsers[i][1] = int(c.transmitUsers[i][1]) | st
                    existing = True
                    break
            if not existing:
                for i in range(n):
                    if int(c.transmitUsers[i][0]) == 0:
                        c.transmitUsers[i][0] = uid
                        c.transmitUsers[i][1] = st
                        break
        return self.doUpdateChannel(c)

    def unban_banned_entry(self, ban):
        from TeamTalk5 import BannedUser
        b = BannedUser()
        b.szIPAddress = str(ban.get("ip_address", "") or "")
        b.szChannelPath = str(ban.get("channel_path", "") or "")
        b.szBanTime = str(ban.get("ban_time", "") or "")
        b.szNickname = str(ban.get("nickname", "") or "")
        b.szUsername = str(ban.get("username", "") or "")
        b.uBanTypes = int(ban.get("ban_types", 0) or 0)
        b.szOwner = str(ban.get("owner", "") or "")
        return self.doUnbanUserEx(b)

    def begin_list_bans(self, channel_id=0):
        """Ask the server for bans; results arrive via onBannedUser()."""
        self._bans = []
        self._cmd_complete = False
        self.doListBans(int(channel_id), 0, 1000)

    def begin_list_user_accounts(self):
        """Ask the server for accounts. Results arrive asynchronously via
        onUserAccount(); poll _cmd_complete (never block the GUI thread)."""
        self._user_accounts = []
        self._cmd_complete = False
        cmd_id = self.doListUserAccounts(0, 1000)
        self._listing_cmd_id = int(cmd_id)
        volume_debug_log(f"[srv] LIST_ACCOUNTS issued -> cmd_id={cmd_id}")
        return cmd_id

    def create_user_account(self, username, password, user_type, note="",
                            init_channel=""):
        from TeamTalk5 import UserAccount
        acc = UserAccount()
        acc.szUsername = username
        acc.szPassword = password
        acc.uUserType = int(user_type)
        acc.szNote = note
        acc.szInitChannel = init_channel
        return self.doNewUserAccount(acc)

    def update_user_account(self, username, user_type, note="", init_channel="",
                            user_rights=0, password=None):
        """Modify an existing account. A blank password keeps the old one."""
        from TeamTalk5 import UserAccount
        acc = UserAccount()
        acc.szUsername = username
        if password:
            acc.szPassword = password
        else:
            acc.szPassword = self._account_passwords.get(str(username).lower(), "")
        acc.uUserType = int(user_type)
        acc.uUserRights = int(user_rights or 0)
        acc.szNote = note or ""
        acc.szInitChannel = init_channel or ""
        return self.doNewUserAccount(acc)

    def delete_user_account(self, username):
        return self.doDeleteUserAccount(username)

    def begin_query_server_stats(self):
        """Query server statistics; result arrives via onServerStatistics()."""
        self._server_stats = {}
        self._cmd_complete = False
        self.doQueryServerStats()

    def update_server(self, props_dict):
        from TeamTalk5 import ServerProperties
        sp = ServerProperties()
        for k in ("szServerName", "szMOTD", "szMOTDRaw", "nMaxUsers",
                  "nMaxLoginAttempts", "nMaxLoginsPerIPAddress",
                  "nMaxVoiceTxPerSecond", "nMaxVideoCaptureTxPerSecond",
                  "nMaxMediaFileTxPerSecond", "nMaxDesktopTxPerSecond",
                  "nMaxTotalTxPerSecond", "bAutoSave", "nUserTimeout",
                  "szAccessToken"):
            if k in props_dict:
                setattr(sp, k, props_dict[k])
        return self.doUpdateServer(sp)

    def get_server_properties(self):
        try:
            sp = self.getServerProperties()
        except Exception:
            return None
        if not sp:
            return None
        return {
            "szServerName": _s(sp.szServerName),
            "szMOTD": _s(sp.szMOTD),
            "szMOTDRaw": _s(sp.szMOTDRaw),
            "nMaxUsers": int(sp.nMaxUsers),
            "nUserTimeout": int(sp.nUserTimeout),
            "nTcpPort": int(sp.nTcpPort),
            "nUdpPort": int(sp.nUdpPort),
            "szServerVersion": _s(sp.szServerVersion),
            "szServerProtocolVersion": _s(sp.szServerProtocolVersion),
        }

    # ------------------------------------------------------------------
    # SDK event handlers -> UI events
    # ------------------------------------------------------------------
    def onConnectSuccess(self):
        self.connected = True
        self._emit("connect_success")

    def onConnectFailed(self):
        self.connected = False
        self._emit("connect_failed")

    def onConnectCryptError(self, errmsg):
        self._emit("connect_crypt_error", message=str(getattr(errmsg, "szErrorMsg", "") or ""))

    def onConnectionLost(self):
        self.connected = False
        self.logged_in = False
        self._emit("connection_lost")

    def onCmdError(self, cmdId, errmsg):
        msg = str(getattr(errmsg, "szErrorMsg", "") or "")
        volume_debug_log(f"[srv] CMD_ERROR cmd={cmdId} err={int(getattr(errmsg, 'nErrorNo', 0) or 0)} text={msg!r}")
        if int(cmdId) == self._pending_join_cmd_id:
            self._pending_join_cmd_id = 0
            self._pending_join_channel_id = 0
        self._emit("cmd_error", command=int(cmdId), message=msg)

    def onCmdMyselfLoggedIn(self, userid, useraccount):
        self.logged_in = True
        self.my_user_id = int(userid)
        self._emit("login_success", user_id=int(userid))

    def onCmdMyselfLoggedOut(self):
        self.logged_in = False
        self._emit("logged_out")

    def onCmdMyselfKickedFromChannel(self, channelid, user):
        self.my_channel_id = 0
        self._emit("kicked_from_channel", channel_id=int(channelid),
                   user=user_to_dict(user))

    def onCmdUserLoggedIn(self, user):
        self._remember_peer(user)
        self._emit("user_logged_in", user=user_to_dict(user))

    def onCmdUserLoggedOut(self, user):
        u = user_to_dict(user)
        self._known_peers.discard(int(u.get("user_id", 0) or 0))
        self._pending_media_volume.pop(int(u.get("user_id", 0) or 0), None)
        self._emit("user_logged_out", user=u)

    def onCmdUserUpdate(self, user):
        self._remember_peer(user)
        self._emit("user_update", user=user_to_dict(user))

    def onCmdUserJoinedChannel(self, user):
        self._remember_peer(user)
        self._emit("user_joined", user=user_to_dict(user))

    def _remember_peer(self, user):
        try:
            uid = int(user.nUserID)
            me = int(self.my_user_id or 0) or _num(self.getMyUserID())
            if not uid or uid == me:
                return
            # Only remember ColliderTalk peers.  TTCom/PowerCom uses custom
            # message type 4 for private messages, so never send avatar
            # chunks to those clients.
            client_name = _clean(getattr(user, "szClientName", ""))
            if _is_collidertalk_client_name(client_name):
                self._known_peers.add(uid)
        except Exception:
            pass

    def onCmdUserLeftChannel(self, channelid, user):
        self._emit("user_left", channel_id=int(channelid),
                   user=user_to_dict(user))

    def onCmdUserTextMessage(self, textmessage):
        message = textmessage_to_dict(textmessage)
        text = str(message.get("message", "") or "")
        self._pfp_from_uid = int(message.get("from_user_id", 0) or 0)
        # Avatar-sync chunks must never reach the chat, whatever their shape.
        if text.lstrip().startswith(self.PFP_PREFIX):
            self._handle_pfp_message(text)
            return
        # Other app-specific custom messages stay internal too.
        if int(message.get("msg_type", 0)) == TextMsgType.MSGTYPE_CUSTOM:
            return
        if self._handle_pfp_message(text):
            return
        if not text.strip():
            return
        self._emit("text_message", message=message)

    def onCmdChannelNew(self, channel):
        try:
            d = channel_to_dict(channel)
            self._channels[d["channel_id"]] = d
            self._remember_channel_password(d["channel_id"], channel)
            self._emit("channel_new", channel=d)
        except Exception as e:
            print(f"[onCmdChannelNew] error: {e}", flush=True)

    def onCmdChannelUpdate(self, channel):
        try:
            d = channel_to_dict(channel)
            self._channels[d["channel_id"]] = d
            self._remember_channel_password(d["channel_id"], channel)
            self._emit("channel_update", channel=d)
        except Exception as e:
            print(f"[onCmdChannelUpdate] error: {e}")

    def onCmdChannelRemove(self, channel):
        try:
            d = channel_to_dict(channel)
            self._channels.pop(d["channel_id"], None)
            self._channel_passwords.pop(d["channel_id"], None)
            self._emit("channel_remove", channel=d)
        except Exception as e:
            print(f"[onCmdChannelRemove] error: {e}")

    def _remember_channel_password(self, channel_id, channel):
        try:
            cid = int(channel_id or 0)
            if not cid:
                return
            pw = _clean(channel.szPassword) if bool(channel.bPassword) else ""
            if pw:
                self._channel_passwords[cid] = pw
            else:
                self._channel_passwords.pop(cid, None)
        except Exception:
            pass

    def onCmdServerUpdate(self, serverproperties):
        self._emit("server_update")

    def onUserStateChange(self, user):
        try:
            state = int(getattr(user, "uUserState", 0) or 0)
            uid = int(getattr(user, "nUserID", 0) or 0)
            if (state & USERSTATE_MEDIAFILE_AUDIO) and uid in self._pending_media_volume:
                vol = self._pending_media_volume.pop(uid, None)
                if vol is not None:
                    ok = self.set_user_volume(uid, vol, stream="media")
                    volume_debug_log(
                        f"flushed deferred media volume uid={uid} factor={vol} tt_ok={ok}")
        except Exception as exc:
            volume_debug_log(f"pending media flush error: {exc!r}")
        self._emit("user_state_change", user=user_to_dict(user))

    def onUserAccount(self, useraccount):
        # Dispatched by the SDK for each entry while listing accounts
        try:
            account = useraccount_to_dict(useraccount)
            try:
                self._account_passwords[str(account.get("username", "")).lower()] = _clean(useraccount.szPassword)
            except Exception:
                pass
            self._user_accounts.append(account)
            self._emit("user_account", account=account)
            volume_debug_log(f"[srv] ACCOUNT received: {account.get('username')!r} (total={len(self._user_accounts)})")
        except Exception as exc:
            volume_debug_log(f"[srv] ACCOUNT parse FAILED: {exc!r}")

    def onUserAccountNew(self, useraccount):
        account = useraccount_to_dict(useraccount)
        self._emit("user_account_new", account=account)

    def onUserAccountRemove(self, useraccount):
        self._emit("user_account_remove", account=useraccount_to_dict(useraccount))

    def onBannedUser(self, banneduser):
        ban = banneduser_to_dict(banneduser)
        self._bans.append(ban)
        self._emit("banned_user", ban=ban)

    def onServerStatistics(self, serverstatistics):
        self._server_stats = serverstats_to_dict(serverstatistics)
        self._emit("server_statistics", stats=dict(self._server_stats))

    def onSoundDeviceAdded(self, sounddevice):
        self._emit("sound_device_changed")

    def onSoundDeviceRemoved(self, sounddevice):
        self._emit("sound_device_changed")

    def onSoundDeviceUnplugged(self, sounddevice):
        self._emit("sound_device_changed")

    def onSoundDeviceNewDefaultInput(self, sounddevice):
        self._emit("sound_device_changed")

    def onSoundDeviceNewDefaultOutput(self, sounddevice):
        self._emit("sound_device_changed")

    def onCmdProcessing(self, cmdId, complete):
        # complete=True when a server command chain (lists, queries) finishes
        self._cmd_complete = bool(complete)
        volume_debug_log(f"[srv] PROCESSING cmd={cmdId} complete={complete}")

    def onCmdSuccess(self, cmdId):
        if int(cmdId) == self._pending_join_cmd_id:
            channel_id = self.my_channel()
            if not channel_id:
                channel_id = self._pending_join_channel_id
            self.my_channel_id = int(channel_id or 0)
            try:
                self.refresh_voice_processing()
            except Exception:
                pass
            self._emit("my_channel_joined", channel_id=self.my_channel_id)
            self._pending_join_cmd_id = 0
            self._pending_join_channel_id = 0

    def onInternalError(self, clienterrormsg):
        msg = str(getattr(clienterrormsg, "szErrorMsg", "") or "")
        self._emit("internal_error", message=msg)

    def onCmdFileNew(self, remotefile):
        self._emit("file_new", file=remotefile_to_dict(remotefile))

    def onCmdFileRemove(self, remotefile):
        self._emit("file_remove", file=remotefile_to_dict(remotefile))

    def onFileTransfer(self, filetransfer):
        self._emit("file_transfer", transfer=filetransfer_to_dict(filetransfer))

    def onUserVideoFrame(self, nUserID, nStreamType):
        self._emit("user_video_frame", user_id=_num(nUserID),
                   stream_type=_num(nStreamType))

    def onUserDesktopWindow(self, nUserID, desktopwindow):
        try:
            uid = int(nUserID)
            if uid == self.my_user_id:
                self._desktop_sessions.pop(uid, None)
                self._desktop_last_event.pop(uid, None)
                with self._desktop_pending_lock:
                    self._desktop_pending.pop(uid, None)
                return
            # TeamTalk 5.23: the event only carries the session ID (union
            # first INT32).  Blocks update the bitmap in place, so fetch it
            # after the updates stop, otherwise the bitmap is still partial.
            session_id = _num(desktopwindow.nWidth)
            if session_id <= 0:
                self._desktop_last_event.pop(uid, None)
                with self._desktop_pending_lock:
                    self._desktop_pending.pop(uid, None)
                self._desktop_sessions.pop(uid, None)
                self._emit("desktop_frame", user_id=uid)
                return
            now = time.time()
            self._desktop_last_event[uid] = now
            with self._desktop_pending_lock:
                self._desktop_pending[uid] = (now + 0.15, session_id)
        except Exception as e:
            print(f"[onUserDesktopWindow] error: {e}", flush=True)

    def onDesktopWindowTransfer(self, nSessionID, nBytesRemain):
        try:
            self._desktop_transfer_session = _num(nSessionID)
            self._desktop_transfer_remain = _num(nBytesRemain)
        except Exception:
            pass

    def _flush_desktop_pending(self):
        now = time.time()
        ready = []
        with self._desktop_pending_lock:
            for uid, (due, session_id) in list(self._desktop_pending.items()):
                if now >= due:
                    ready.append((uid, session_id))
                    self._desktop_pending.pop(uid, None)
        for uid, session_id in ready:
            try:
                dwp = _AcquireUserDesktopWindow(self._tt, uid)
                if not dwp:
                    continue
                try:
                    dw = dwp.contents
                    width = _num(dw.nWidth)
                    height = _num(dw.nHeight)
                    bpl = _num(dw.nBytesPerLine)
                    buf_size = _num(dw.nFrameBufferSize)
                    if width <= 0 or height <= 0 or buf_size <= 0 or not dw.frameBuffer:
                        continue
                    data = ctypes.string_at(dw.frameBuffer, buf_size)
                    fields = {
                        "width": width,
                        "height": height,
                        "bmp_format": _num(dw.bmpFormat),
                        "bytes_per_line": bpl,
                        "session_id": _num(dw.nSessionID),
                        "data": data,
                        "ts": time.time(),
                    }
                finally:
                    _ReleaseUserDesktopWindow(self._tt, dwp)
                self._desktop_seq += 1
                fields["seq"] = self._desktop_seq
                self._desktop_sessions[uid] = fields
                self._emit("desktop_frame", user_id=uid)
            except Exception as e:
                print(f"[_flush_desktop_pending] error: {e}", flush=True)

    def desktop_sessions(self):
        self._flush_desktop_pending()
        now = time.time()
        return {
            uid: {"width": s["width"], "height": s["height"],
                  "seq": s["seq"], "age": now - s["ts"],
                  "session_id": s.get("session_id", 0)}
            for uid, s in self._desktop_sessions.items()
        }

    def take_desktop_frame(self, user_id):
        self._flush_desktop_pending()
        session = self._desktop_sessions.get(int(user_id))
        return dict(session) if session else None

    def drop_desktop_session(self, user_id):
        uid = int(user_id)
        self._desktop_sessions.pop(uid, None)
        self._desktop_last_event.pop(uid, None)
        with self._desktop_pending_lock:
            self._desktop_pending.pop(uid, None)

    def prune_desktop_sessions(self, max_age=20.0):
        now = time.time()
        with self._desktop_pending_lock:
            pending = set(self._desktop_pending)
        stale = []
        for uid, s in self._desktop_sessions.items():
            if uid in pending:
                continue
            last = max(float(s["ts"]), float(self._desktop_last_event.get(uid, 0.0)))
            if now - last > max_age:
                stale.append(uid)
        for uid in stale:
            del self._desktop_sessions[uid]

    def onUserRecordMediaFile(self, userid, mediafileinfo):
        pass

    def onUserAudioBlock(self, nUserID, nStreamType):
        # The voice changer captures the microphone directly with Qt, like
        # TeamTalk X, so TeamTalk audio-block events are not used.
        return

    def onStreamMediaFile(self, mediafileinfo):
        self._emit("stream_media_file", media=mediafileinfo_to_dict(mediafileinfo))


# ----------------------------------------------------------------------
# Conversion helpers (ctypes structs -> plain dicts)
# ----------------------------------------------------------------------

def _clean(value):
    try:
        s = str(value)
    except Exception:
        return ""
    return s.replace("\x00", "").strip()


def user_to_dict(u):
    if u is None:
        return None
    return {
        "user_id": int(u.nUserID),
        "username": _clean(u.szUsername),
        "nickname": _clean(u.szNickname),
        "channel_id": int(u.nChannelID),
        "user_type": int(u.uUserType),
        "ip_address": _clean(u.szIPAddress),
        "status_mode": int(u.nStatusMode),
        "status_message": _clean(u.szStatusMsg),
        "user_state": int(u.uUserState),
        "volume_voice": int(u.nVolumeVoice),
        "volume_media": int(u.nVolumeMediaFile),
        "stereo_voice_left": bool(u.stereoPlaybackVoice[0]),
        "stereo_voice_right": bool(u.stereoPlaybackVoice[1]),
        "stereo_media_left": bool(u.stereoPlaybackMediaFile[0]),
        "stereo_media_right": bool(u.stereoPlaybackMediaFile[1]),
        "client_name": _clean(u.szClientName),
        "is_talking": bool(int(u.uUserState) & 0x00000001),   # USERSTATE_VOICE
        "is_muted": bool(int(u.uUserState) & 0x00000002),     # USERSTATE_MUTE_VOICE
        "is_camera_on": bool(int(u.uUserState) & 0x00000010), # USERSTATE_VIDEOCAPTURE
    }


def channel_to_dict(c):
    if c is None:
        return None
    return {
        "channel_id": int(c.nChannelID),
        "parent_id": int(c.nParentID),
        "name": _clean(c.szName),
        "topic": _clean(c.szTopic),
        "has_password": bool(c.bPassword),
        "type_flags": int(c.uChannelType),
        "max_users": int(c.nMaxUsers),
    }


def textmessage_to_dict(m):
    return {
        "msg_type": int(m.nMsgType),
        "from_user_id": int(m.nFromUserID),
        "from_username": _clean(m.szFromUsername),
        "to_user_id": int(m.nToUserID),
        "channel_id": int(m.nChannelID),
        "message": _clean(m.szMessage),
        "more": bool(m.bMore),
    }


def useraccount_to_dict(a):
    # Security: the server returns each account's password in listings.
    # Never store or surface it - account passwords are set only when
    # creating an account, never displayed afterwards.
    return {
        "username": _clean(a.szUsername),
        "password": "",
        "user_type": int(a.uUserType),
        "user_rights": int(a.uUserRights),
        "note": _clean(a.szNote),
        "init_channel": _clean(a.szInitChannel),
        "last_modified": _clean(a.szLastModified),
        "last_login": _clean(a.szLastLoginTime),
    }


def banneduser_to_dict(b):
    return {
        "ip_address": _clean(b.szIPAddress),
        "channel_path": _clean(b.szChannelPath),
        "ban_time": _clean(b.szBanTime),
        "nickname": _clean(b.szNickname),
        "username": _clean(b.szUsername),
        "ban_types": int(b.uBanTypes),
        "owner": _clean(b.szOwner),
    }


def serverstats_to_dict(s):
    return {
        "bytes_tx": int(s.nTotalBytesTX),
        "bytes_rx": int(s.nTotalBytesRX),
        "voice_bytes_tx": int(s.nVoiceBytesTX),
        "voice_bytes_rx": int(s.nVoiceBytesRX),
        "users_served": int(s.nUsersServed),
        "users_peak": int(s.nUsersPeak),
    }


def remotefile_to_dict(f):
    if f is None:
        return None
    return {
        "channel_id": _num(f.nChannelID),
        "file_id": _num(f.nFileID),
        "name": _clean(f.szFileName),
        "size": _num(f.nFileSize),
        "username": _clean(f.szUsername),
        "upload_time": _clean(f.szUploadTime),
    }


def filetransfer_to_dict(f):
    if f is None:
        return None
    return {
        "status": _num(f.nStatus),
        "transfer_id": _num(f.nTransferID),
        "channel_id": _num(f.nChannelID),
        "local_path": _clean(f.szLocalFilePath),
        "remote_name": _clean(f.szRemoteFileName),
        "size": _num(f.nFileSize),
        "transferred": _num(f.nTransferred),
        "inbound": bool(f.bInbound),
    }


def mediafileinfo_to_dict(m):
    if m is None:
        return None
    return {
        "status": _num(m.nStatus),
        "file_name": _clean(m.szFileName),
        "duration_msec": _num(m.uDurationMSec),
        "elapsed_msec": _num(m.uElapsedMSec),
        "audio_sample_rate": _num(m.audioFmt.nSampleRate),
        "audio_channels": _num(m.audioFmt.nChannels),
        "video_width": _num(m.videoFmt.nWidth),
        "video_height": _num(m.videoFmt.nHeight),
    }
