"""Desktop audio sharing: WASAPI loopback capture + live media stream.

TeamTalk X's "Share Desktop Audio" captures audio with WASAPI loopback:
either the entire desktop, the entire desktop minus a screen reader, or a
single application (process loopback). ColliderTalk sends that audio as a
media-file stream (STREAMTYPE_MEDIAFILE_AUDIO) through the TeamTalk5 media
streamer, so other users control it with their Media File Volume slider
(not Voice Volume).

Windows only. Uses ctypes COM calls so no extra packages are needed.
"""

import ctypes
import ctypes.wintypes as wt
import http.server
import os
import socket
import struct
import sys
import threading
import time

import numpy as np


# ----------------------------------------------------------------------
# Diagnostics log (helps find audio dropouts in real use)
# ----------------------------------------------------------------------
_LOG_PATH = None


def _log_path():
    global _LOG_PATH
    if _LOG_PATH is None:
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        profile = "ColliderTalk-Independent" if os.environ.get("COLLIDERTALK_INDEPENDENT") == "1" else "ColliderTalk"
        _LOG_PATH = os.path.join(base, profile, "desktop_audio.log")
    return _LOG_PATH


def debug_log(message):
    try:
        path = _log_path()
        folder = os.path.dirname(path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(time.strftime("[%H:%M:%S] ") + str(message) + "\n")
    except Exception:
        pass


def reset_debug_log():
    try:
        path = _log_path()
        folder = os.path.dirname(path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(time.strftime("[%H:%M:%S] desktop audio log start\n"))
    except Exception:
        pass


# ----------------------------------------------------------------------
# COM helpers
# ----------------------------------------------------------------------
class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_ulong),
        ("Data2", ctypes.c_ushort),
        ("Data3", ctypes.c_ushort),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def _guid(text):
    import uuid
    u = uuid.UUID(text)
    g = GUID()
    g.Data1 = u.time_low
    g.Data2 = u.time_mid
    g.Data3 = u.time_hi_version
    for i, b in enumerate(u.bytes[8:]):
        g.Data4[i] = b
    return g


CLSID_MMDeviceEnumerator = _guid("BCDE0395-E52F-467C-8E3D-C4579291692E")
IID_IMMDeviceEnumerator = _guid("A95664D2-9614-4F35-A746-DE8DB63617E6")
IID_IAudioClient = _guid("1CB9AD4C-DBFA-4C32-B178-C2F568A703B2")
IID_IAudioCaptureClient = _guid("C8ADBD64-E71E-48A0-A4DE-185C395CD317")
IID_IAudioSessionManager2 = _guid("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F")
IID_IAudioSessionControl2 = _guid("BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D")
IID_IActivateAudioInterfaceCompletionHandler = _guid("41D949AB-9862-444A-80F6-C261334DA5EB")
IID_IAgileObject = _guid("94EA2B94-E9CC-49E0-C0FF-EE64CA8F5B90")
IID_IUnknown = _guid("00000000-0000-0000-C000-000000000046")

CLSCTX_ALL = 0x17
COINIT_MULTITHREADED = 0x0
E_RENDER = 0
E_CONSOLE = 0
AUDCLNT_SHAREMODE_SHARED = 0
AUDCLNT_STREAMFLAGS_LOOPBACK = 0x00020000
AUDCLNT_STREAMFLAGS_EVENTCALLBACK = 0x00040000
AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY = 0x08000000
AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM = 0x80000000
AUDCLNT_BUFFERFLAGS_SILENT = 0x2
WAVE_FORMAT_PCM = 1
WAVE_FORMAT_IEEE_FLOAT = 3
WAVE_FORMAT_EXTENSIBLE = 0xFFFE

AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK = 1
PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE = 0
PROCESS_LOOPBACK_MODE_EXCLUDE_TARGET_PROCESS_TREE = 1
VT_BLOB = 0x41
VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK = "VAD\\Process_Loopback"
DWM_CLOAKED = 14
TH32CS_SNAPPROCESS = 0x2
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
RPC_E_CHANGED_MODE = 0x80010106

# Process names used by common Windows screen readers.
SCREEN_READER_PROCESSES = (
    "nvda.exe",
    "jaws.exe",
    "jfw.exe",
    "narrator.exe",
    "windoweyes.exe",
    "systemaccess.exe",
    "supernova.exe",
    "snova.exe",
    "sense.exe",
)


class WAVEFORMATEX(ctypes.Structure):
    _fields_ = [
        ("wFormatTag", ctypes.c_ushort),
        ("nChannels", ctypes.c_ushort),
        ("nSamplesPerSec", ctypes.c_uint),
        ("nAvgBytesPerSec", ctypes.c_uint),
        ("nBlockAlign", ctypes.c_ushort),
        ("wBitsPerSample", ctypes.c_ushort),
        ("cbSize", ctypes.c_ushort),
    ]


class PROPVARIANT_BLOB(ctypes.Structure):
    _fields_ = [
        ("vt", wt.USHORT),
        ("r1", wt.USHORT),
        ("r2", wt.USHORT),
        ("r3", wt.USHORT),
        ("cbSize", wt.ULONG),
        ("pad", wt.ULONG),
        ("pBlobData", ctypes.c_void_p),
    ]


class AUDIOCLIENT_ACTIVATION_PARAMS(ctypes.Structure):
    _fields_ = [
        ("ActivationType", ctypes.c_int),
        ("TargetProcessId", wt.DWORD),
        ("ProcessLoopbackMode", ctypes.c_int),
    ]


class _ActivationHandlerObject(ctypes.Structure):
    _fields_ = [
        ("lpVtbl", ctypes.c_void_p),
        ("refs", ctypes.c_long),
    ]


HRESULT = ctypes.c_long
_METHOD_CACHE = {}


def _method(ptr, index, *argtypes):
    """Call COM vtable method `index` on interface pointer `ptr`."""
    key = (index, argtypes)
    proto = _METHOD_CACHE.get(key)
    if proto is None:
        proto = ctypes.WINFUNCTYPE(HRESULT, ctypes.c_void_p, *argtypes)
        _METHOD_CACHE[key] = proto
    vtable = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    fn = proto(vtable[index])
    return fn


def _release(ptr):
    if ptr:
        try:
            _method(ptr, 2)(ptr)
        except Exception:
            pass


def _check(hr, what):
    value = getattr(hr, "value", hr)
    if isinstance(value, bytes):
        value = int.from_bytes(value[:4], "little", signed=True)
    if value is not None and int(value) < 0:
        raise OSError(f"{what} failed (HRESULT 0x{int(value) & 0xFFFFFFFF:08X})")


def _co_initialize():
    """Initialize COM on this thread. Returns True if CoUninitialize is needed."""
    ole32 = ctypes.WinDLL("ole32")
    ole32.CoInitializeEx.restype = HRESULT
    ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wt.DWORD]
    hr = int(ole32.CoInitializeEx(None, COINIT_MULTITHREADED))
    if hr in (0, 1):
        return True
    if (hr & 0xFFFFFFFF) == RPC_E_CHANGED_MODE:
        return False
    return False


