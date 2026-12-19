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
import socketserver
import struct
import sys
import threading
import time

import numpy as np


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

    def is_running(self):
        return bool(self._thread and self._thread.is_alive())

    def start(self, on_pcm, volume=1.0):
        """on_pcm(pcm_int16_bytes, sample_rate, channels) from capture thread."""
        if self.is_running():
            return True
        if sys.platform != "win32":
            self.error = "Desktop audio capture is only supported on Windows."
            return False
        self._stop.clear()
        self.ready.clear()
        self.error = None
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
                sr_pid = find_screen_reader_process()
                if sr_pid:
                    try:
                        self._capture_process_loopback(on_pcm, int(sr_pid),
                                                       exclude=True)
                        return
                    except Exception as exc:
                        print(f"[DesktopAudio] Exclude screen reader failed "
                              f"({exc}); using full desktop audio", flush=True)
            if self.mode == "desktop":
                # Do not capture ColliderTalk's own sound output.  Otherwise
                # the shared stream (or other users' playback) is captured
                # again and loops back into the media stream.
                try:
                    self._capture_process_loopback(on_pcm, os.getpid(),
                                                   exclude=True)
                    return
                except Exception as exc:
                    print(f"[DesktopAudio] Exclude ColliderTalk failed "
                          f"({exc}); using full desktop audio", flush=True)
            self._capture_default_loopback(on_pcm)
        except Exception as exc:
            self.error = str(exc)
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
                    if (flags.value & AUDCLNT_BUFFERFLAGS_SILENT) or not data_ptr.value:
                        raw = b"\x00" * nbytes
                    else:
                        raw = ctypes.string_at(data_ptr.value, nbytes)
                    pcm = self._to_pcm16(raw, fmt_code, bits, ch, sr)
                    if pcm:
                        try:
                            on_pcm(pcm, sr, ch)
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
                audio_client, AUDCLNT_SHAREMODE_SHARED, flags, 200000, 0,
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