def _co_uninitialize():
    try:
        ctypes.WinDLL("ole32").CoUninitialize()
    except Exception:
        pass


def _create_event():
    k32 = ctypes.WinDLL("kernel32")
    k32.CreateEventW.restype = wt.HANDLE
    k32.CreateEventW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.BOOL, wt.LPCWSTR]
    return k32.CreateEventW(None, False, False, None)


# ----------------------------------------------------------------------
# Process / window / audio session discovery
# ----------------------------------------------------------------------
class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wt.DWORD),
        ("cntUsage", wt.DWORD),
        ("th32ProcessID", wt.DWORD),
        ("th32DefaultHeapID", ctypes.c_void_p),
        ("th32ModuleID", wt.DWORD),
        ("cntThreads", wt.DWORD),
        ("th32ParentProcessID", wt.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wt.DWORD),
        ("szExeFile", wt.WCHAR * 260),
    ]


def _process_snapshot():
    """Return {pid: (parent_pid, exe_name_lower)} for all processes."""
    result = {}
    if sys.platform != "win32":
        return result
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
        k32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
        k32.Process32FirstW.restype = wt.BOOL
        k32.Process32FirstW.argtypes = [wt.HANDLE, ctypes.c_void_p]
        k32.Process32NextW.restype = wt.BOOL
        k32.Process32NextW.argtypes = [wt.HANDLE, ctypes.c_void_p]
        k32.CloseHandle.restype = wt.BOOL
        k32.CloseHandle.argtypes = [wt.HANDLE]
        snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if not snap or snap == INVALID_HANDLE_VALUE:
            return result
        try:
            entry = _PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
            ok = k32.Process32FirstW(snap, ctypes.byref(entry))
            while ok:
                pid = int(entry.th32ProcessID)
                result[pid] = (int(entry.th32ParentProcessID), str(entry.szExeFile).lower())
                ok = k32.Process32NextW(snap, ctypes.byref(entry))
        finally:
            k32.CloseHandle(snap)
    except Exception:
        pass
    return result


def _visible_windows():
    """Return visible top-level windows in z-order: [{hwnd, pid, title}]."""
    windows = []
    if sys.platform != "win32":
        return windows
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        dwmapi = ctypes.WinDLL("dwmapi")
        enum_proc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        user32.GetWindowTextLengthW.argtypes = [wt.HWND]
        user32.GetWindowTextLengthW.restype = ctypes.c_int
        user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
        user32.GetWindowTextW.restype = ctypes.c_int
        user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
        user32.GetWindowThreadProcessId.restype = wt.DWORD
        dwmapi.DwmGetWindowAttribute.argtypes = [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD]
        dwmapi.DwmGetWindowAttribute.restype = HRESULT

        def _enum(hwnd, _lparam):
            try:
                if not user32.IsWindowVisible(hwnd):
                    return True
                cloaked = wt.DWORD(0)
                hr = dwmapi.DwmGetWindowAttribute(hwnd, DWM_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
                if hr == 0 and cloaked.value:
                    return True
                length = user32.GetWindowTextLengthW(hwnd)
                if length <= 0:
                    return True
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                title = buf.value.strip()
                if not title:
                    return True
                pid = wt.DWORD(0)
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                windows.append({"hwnd": int(hwnd), "pid": int(pid.value), "title": title})
            except Exception:
                pass
            return True

        user32.EnumWindows(enum_proc(_enum), 0)
    except Exception:
        pass
    return windows


def _root_process_pid(pid, snap):
    """Walk up through parent processes with the same exe name."""
    pid = int(pid or 0)
    if not pid or pid not in snap:
        return pid
    _, exe = snap[pid]
    seen = set()
    while pid not in seen:
        seen.add(pid)
        parent = snap.get(pid, (0, ""))[0]
        if not parent or parent == pid:
            break
        if snap.get(parent, (0, ""))[1] != exe:
            break
        pid = parent
    return pid


def _processing_apps(snap, windows):
    """Build pid/root/exe/window-title maps used by list_audio_apps."""
    roots = {}
    for pid in snap:
        roots[pid] = _root_process_pid(pid, snap)
    root_title = {}
    root_order = {}
    for idx, w in enumerate(windows):
        root = roots.get(w["pid"], w["pid"])
        root_order.setdefault(root, idx)
        # Prefer the longest window title (the main window, not small
        # helper windows such as Chrome's "Live Caption").
        prev = root_title.get(root)
        if prev is None or len(w["title"]) > len(prev):
            root_title[root] = w["title"]
    return roots, root_title, root_order


def list_audio_apps():
    """List applications that currently have an active audio session.

    Returns a list of dicts: {"pid", "name", "title"}. "pid" is the root
    process of that application, so process loopback captures the app and
    all of its audio child processes (for example Chrome's audio service).
    """
    if sys.platform != "win32":
        return []
    need_uninit = _co_initialize()
    en = ctypes.c_void_p()
    dev = ctypes.c_void_p()
    mgr = ctypes.c_void_p()
    enum = ctypes.c_void_p()
    result = []
    try:
        ole32 = ctypes.WinDLL("ole32")
        ole32.CoCreateInstance.restype = HRESULT
        ole32.CoCreateInstance.argtypes = [
            ctypes.POINTER(GUID), ctypes.c_void_p, wt.DWORD,
            ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p),
        ]
        ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        hr = ole32.CoCreateInstance(
            ctypes.byref(CLSID_MMDeviceEnumerator), None, CLSCTX_ALL,
            ctypes.byref(IID_IMMDeviceEnumerator), ctypes.byref(en))
        _check(hr, "CoCreateInstance(MMDeviceEnumerator)")
        hr = _method(en, 4, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))(
            en, E_RENDER, E_CONSOLE, ctypes.byref(dev))
        _check(hr, "GetDefaultAudioEndpoint")
        hr = _method(dev, 3, ctypes.POINTER(GUID), wt.DWORD, ctypes.c_void_p,
                     ctypes.POINTER(ctypes.c_void_p))(
            dev, ctypes.byref(IID_IAudioSessionManager2), CLSCTX_ALL, None,
            ctypes.byref(mgr))
        _check(hr, "IMMDevice::Activate(IAudioSessionManager2)")
        hr = _method(mgr, 5, ctypes.POINTER(ctypes.c_void_p))(mgr, ctypes.byref(enum))
        _check(hr, "IAudioSessionManager2::GetSessionEnumerator")
        count = ctypes.c_int(0)
        hr = _method(enum, 3, ctypes.POINTER(ctypes.c_int))(enum, ctypes.byref(count))
        if int(hr) < 0:
            return []

        snap = _process_snapshot()
        windows = _visible_windows()
        roots, root_title, root_order = _processing_apps(snap, windows)
        own_root = roots.get(os.getpid(), os.getpid())
        apps_by_root = {}

        for i in range(max(0, int(count.value))):
            ctl = ctypes.c_void_p()
            ctl2 = ctypes.c_void_p()
            try:
                hr = _method(enum, 4, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))(
                    enum, i, ctypes.byref(ctl))
                if int(hr) < 0 or not ctl.value:
                    continue
                state = ctypes.c_int(0)
                hr = _method(ctl, 3, ctypes.POINTER(ctypes.c_int))(ctl, ctypes.byref(state))
                if int(hr) < 0 or state.value != 1:  # AudioSessionStateActive
                    continue
                hr = _method(ctl, 0, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p))(
                    ctl, ctypes.byref(IID_IAudioSessionControl2), ctypes.byref(ctl2))
                if int(hr) < 0 or not ctl2.value:
                    continue
                # Skip Windows system sounds session.
                try:
                    if int(_method(ctl2, 15)(ctl2)) == 0:
                        continue
                except Exception:
                    pass
                pid = wt.DWORD(0)
                hr = _method(ctl2, 14, ctypes.POINTER(wt.DWORD))(ctl2, ctypes.byref(pid))
                audio_pid = int(pid.value)
                if int(hr) < 0 or not audio_pid:
                    continue
                root = roots.get(audio_pid, audio_pid)
                if root == own_root or root in apps_by_root:
                    continue
                info = snap.get(audio_pid, (0, ""))
                exe = info[1]
                title = root_title.get(root)
                if not title:
                    best = ""
                    for w in windows:
                        w_root = roots.get(w["pid"], w["pid"])
                        w_exe = snap.get(w["pid"], (0, ""))[1]
                        if (w_root == root or (exe and w_exe == exe)) and len(w["title"]) > len(best):
                            best = w["title"]
                    title = best
                name = os.path.splitext(exe)[0].replace("_", " ").strip() if exe else ""
                if not name:
                    try:
                        namep = ctypes.c_wchar_p()
                        if int(_method(ctl, 4, ctypes.POINTER(ctypes.c_wchar_p))(
                                ctl, ctypes.byref(namep))) >= 0 and namep.value:
                            name = str(namep.value).lstrip("@").strip()
                            ole32.CoTaskMemFree(namep)
                    except Exception:
                        pass
                label = title or name or f"PID {root}"
                apps_by_root[root] = {
                    "pid": int(root),
                    "audio_pid": int(audio_pid),
                    "name": name or label,
                    "title": label,
                    "_order": root_order.get(root, 100000 + len(apps_by_root)),
                }
            except Exception:
                continue
            finally:
                if ctl2.value and ctl2.value != ctl.value:
                    _release(ctl2)
                _release(ctl)

        result = sorted(apps_by_root.values(), key=lambda a: (a["_order"], a["title"].lower()))
        for app in result:
            app.pop("_order", None)
    except Exception:
        result = []
    finally:
        _release(enum)
        _release(mgr)
        _release(dev)
        _release(en)
        if need_uninit:
            _co_uninitialize()
    return result


def find_screen_reader_process():
    """Return the PID of a running screen reader, or None."""
    snap = _process_snapshot()
    by_name = {}
    for pid, (_ppid, exe) in snap.items():
        if exe in SCREEN_READER_PROCESSES:
            by_name.setdefault(exe, pid)
    for exe in SCREEN_READER_PROCESSES:
        if exe in by_name:
            return int(by_name[exe])
    return None