class LivePcmStream:
    """Writes captured PCM to a growing temp WAV file for media streaming.

    TeamTalk's media streamer reads the file as it grows and plays it in
    real time.  A pacer thread appends 10 ms of captured audio (or silence
    when no audio is available) at real time so the file never stops
    growing and the stream stays alive.
    """

    _PREFILL_SECONDS = 0.6

    def __init__(self, max_buffer_seconds=1.0):
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._stopped = False
        self._started = False
        self._pending = bytearray()
        self._pending_format = None  # (sample_rate, channels)
        self._format = None  # (sample_rate, channels)
        self._sample_rate = 48000
        self._channels = 2
        self._frame_bytes = 4
        self._max_buffer_seconds = max(0.2, float(max_buffer_seconds or 1.0))
        self._file_obj = None
        self._path = None
        self._thread = None
        self.url = None

    def _set_format_locked(self, sample_rate, channels):
        sr = max(8000, int(sample_rate or 48000))
        ch = max(1, min(2, int(channels or 2)))
        self._sample_rate = sr
        self._channels = ch
        self._frame_bytes = 2 * ch
        self._format = (sr, ch)

    def start(self, sample_rate=None, channels=None):
        with self._cond:
            if self._started and self.url:
                return self.url
            self._stopped = False
            if self._pending_format is not None:
                fmt = self._pending_format
            elif sample_rate and channels:
                fmt = (sample_rate, channels)
            elif self._format is not None:
                fmt = self._format
            else:
                fmt = (48000, 2)
            self._set_format_locked(fmt[0], fmt[1])
            sr, ch = self._sample_rate, self._channels
            frame = self._frame_bytes
            byte_rate = sr * frame
            import tempfile
            fd, path = tempfile.mkstemp(prefix="collidertalk_desktop_",
                                         suffix=".wav")
            os.close(fd)
            self._file_obj = open(path, "wb")
            self._path = path
            self.url = path
            header = (
                b"RIFF" + struct.pack("<I", 0xFFFFFFFF) + b"WAVE"
                + b"fmt " + struct.pack("<IHHIIHH", 16, WAVE_FORMAT_PCM, ch, sr,
                                        byte_rate, frame, 16)
                + b"data" + struct.pack("<I", 0xFFFFFFFF)
            )
            self._file_obj.write(header)
            prefill_bytes = int(self._PREFILL_SECONDS * byte_rate)
            prefill_bytes -= prefill_bytes % frame
            data = bytearray()
            if self._pending:
                take = min(len(self._pending), prefill_bytes)
                take -= take % frame
                if take > 0:
                    data += self._pending[:take]
                    del self._pending[:take]
            if len(data) < prefill_bytes:
                data += b"\x00" * (prefill_bytes - len(data))
            self._file_obj.write(bytes(data))
            self._file_obj.flush()
            self._started = True
            self._thread = threading.Thread(target=self._pacer_loop,
                                            daemon=True,
                                            name="DesktopAudioFilePacer")
            self._thread.start()
            return path

    def _pacer_loop(self):
        sr = self._sample_rate
        ch = self._channels
        frame = self._frame_bytes
        byte_rate = sr * frame
        chunk_frames = max(1, sr // 100)  # 10 ms
        chunk_bytes = chunk_frames * frame
        sent_seconds = self._PREFILL_SECONDS
        start_time = time.perf_counter()
        while True:
            with self._cond:
                if self._stopped or self._file_obj is None:
                    return
            now = time.perf_counter()
            target = start_time + (sent_seconds - self._PREFILL_SECONDS)
            if now < target:
                time.sleep(min(0.004, target - now))
                continue
            if now - target > 1.0:
                # System was suspended or stalled: skip ahead to real time.
                start_time = now
                sent_seconds = self._PREFILL_SECONDS
            with self._cond:
                if self._stopped or self._file_obj is None:
                    return
                pending_len = len(self._pending)
                take = min(pending_len, chunk_bytes)
                take -= take % frame
                if take >= frame:
                    data = bytes(self._pending[:take])
                    del self._pending[:take]
                    if len(data) < chunk_bytes:
                        data += b"\x00" * (chunk_bytes - len(data))
                else:
                    data = b"\x00" * chunk_bytes
                try:
                    self._file_obj.write(data)
                    self._file_obj.flush()
                except Exception:
                    return
            sent_seconds += chunk_bytes / byte_rate

    def push(self, pcm_bytes, sample_rate, channels):
        if not pcm_bytes:
            return
        with self._cond:
            if self._stopped:
                return
            ch = max(1, min(2, int(channels or 2)))
            sr = max(8000, int(sample_rate or 48000))
            frame = 2 * ch
            if self._pending_format is None:
                self._pending_format = (sr, ch)
            elif self._pending_format != (sr, ch):
                if self._pending:
                    self._pending.clear()
                self._pending_format = (sr, ch)
            if self._started and self._format != (sr, ch):
                ch = self._channels
                frame = self._frame_bytes
            usable = len(pcm_bytes) - (len(pcm_bytes) % frame)
            if usable <= 0:
                return
            self._pending += pcm_bytes[:usable]
            limit = max(self._frame_bytes * self._sample_rate,
                        int(self._frame_bytes * self._sample_rate * self._max_buffer_seconds))
            if len(self._pending) > limit:
                drop = len(self._pending) - limit
                drop -= drop % self._frame_bytes
                del self._pending[:drop]
            self._cond.notify_all()

    def set_format(self, sample_rate, channels):
        with self._cond:
            if self._started:
                return
            if self._pending_format is not None:
                return
            self._set_format_locked(sample_rate, channels)

    def format(self):
        with self._lock:
            return self._format

    def stopped(self):
        with self._lock:
            return self._stopped

    def stop(self):
        with self._cond:
            if self._stopped and self._file_obj is None:
                return
            self._stopped = True
            self._started = False
            self._cond.notify_all()
        thread = self._thread
        if thread is not None and thread.is_alive():
            try:
                thread.join(timeout=1.5)
            except Exception:
                pass
        with self._cond:
            self._thread = None
            file_obj = self._file_obj
            self._file_obj = None
            path = self._path
            self._path = None
            self.url = None
            if file_obj is not None:
                try:
                    file_obj.close()
                except Exception:
                    pass
            if path:
                try:
                    os.remove(path)
                except Exception:
                    pass
            self._pending.clear()
            self._pending_format = None