# ----------------------------------------------------------------------
# WASAPI loopback capture
# ----------------------------------------------------------------------
class DesktopAudioCapture:
    """Captures Windows audio (system, app-only, or system minus screen reader)."""

    def __init__(self, mode="desktop", target_pid=None, exclude_screen_reader=False):
        self.mode = "application" if str(mode).lower() == "application" else "desktop"
        try:
            self.target_pid = int(target_pid) if target_pid else None
        except Exception:
            self.target_pid = None
        self.exclude_screen_reader = bool(exclude_screen_reader)
        self._stop = threading.Event()
        self.ready = threading.Event()
        self._thread = None
        self._volume = 1.0
        self.sample_rate = 0
        self.channels = 0
        self.error = None
        self.packets = 0
        self.max_gap = 0.0
        self.last_gap = 0.0

    def is_running(self):
        return bool(self._thread and self._thread.is_alive())

    def start(self, on_pcm, volume=1.0):
        """on_pcm(pcm_int16_bytes, sample_rate, channels, ts_sec) from capture thread."""
        if self.is_running():
            return True
        if sys.platform != "win32":
            self.error = "Desktop audio capture is only supported on Windows."
            return False
        self._stop.clear()
        self.ready.clear()
        self.error = None
        self.packets = 0
        self.max_gap = 0.0
        self.last_gap = 0.0
        debug_log(f"capture start mode={self.mode} pid={self.target_pid} exclude_sr={self.exclude_screen_reader}")
        self._thread = threading.Thread(
            target=self._run, args=(on_pcm, float(volume)),
            daemon=True, name="DesktopAudioCapture")
        self._thread.start()
        return True

    def stop(self):
        self._stop.set()
        t = self._thread
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=1.5)
        self._thread = None
        debug_log(f"capture stop packets={self.packets} max_gap_ms={self.max_gap * 1000.0:.0f}")

    def set_volume(self, volume):
        self._volume = max(0.0, min(2.0, float(volume)))

    # -- capture thread entry ------------------------------------------
    def _run(self, on_pcm, volume):
        self._volume = max(0.0, min(2.0, float(volume)))
        need_uninit = _co_initialize()
        try:
            if self.mode == "application":
                if not self.target_pid:
                    raise RuntimeError("No application was selected for audio sharing.")
                self._capture_process_loopback(on_pcm, int(self.target_pid),
                                               exclude=False)
                return
            if self.mode == "desktop" and self.exclude_screen_reader:
                readers = [pid for pid, (_, exe) in _process_snapshot().items()
                           if exe in SCREEN_READER_PROCESSES]
                if len(readers) != 1:
                    raise RuntimeError("Cannot isolate one screen reader. Choose a single application.")
                sr_pid = readers[0]
                checked = time.monotonic()

                def filtered(pcm, rate, channels, timestamp):
                    nonlocal checked
                    if self._stop.is_set():
                        return
                    if time.monotonic() - checked >= .5:
                        checked = time.monotonic()
                        current = [pid for pid, (_, exe) in _process_snapshot().items()
                                   if exe in SCREEN_READER_PROCESSES]
                        if current != [sr_pid]:
                            self.error = "Screen reader changed. Select the audio source again."
                            self._stop.set()
                            return
                    on_pcm(pcm, rate, channels, timestamp)

                self._capture_process_loopback(filtered, sr_pid, exclude=True)
                return
            # Never broaden the requested source if Windows cannot isolate it.
            self._capture_process_loopback(on_pcm, os.getpid(), exclude=True)
        except Exception as exc:
            self.error = str(exc)
            debug_log(f"capture error: {exc}")
            self.ready.set()
            print(f"[DesktopAudio] {exc}", flush=True)
        finally:
            if need_uninit:
                _co_uninitialize()

    def _pump_packets(self, capture, block_align, fmt_code, bits, ch, sr,
                      on_pcm, wait_event=None):
        """Read WASAPI capture packets until stopped."""
        data_ptr = ctypes.c_void_p()
        num_frames = wt.UINT()
        flags = wt.DWORD()
        dev_pos = ctypes.c_ulonglong()
        qpc = ctypes.c_ulonglong()
        kernel32 = ctypes.WinDLL("kernel32")
        qpc_freq = 10_000_000.0
        try:
            freq = ctypes.c_longlong()
            kernel32.QueryPerformanceFrequency(ctypes.byref(freq))
            if freq.value:
                qpc_freq = float(freq.value)
        except Exception:
            pass
        last_rx = None
        while not self._stop.is_set():
            if wait_event:
                kernel32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
                kernel32.WaitForSingleObject.restype = wt.DWORD
                kernel32.WaitForSingleObject(wait_event, 50)
            # IAudioCaptureClient::GetNextPacketSize (vtable 5)
            packet = wt.UINT(0)
            hr = _method(capture, 5, ctypes.POINTER(wt.UINT))(
                capture, ctypes.byref(packet))
            if int(hr) < 0:
                time.sleep(0.05)
                continue
            got_any = False
            while packet.value > 0 and not self._stop.is_set():
                got_any = True
                hr = _method(capture, 3,
                             ctypes.POINTER(ctypes.c_void_p),
                             ctypes.POINTER(wt.UINT),
                             ctypes.POINTER(wt.DWORD),
                             ctypes.POINTER(ctypes.c_ulonglong),
                             ctypes.POINTER(ctypes.c_ulonglong))(
                    capture, ctypes.byref(data_ptr), ctypes.byref(num_frames),
                    ctypes.byref(flags), ctypes.byref(dev_pos), ctypes.byref(qpc))
                if int(hr) < 0:
                    break
                nbytes = int(num_frames.value) * block_align
                if nbytes > 0:
                    now = time.perf_counter()
                    if last_rx is not None:
                        gap = now - last_rx
                        self.last_gap = gap
                        if gap > self.max_gap:
                            self.max_gap = gap
                        if gap > 0.15:
                            debug_log(f"capture gap {gap * 1000.0:.0f} ms")
                    last_rx = now
                    self.packets += 1
                    if (flags.value & AUDCLNT_BUFFERFLAGS_SILENT) or not data_ptr.value:
                        raw = b"\x00" * nbytes
                    else:
                        raw = ctypes.string_at(data_ptr.value, nbytes)
                    pcm = self._to_pcm16(raw, fmt_code, bits, ch, sr)
                    if pcm:
                        ts_sec = (qpc.value / qpc_freq
                                  if qpc.value else time.perf_counter())
                        try:
                            on_pcm(pcm, sr, ch, ts_sec)
                        except Exception:
                            pass
                # IAudioCaptureClient::ReleaseBuffer (vtable 4)
                _method(capture, 4, wt.UINT)(capture, num_frames)
                hr = _method(capture, 5, ctypes.POINTER(wt.UINT))(
                    capture, ctypes.byref(packet))
                if int(hr) < 0:
                    break
            if not wait_event and not got_any:
                time.sleep(0.01)

    def _capture_default_loopback(self, on_pcm):
        ole32 = ctypes.WinDLL("ole32")
        enumerator = ctypes.c_void_p()
        device = ctypes.c_void_p()
        audio_client = ctypes.c_void_p()
        capture = ctypes.c_void_p()
        pwfx = ctypes.c_void_p()
        started = False
        try:
            ole32.CoCreateInstance.restype = HRESULT
            ole32.CoCreateInstance.argtypes = [
                ctypes.POINTER(GUID), ctypes.c_void_p, wt.DWORD,
                ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p),
            ]
            hr = ole32.CoCreateInstance(
                ctypes.byref(CLSID_MMDeviceEnumerator), None, CLSCTX_ALL,
                ctypes.byref(IID_IMMDeviceEnumerator), ctypes.byref(enumerator))
            _check(hr, "CoCreateInstance(MMDeviceEnumerator)")

            # IMMDeviceEnumerator::GetDefaultAudioEndpoint (vtable 4)
            hr = _method(enumerator, 4, ctypes.c_int, ctypes.c_int,
                         ctypes.POINTER(ctypes.c_void_p))(
                enumerator, E_RENDER, E_CONSOLE, ctypes.byref(device))
            _check(hr, "GetDefaultAudioEndpoint")

            # IMMDevice::Activate (vtable 3)
            hr = _method(device, 3, ctypes.POINTER(GUID), wt.DWORD, ctypes.c_void_p,
                         ctypes.POINTER(ctypes.c_void_p))(
                device, ctypes.byref(IID_IAudioClient), CLSCTX_ALL, None,
                ctypes.byref(audio_client))
            _check(hr, "IMMDevice::Activate(IAudioClient)")

            # IAudioClient::GetMixFormat (vtable 8)
            hr = _method(audio_client, 8, ctypes.POINTER(ctypes.c_void_p))(
                audio_client, ctypes.byref(pwfx))
            _check(hr, "IAudioClient::GetMixFormat")
            wfx = ctypes.cast(pwfx, ctypes.POINTER(WAVEFORMATEX)).contents
            sr = int(wfx.nSamplesPerSec)
            ch = int(wfx.nChannels)
            bits = int(wfx.wBitsPerSample)
            tag = int(wfx.wFormatTag)
            block_align = int(wfx.nBlockAlign) or max(1, ch * bits // 8)

            fmt_code = tag
            if tag == WAVE_FORMAT_EXTENSIBLE:
                raw = ctypes.string_at(pwfx, 40)
                fmt_code = struct.unpack_from("<I", raw, 24)[0]

            # IAudioClient::Initialize (vtable 3) - 1 second shared buffer
            hr = _method(audio_client, 3, ctypes.c_int, wt.DWORD, ctypes.c_longlong,
                         ctypes.c_longlong, ctypes.c_void_p, ctypes.c_void_p)(
                audio_client, AUDCLNT_SHAREMODE_SHARED,
                AUDCLNT_STREAMFLAGS_LOOPBACK, 10_000_000, 0, pwfx, None)
            _check(hr, "IAudioClient::Initialize(loopback)")

            # IAudioClient::GetService (vtable 14)
            hr = _method(audio_client, 14, ctypes.POINTER(GUID),
                         ctypes.POINTER(ctypes.c_void_p))(
                audio_client, ctypes.byref(IID_IAudioCaptureClient),
                ctypes.byref(capture))
            _check(hr, "IAudioClient::GetService(IAudioCaptureClient)")

            # IAudioClient::Start (vtable 10)
            hr = _method(audio_client, 10)(audio_client)
            _check(hr, "IAudioClient::Start")
            started = True
            self.sample_rate = sr
            self.channels = ch
            debug_log(f"default loopback capture ready {sr}/{ch} fmt=0x{fmt_code:x} bits={bits}")
            self.ready.set()
            self._pump_packets(capture, block_align, fmt_code, bits, ch, sr, on_pcm)
        finally:
            try:
                if started:
                    _method(audio_client, 11)(audio_client)  # Stop
            except Exception:
                pass
            _release(capture)
            _release(audio_client)
            _release(device)
            _release(enumerator)
            try:
                if pwfx:
                    ole32.CoTaskMemFree(pwfx)
            except Exception:
                pass

    def _capture_process_loopback(self, on_pcm, pid, exclude=False):
        """Capture one process tree (or all audio except that tree)."""
        mmdevapi = ctypes.WinDLL("mmdevapi")
        ole32 = ctypes.WinDLL("ole32")
        params = AUDIOCLIENT_ACTIVATION_PARAMS(
            AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK,
            int(pid),
            PROCESS_LOOPBACK_MODE_EXCLUDE_TARGET_PROCESS_TREE if exclude
            else PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE,
        )
        prop = PROPVARIANT_BLOB()
        prop.vt = VT_BLOB
        prop.cbSize = ctypes.sizeof(params)
        prop.pBlobData = ctypes.cast(ctypes.byref(params), ctypes.c_void_p)

        # COM completion handler object (must also answer IAgileObject).
        done_event = _create_event()
        state = {"refs": 1, "op": None}
        obj = _ActivationHandlerObject()
        QI = ctypes.WINFUNCTYPE(HRESULT, ctypes.c_void_p, ctypes.POINTER(GUID),
                                ctypes.POINTER(ctypes.c_void_p))
        AR = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
        AC = ctypes.WINFUNCTYPE(HRESULT, ctypes.c_void_p, ctypes.c_void_p)

        def _qi(this, riid, ppv):
            try:
                raw = ctypes.string_at(riid, 16)
                if raw in (bytes(IID_IUnknown),
                           bytes(IID_IActivateAudioInterfaceCompletionHandler),
                           bytes(IID_IAgileObject)):
                    state["refs"] += 1
                    ppv[0] = this
                    return 0
                ppv[0] = None
                return -2147467262  # E_NOINTERFACE
            except Exception:
                return -2147467262

        def _addref(_this):
            state["refs"] += 1
            return state["refs"]

        def _release(_this):
            state["refs"] -= 1
            return state["refs"]

        def _completed(_this, op):
            state["op"] = op
            try:
                ctypes.WinDLL("kernel32").SetEvent(done_event)
            except Exception:
                pass
            return 0

        callbacks = [QI(_qi), AR(_addref), AR(_release), AC(_completed)]
        vtbl = (ctypes.c_void_p * 4)(*[ctypes.cast(cb, ctypes.c_void_p).value
                                       for cb in callbacks])
        obj.lpVtbl = ctypes.cast(vtbl, ctypes.c_void_p).value
        obj.refs = state["refs"]

        activate = mmdevapi.ActivateAudioInterfaceAsync
        activate.restype = HRESULT
        activate.argtypes = [
            wt.LPCWSTR, ctypes.POINTER(GUID), ctypes.POINTER(PROPVARIANT_BLOB),
            ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
        ]
        op = ctypes.c_void_p()
        hr = activate(
            VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK,
            ctypes.byref(IID_IAudioClient), ctypes.byref(prop),
            ctypes.cast(ctypes.byref(obj), ctypes.c_void_p), ctypes.byref(op))
        _check(hr, "ActivateAudioInterfaceAsync")

        k32 = ctypes.WinDLL("kernel32")
        k32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
        k32.WaitForSingleObject.restype = wt.DWORD
        k32.CloseHandle.argtypes = [wt.HANDLE]
        k32.CloseHandle.restype = wt.BOOL
        audio_client = ctypes.c_void_p()
        capture = ctypes.c_void_p()
        event = None
        started = False
        try:
            if k32.WaitForSingleObject(done_event, 5000) != 0:
                raise RuntimeError("audio activation timed out")
            result_hr = HRESULT(0)
            unknown = ctypes.c_void_p()
            hr = _method(op, 3, ctypes.POINTER(HRESULT), ctypes.POINTER(ctypes.c_void_p))(
                op, ctypes.byref(result_hr), ctypes.byref(unknown))
            _check(hr, "GetActivateResult")
            _check(result_hr, "ActivateAudioInterfaceAsync result")
            if not unknown.value:
                raise RuntimeError("audio activation returned no client")
            audio_client = unknown

            # Process loopback uses a virtual device; request PCM16 48k stereo.
            wfx = WAVEFORMATEX(WAVE_FORMAT_PCM, 2, 48000, 192000, 4, 16, 0)
            flags = (AUDCLNT_STREAMFLAGS_LOOPBACK |
                     AUDCLNT_STREAMFLAGS_EVENTCALLBACK |
                     AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM |
                     AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY)
            hr = _method(audio_client, 3, ctypes.c_int, wt.DWORD, ctypes.c_longlong,
                         ctypes.c_longlong, ctypes.c_void_p, ctypes.c_void_p)(
                audio_client, AUDCLNT_SHAREMODE_SHARED, flags, 10000000, 0,
                ctypes.byref(wfx), None)
            _check(hr, "IAudioClient::Initialize(process loopback)")

            event = _create_event()
            if not event:
                raise RuntimeError("could not create audio capture event")
            hr = _method(audio_client, 13, ctypes.c_void_p)(audio_client, event)
            _check(hr, "IAudioClient::SetEventHandle")

            hr = _method(audio_client, 14, ctypes.POINTER(GUID),
                         ctypes.POINTER(ctypes.c_void_p))(
                audio_client, ctypes.byref(IID_IAudioCaptureClient),
                ctypes.byref(capture))
            _check(hr, "IAudioClient::GetService(IAudioCaptureClient)")

            hr = _method(audio_client, 10)(audio_client)
            _check(hr, "IAudioClient::Start")
            started = True
            self.sample_rate = 48000
            self.channels = 2
            debug_log("process loopback capture ready 48000/2")
            self.ready.set()
            self._pump_packets(capture, 4, WAVE_FORMAT_PCM, 16, 2, 48000,
                               on_pcm, wait_event=event)
        finally:
            try:
                if started:
                    _method(audio_client, 11)(audio_client)
            except Exception:
                pass
            _release(capture)
            _release(audio_client)
            _release(op)
            if event:
                try:
                    k32.CloseHandle(event)
                except Exception:
                    pass
            if done_event:
                try:
                    k32.CloseHandle(done_event)
                except Exception:
                    pass
            # Keep callbacks/vtbl alive until after COM is finished with them.
            del callbacks, vtbl, obj

    def _to_pcm16(self, raw, fmt_code, bits, channels, sr):
        vol = float(getattr(self, "_volume", 1.0))
        if fmt_code == WAVE_FORMAT_IEEE_FLOAT and bits == 32:
            arr = np.frombuffer(raw, dtype="<f4").astype(np.float32)
            arr = np.clip(arr * vol, -1.0, 1.0)
            return (arr * 32767.0).astype("<i2").tobytes()
        if fmt_code == WAVE_FORMAT_PCM and bits == 16:
            if abs(vol - 1.0) < 1e-4:
                return raw
            arr = np.frombuffer(raw, dtype="<i2").astype(np.float32) * vol
            return np.clip(arr, -32768, 32767).astype("<i2").tobytes()
        if fmt_code == WAVE_FORMAT_PCM and bits == 32:
            arr = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
            arr = np.clip(arr * vol, -1.0, 1.0)
            return (arr * 32767.0).astype("<i2").tobytes()
        if fmt_code == WAVE_FORMAT_PCM and bits == 24:
            b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)
            v = (b[:, 0].astype(np.int32) |
                 (b[:, 1].astype(np.int32) << 8) |
                 (b[:, 2].astype(np.int8).astype(np.int32) << 16))
            arr = (v.astype(np.float32) / 8388608.0) * vol
            return (np.clip(arr, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
        if fmt_code == WAVE_FORMAT_PCM and bits == 8:
            arr = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
            arr = np.clip(arr * vol, -1.0, 1.0)
            return (arr * 32767.0).astype("<i2").tobytes()
        # Unknown format: silent PCM16 of same frame count
        frames = len(raw) // max(1, channels * bits // 8)
        return b"\x00" * (frames * channels * 2)


# ----------------------------------------------------------------------
# Live PCM -> HTTP WAV stream (consumed by TT_StartStreamingMediaFileToChannelEx)
# ----------------------------------------------------------------------



class _LiveWavHandler(http.server.BaseHTTPRequestHandler):
    """Serves one connection of the live media stream."""

    protocol_version = "HTTP/1.0"

    def log_message(self, format, *args):
        pass

    def do_GET(self):
        stream = getattr(self.server, "pcm_stream", None)
        if stream is None:
            self.send_error(404)
            return
        try:
            stream._serve_client(self.connection)
        except Exception:
            pass
        self.close_connection = True


class LivePcmStream:
    """Serves captured PCM as a live HTTP Matroska stream.

    TeamTalk's FFmpeg reader reads a normal file to the end and then stops.
    It reads an HTTP stream only as fast as the server sends bytes, so a
    local HTTP server keeps the media stream open.  Every captured frame
    carries its capture-clock timestamp as the Matroska block time.  TeamTalk
    paces playback from those timestamps, so a busy computer cannot make the
    stream fall behind: a short pause becomes a timestamp jump, and playback
    starts again with a full prefill buffer.  Each connection gets the header
    and the newest buffered audio, then follows the live data.
    """

    _PREFILL_SECONDS = 0.5
    _HISTORY_SECONDS = 3.0
    _SILENCE_CHUNK_MS = 20
    # TeamTalk X sends desktop audio as a continuous stream of small
    # frames.  WASAPI loopback gives no packets while the desktop is
    # silent, and the capture thread can be delayed when the computer is
    # busy.  So the stream runs its own clock: every 10 ms slot is sent,
    # with real audio where it exists and silence elsewhere.  A small
    # delay holds real packets and absorbs short capture delays.
    _SLOT_MS = 10.0
    _FILL_DELAY_MS = 250.0

    def __init__(self, max_buffer_seconds=1.0):
        self._cond = threading.Condition(threading.Lock())
        self._conn_lock = threading.Lock()
        self._conns = set()
        self._stopped = False
        self._started = False
        self._format = None  # (sample_rate, channels)
        self._sample_rate = 48000
        self._channels = 2
        self._frame_bytes = 4
        self._byte_rate = 192000
        self._frames = []  # (seq, timestamp_ms, pcm_bytes)
        self._next_seq = 0
        self._last_ts_ms = None
        self._origin_ts = None  # capture clock seconds for timeline zero
        self._pending = []  # (capture_ts_ms, seq, pcm) waiting for its slot
        self._pending_seq = 0
        self._emit_next_ms = 0.0
        self._rem = bytearray()
        self._httpd = None
        self._server_thread = None
        self._emit_thread = None
        self.url = None
    
    def _append_frame_locked(self, ts_ms, pcm):
        if self._last_ts_ms is not None and ts_ms <= self._last_ts_ms:
            ts_ms = self._last_ts_ms + 1
        self._last_ts_ms = ts_ms
        self._frames.append((self._next_seq, ts_ms, pcm))
        self._next_seq += 1
        cutoff = ts_ms - int(self._HISTORY_SECONDS * 1000)
        idx = 0
        count = len(self._frames)
        while idx < count and self._frames[idx][1] < cutoff:
            idx += 1
        if idx:
            del self._frames[:idx]

    def _append_silence_locked(self, start_ms, end_ms):
        """Append silence frames from start_ms up to end_ms. Returns end."""
        cur = float(start_ms)
        frame = self._frame_bytes
        while cur < end_ms - 0.5:
            dur = min(self._SLOT_MS, end_ms - cur)
            nbytes = int(round(dur * self._byte_rate / 1000.0))
            nbytes -= nbytes % frame
            if nbytes <= 0:
                cur = end_ms
                break
            self._append_frame_locked(int(round(cur)), b"\x00" * nbytes)
            cur += dur
        return max(cur, float(end_ms))
    
    def _emit_loop(self):
        """Emit one continuous 10 ms frame clock into the media stream."""
        while True:
            with self._cond:
                if self._stopped:
                    return
                if (not self._started or self._format is None
                        or self._origin_ts is None):
                    self._cond.wait(0.05)
                    continue
                target = ((time.perf_counter() - self._origin_ts) * 1000.0
                          - self._FILL_DELAY_MS)
                emitted = False
                while True:
                    if self._pending and self._pending[0][0] <= target:
                        pts, _pseq, pcm = self._pending.pop(0)
                        if pts > self._emit_next_ms + 0.5:
                            self._emit_next_ms = self._append_silence_locked(
                                self._emit_next_ms, float(pts))
                        self._append_frame_locked(
                            int(round(self._emit_next_ms)), pcm)
                        dur_ms = len(pcm) / max(1.0, self._byte_rate) * 1000.0
                        self._emit_next_ms += max(1.0, dur_ms)
                        emitted = True
                    elif self._emit_next_ms < target:
                        self._emit_next_ms = self._append_silence_locked(
                            self._emit_next_ms, target)
                        emitted = True
                        break
                    else:
                        break
                if emitted:
                    self._cond.notify_all()
                    continue
                self._cond.wait(0.01)

    def _set_format_locked(self, sample_rate, channels):
        sr = max(8000, int(sample_rate or 48000))
        ch = max(1, min(2, int(channels or 2)))
        self._sample_rate = sr
        self._channels = ch
        self._frame_bytes = 2 * ch
        self._byte_rate = sr * self._frame_bytes
        self._format = (sr, ch)

    @staticmethod
    def _ebml(eid, payload):
        idb = eid.to_bytes((eid.bit_length() + 7) // 8, "big")
        return idb + b"\x01" + len(payload).to_bytes(7, "big") + payload

    @staticmethod
    def _ebml_uint(eid, value):
        raw = value.to_bytes((value.bit_length() + 7) // 8 or 1, "big")
        return LivePcmStream._ebml(eid, raw)

    def _stream_header(self):
        # Live Matroska stream. Unlike WAV, Matroska carries packet
        # timestamps, so FFmpeg starts playing at once and reads the stream
        # at the rate it arrives.
        sr, ch = self._format
        ebml = self._ebml(
            0x1A45DFA3,
            self._ebml_uint(0x4286, 1) +
            self._ebml_uint(0x42F7, 1) +
            self._ebml_uint(0x42F2, 4) +
            self._ebml_uint(0x42F3, 8) +
            self._ebml(0x4282, b"matroska") +
            self._ebml_uint(0x4287, 4) +
            self._ebml_uint(0x4285, 2))
        # Segment with unknown size (live stream).
        segment = b"\x18\x53\x80\x67\x01\xff\xff\xff\xff\xff\xff\xff"
        info = self._ebml(
            0x1549A966,
            self._ebml_uint(0x2AD7B1, 1000000) +
            self._ebml(0x4D80, b"ColliderTalk") +
            self._ebml(0x5741, b"ColliderTalk"))
        audio = self._ebml(
            0xE1,
            self._ebml(0xB5, struct.pack(">f", float(sr))) +
            self._ebml_uint(0x9F, ch) +
            self._ebml_uint(0x6264, 16))
        track = self._ebml(
            0xAE,
            self._ebml_uint(0xD7, 1) +
            self._ebml_uint(0x73C5, 1) +
            self._ebml_uint(0x83, 2) +
            self._ebml(0x86, b"A_PCM/INT/LIT") +
            audio)
        tracks = self._ebml(0x1654AE6B, track)
        return (
            b"HTTP/1.0 200 OK\r\n"
            b"Content-Type: audio/x-matroska\r\n"
            b"Cache-Control: no-cache\r\n"
            b"Connection: close\r\n"
            b"\r\n" + ebml + segment + info + tracks)

    def _cluster(self, timecode_ms, pcm):
        block = (b"\x81" + struct.pack(">h", 0) + b"\x80" + pcm)
        return self._ebml(
            0x1F43B675,
            self._ebml_uint(0xE7, max(0, int(timecode_ms))) +
            self._ebml(0xA3, block))

    def start(self, sample_rate=None, channels=None):
        with self._cond:
            if self._started and self.url:
                return self.url
            self._stopped = False
            if self._format is None:
                self._set_format_locked(sample_rate or 48000, channels or 2)
            if self._origin_ts is None:
                self._origin_ts = time.perf_counter() - self._PREFILL_SECONDS
            sr, ch = self._sample_rate, self._channels
            try:
                httpd = http.server.ThreadingHTTPServer(
                    ("127.0.0.1", 0), _LiveWavHandler)
            except Exception:
                self._stopped = True
                return ""
            httpd.daemon_threads = True
            httpd.pcm_stream = self
            port = httpd.server_address[1]
            self._httpd = httpd
            self.url = f"http://127.0.0.1:{port}/desktop_audio.wav"
            self._started = True
            self._emit_next_ms = 0.0
            self._server_thread = threading.Thread(
                target=httpd.serve_forever, kwargs={"poll_interval": 0.1},
                daemon=True, name="DesktopAudioHttp")
            self._server_thread.start()
            self._emit_thread = threading.Thread(
                target=self._emit_loop, daemon=True,
                name="DesktopAudioClock")
            self._emit_thread.start()
            debug_log(f"stream start url={self.url} fmt={sr}/{ch} "
                      f"prefill={self._PREFILL_SECONDS}s frames={len(self._frames)}")
            return self.url

    def _serve_client(self, sock):
        with self._cond:
            if self._stopped or self._format is None:
                return
            header = self._stream_header()
            frame = self._frame_bytes
            byte_rate = self._byte_rate
            if self._frames:
                latest_ts = self._frames[-1][1]
            else:
                latest_ts = int(round(
                    (time.perf_counter() - self._origin_ts) * 1000.0))
            start_ts = max(0, latest_ts - int(self._PREFILL_SECONDS * 1000))
            prefill_frames = []
            for i, (_seq, ts, _pcm) in enumerate(self._frames):
                if ts >= start_ts:
                    prefill_frames = list(self._frames[i:])
                    break
            cursor_seq = self._next_seq
        conn_started = time.perf_counter()
        debug_log(f"http client connected prefill_frames={len(prefill_frames)} "
                  f"prefill_ms={latest_ts - start_ts}")
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except Exception:
            pass
        with self._conn_lock:
            self._conns.add(sock)
        sent = 0
        try:
            sock.sendall(header)
            out = bytearray()
            first_ts = prefill_frames[0][1] if prefill_frames else latest_ts
            cur = start_ts
            while cur < first_ts:
                dur = min(self._SILENCE_CHUNK_MS, first_ts - cur)
                nbytes = int(round(dur * byte_rate / 1000.0))
                nbytes -= nbytes % frame
                if nbytes <= 0:
                    break
                out += self._cluster(cur, b"\x00" * nbytes)
                cur += dur
            for _seq, ts, pcm in prefill_frames:
                out += self._cluster(ts, pcm)
                sent += 1
            if out:
                sock.sendall(bytes(out))
            while True:
                with self._cond:
                    while not self._stopped and self._next_seq <= cursor_seq:
                        self._cond.wait(0.5)
                    if self._stopped:
                        return
                    new_frames = [fr for fr in self._frames
                                  if fr[0] >= cursor_seq]
                if not new_frames:
                    continue
                if new_frames[0][0] > cursor_seq:
                    debug_log(f"http client skipped {new_frames[0][0] - cursor_seq} "
                              f"frames (buffer overrun)")
                out = bytearray()
                for _seq, ts, pcm in new_frames:
                    out += self._cluster(ts, pcm)
                    sent += 1
                cursor_seq = new_frames[-1][0] + 1
                sock.sendall(bytes(out))
        except Exception as exc:
            debug_log(f"http client error: {exc!r}")
            return
        finally:
            with self._conn_lock:
                self._conns.discard(sock)
            debug_log(f"http client closed frames={sent} "
                      f"sec={time.perf_counter() - conn_started:.1f}")

    def push(self, pcm_bytes, sample_rate, channels, ts_sec=None):
        if not pcm_bytes:
            return
        if ts_sec is None:
            ts_sec = time.perf_counter()
        try:
            ts_sec = float(ts_sec)
        except Exception:
            ts_sec = time.perf_counter()
        with self._cond:
            if self._stopped:
                return
            sr = max(8000, int(sample_rate or 48000))
            ch = max(1, min(2, int(channels or 2)))
            if self._format is None:
                self._set_format_locked(sr, ch)
            elif (sr, ch) != self._format:
                if self._started:
                    return
                self._frames = []
                self._rem.clear()
                self._origin_ts = None
                self._last_ts_ms = None
                self._set_format_locked(sr, ch)
            frame = self._frame_bytes
            data = (bytes(self._rem) if self._rem else b"") + bytes(pcm_bytes)
            usable = len(data) - (len(data) % frame)
            if usable <= 0:
                self._rem = bytearray(data)
                return
            pcm = data[:usable]
            self._rem = bytearray(data[usable:])
            if self._origin_ts is None:
                self._origin_ts = ts_sec - self._PREFILL_SECONDS
            ts_ms = int(round((ts_sec - self._origin_ts) * 1000.0))
            self._pending.append((ts_ms, self._pending_seq, pcm))
            self._pending_seq += 1
            if (len(self._pending) > 1
                    and self._pending[-2][0] > self._pending[-1][0]):
                self._pending.sort(key=lambda item: item[0])
            if len(self._pending) > 1000:
                del self._pending[:len(self._pending) - 1000]
            self._cond.notify_all()

    def set_format(self, sample_rate, channels):
        with self._cond:
            if self._started or self._format is not None:
                return
            self._set_format_locked(sample_rate, channels)

    def format(self):
        with self._cond:
            return self._format

    def stopped(self):
        with self._cond:
            return self._stopped

    def stop(self):
        with self._cond:
            if self._stopped and not self._started:
                return
            self._stopped = True
            self._started = False
            self._cond.notify_all()
        with self._conn_lock:
            conns = list(self._conns)
            self._conns.clear()
        for sock in conns:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except Exception:
                pass
            try:
                sock.close()
            except Exception:
                pass
        httpd = self._httpd
        self._httpd = None
        if httpd is not None:
            try:
                httpd.shutdown()
            except Exception:
                pass
            try:
                httpd.server_close()
            except Exception:
                pass
        server_thread = self._server_thread
        self._server_thread = None
        if (server_thread is not None and server_thread.is_alive()
                and server_thread is not threading.current_thread()):
            try:
                server_thread.join(timeout=1.0)
            except Exception:
                pass
        emit_thread = self._emit_thread
        self._emit_thread = None
        if (emit_thread is not None and emit_thread.is_alive()
                and emit_thread is not threading.current_thread()):
            try:
                emit_thread.join(timeout=1.0)
            except Exception:
                pass
        with self._cond:
            self.url = None
            self._frames = []
            self._pending = []
            self._next_seq = 0
            self._last_ts_ms = None
            self._origin_ts = None
            self._emit_next_ms = 0.0
            self._rem.clear()
