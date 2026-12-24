"""Detect TeamTalk clients and transfer their saved servers to ColliderTalk.

Supports TeamTalk X, classic TeamTalk 5 (TeamTalk5.ini) and TeamTalk NG.
Detection only reads local config files of those clients.  Nothing is sent
over the network.
"""

import json
import os
import re
import sys

from store import ServerEntry, is_web_login


# -- small helpers ---------------------------------------------------------

def _appdata_dir():
    return os.environ.get("APPDATA") or os.path.join(
        os.path.expanduser("~"), "AppData", "Roaming")


def _local_appdata_dir():
    return os.environ.get("LOCALAPPDATA") or os.path.join(
        os.path.expanduser("~"), "AppData", "Local")


def _program_dirs():
    dirs = []
    for key in ("PROGRAMFILES", "PROGRAMFILES(X86)"):
        p = os.environ.get(key)
        if p and p not in dirs:
            dirs.append(p)
    local = _local_appdata_dir()
    for sub in ("Programs", ""):
        p = os.path.join(local, sub) if sub else local
        if p and os.path.isdir(p) and p not in dirs:
            dirs.append(p)
    return dirs


def _read_local_text(path):
    try:
        with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def _unquote_ini(value):
    v = (value or "").strip()
    if len(v) >= 2 and v[0] == '"' and v[-1] == '"':
        v = v[1:-1]
        v = v.replace('\\"', '"').replace("\\\\", "\\")
    return v


def _as_bool(value):
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def _as_port(value, fallback=10333):
    try:
        n = int(str(value or "").strip())
        if 0 < n < 65536:
            return n
    except Exception:
        pass
    return fallback


def _registry_installs():
    """Return (display_name, install_location, exe_path) from Windows uninstall entries."""
    if sys.platform != "win32":
        return []
    try:
        import winreg
    except Exception:
        return []
    results = []
    try:
        roots = [
            (winreg.HKEY_LOCAL_MACHINE,
             r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE,
             r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_CURRENT_USER,
             r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        ]
        for root, path in roots:
            try:
                key = winreg.OpenKey(root, path)
            except OSError:
                continue
            with key:
                try:
                    count = winreg.QueryInfoKey(key)[0]
                except OSError:
                    count = 0
                for i in range(count):
                    try:
                        sub_name = winreg.EnumKey(key, i)
                        sub = winreg.OpenKey(key, sub_name)
                    except OSError:
                        continue
                    with sub:
                        vals = {}
                        for name in ("DisplayName", "InstallLocation",
                                     "DisplayIcon", "UninstallString"):
                            try:
                                vals[name] = str(winreg.QueryValueEx(sub, name)[0] or "")
                            except OSError:
                                vals[name] = ""
                        if vals["DisplayName"] or vals["InstallLocation"]:
                            results.append((
                                vals["DisplayName"],
                                vals["InstallLocation"],
                                vals["DisplayIcon"] or vals["UninstallString"],
                            ))
    except Exception:
        pass
    return results


def _find_installed_exe(keyword_list, exe_names):
    """Find an installed executable by uninstall entries and common folders."""
    found = []
    for display, location, icon in _registry_installs():
        text = f"{display} {location} {icon}".lower()
        if not any(k in text for k in keyword_list):
            continue
        dirs = []
        if location and os.path.isdir(location.strip('"')):
            dirs.append(location.strip('"'))
        if icon:
            icon_path = icon.strip().strip('"').split(",")[0]
            if os.path.isfile(icon_path):
                dirs.append(os.path.dirname(icon_path))
        for d in dirs:
            for exe in exe_names:
                p = os.path.join(d, exe)
                if os.path.isfile(p) and p not in found:
                    found.append(p)
    # Known install folders and loose scan of Program Files.
    for base in _program_dirs():
        try:
            entries = os.listdir(base)
        except OSError:
            continue
        for item in entries:
            low = item.lower()
            if not any(k in low for k in keyword_list):
                continue
            folder = os.path.join(base, item)
            if os.path.isdir(folder):
                for exe in exe_names:
                    p = os.path.join(folder, exe)
                    if os.path.isfile(p) and p not in found:
                        found.append(p)
    return found


def _find_config_file(app_label, exe_paths=(), appdata_names=()):
    """Find the main settings file for a Qt/QSettings based TeamTalk client."""
    candidates = []
    for exe in exe_paths:
        try:
            candidates.append(os.path.join(os.path.dirname(exe), f"{app_label}.ini"))
        except Exception:
            pass
    appdata = _appdata_dir()
    for name in appdata_names:
        candidates.append(os.path.join(appdata, name, f"{app_label}.ini")
                          if name else os.path.join(appdata, f"{app_label}.ini"))
    # TeamTalk X stores its ini below the organization folder (mrido1).
    try:
        for item in os.listdir(appdata):
            p = os.path.join(appdata, item, f"{app_label}.ini")
            if os.path.isfile(p):
                candidates.append(p)
    except OSError:
        pass
    seen = set()
    for p in candidates:
        p = os.path.normpath(p)
        if p.lower() in seen:
            continue
        seen.add(p.lower())
        if os.path.isfile(p):
            return p
    return ""


def _parse_ini_sections(path):
    """Parse Qt QSettings INI into {section_lower: {key_lower: value}}."""
    sections = {}
    current = None
    for raw in _read_local_text(path).splitlines():
        line = raw.strip()
        if not line or line.startswith(";") or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1].strip().lower()
            sections.setdefault(current, {})
            continue
        if current is None or "=" not in line:
            continue
        key, value = line.split("=", 1)
        sections[current][key.strip().lower()] = _unquote_ini(value)
    return sections


def _entries_from_qsettings(path):
    """Read [serverentries] from TeamTalk5.ini / TeamTalk X.ini."""
    sections = _parse_ini_sections(path)
    raw_entries = sections.get("serverentries", {})
    grouped = {}
    for key, value in raw_entries.items():
        m = re.match(r"^(\d+)_(.+)$", key)
        if not m:
            continue
        grouped.setdefault(m.group(1), {})[m.group(2).lower()] = value
    servers = []
    for idx in sorted(grouped, key=lambda x: (int(x), x)):
        e = grouped[idx]
        host = str(e.get("hostaddr") or e.get("host") or "").strip()
        if not host:
            continue
        tcp = _as_port(e.get("tcpport"), 10333)
        udp = _as_port(e.get("udpport"), tcp)
        servers.append({
            "name": str(e.get("name") or "").strip() or host,
            "host": host,
            "tcp_port": tcp,
            "udp_port": udp,
            "username": str(e.get("username") or ""),
            "password": str(e.get("password") or ""),
            "channel": str(e.get("channel") or ""),
            "encrypted": _as_bool(e.get("encrypted")),
            "nickname": str(e.get("nickname") or ""),
        })
    nickname = str(sections.get("general_", {}).get("nickname", "")
                   or sections.get("general", {}).get("nickname", "")).strip()
    return servers, nickname


def _entries_from_teamtalk_ng(path):
    text = _read_local_text(path)
    if not text:
        return []
    try:
        data = json.loads(text)
    except Exception:
        return []
    if isinstance(data, dict):
        for key in ("Servers", "Profiles", "ServerProfiles", "profiles"):
            if isinstance(data.get(key), list):
                data = data[key]
                break
    if not isinstance(data, list):
        return []
    servers = []
    for item in data:
        if not isinstance(item, dict):
            continue
        host = str(item.get("Host") or item.get("host") or "").strip()
        if not host:
            continue
        tcp = _as_port(item.get("TcpPort", item.get("port")), 10333)
        udp = _as_port(item.get("UdpPort", tcp), tcp)
        servers.append({
            "name": str(item.get("DisplayName") or item.get("Name")
                        or item.get("name") or "").strip() or host,
            "host": host,
            "tcp_port": tcp,
            "udp_port": udp,
            "username": str(item.get("Username") or item.get("username") or ""),
            "password": str(item.get("Password") or item.get("password") or ""),
            "channel": str(item.get("ChannelPath") or item.get("channel") or ""),
            "encrypted": bool(item.get("IsEncrypted", item.get("encrypted", False))),
            "nickname": str(item.get("Nickname") or item.get("nickname") or ""),
        })
    return servers


# -- detection -------------------------------------------------------------

def detect_teamtalk_apps():
    """Return a list of detected TeamTalk data sources with saved servers."""
    sources = []
    appdata = _appdata_dir()

    # TeamTalk X (installed client, config in %APPDATA%\\mrido1\\TeamTalk X.ini)
    x_exes = _find_installed_exe(["teamtalk x", "teamtalkx"], ["TeamTalkX.exe", "TeamTalk X.exe"])
    x_cfg = _find_config_file(
        "TeamTalk X", x_exes,
        ["mrido1", "TeamTalk X", "TeamTalkX"])
    if x_exes or x_cfg:
        servers = []
        nickname = ""
        if x_cfg:
            servers, nickname = _entries_from_qsettings(x_cfg)
        if not nickname:
            for exe in x_exes:
                for name in ("general.ini", "TeamTalk X.ini"):
                    p = os.path.join(os.path.dirname(exe), name)
                    if os.path.isfile(p):
                        _, nick = _entries_from_qsettings(p)
                        if nick:
                            nickname = nick
                            break
        if servers or x_exes:
            sources.append({
                "id": "teamtalk_x",
                "name": "TeamTalk X",
                "config_path": x_cfg,
                "exe_paths": x_exes,
                "servers": servers,
                "nickname": nickname,
            })

    # Classic TeamTalk 5 (BearWare)
    t5_exes = _find_installed_exe(
        ["teamtalk 5", "teamtalk5", "bearware"],
        ["TeamTalk5.exe", "TeamTalk.exe"])
    t5_cfg = _find_config_file(
        "TeamTalk5", t5_exes,
        ["", "BearWare.dk", "TeamTalk5", "TeamTalk5 Client"])
    if t5_exes or t5_cfg:
        servers = []
        nickname = ""
        if t5_cfg:
            servers, nickname = _entries_from_qsettings(t5_cfg)
        if servers or (t5_exes and t5_cfg):
            sources.append({
                "id": "teamtalk5",
                "name": "TeamTalk 5",
                "config_path": t5_cfg,
                "exe_paths": t5_exes,
                "servers": servers,
                "nickname": nickname,
            })

    # TeamTalk NG (JSON server profiles)
    ng_cfg = os.path.join(appdata, "TeamTalk NG", "server-profiles.json")
    if os.path.isfile(ng_cfg):
        servers = _entries_from_teamtalk_ng(ng_cfg)
        nickname = ""
        try:
            settings_path = os.path.join(appdata, "TeamTalk NG", "settings.json")
            with open(settings_path, "r", encoding="utf-8-sig") as f:
                ng_settings = json.load(f)
            if isinstance(ng_settings, dict):
                nickname = str(ng_settings.get("DefaultNickname", "") or "").strip()
        except Exception:
            pass
        if servers:
            sources.append({
                "id": "teamtalk_ng",
                "name": "TeamTalk NG",
                "config_path": ng_cfg,
                "exe_paths": [],
                "servers": servers,
                "nickname": nickname,
            })

    return sources


# -- transfer --------------------------------------------------------------

def _source_key(name, host, tcp_port, username):
    return (str(name or "").strip().lower(),
            str(host or "").strip().lower(),
            int(tcp_port or 10333),
            str(username or "").strip().lower())


def import_teamtalk_source(source, server_store, settings_store=None,
                           monitor_store=None):
    """Copy saved servers from a detected TeamTalk client into ColliderTalk.

    A server is treated as already present only when its name, host, port
    and username all match.  Two TeamTalk entries for the same host with
    different names (for example a renamed server) are kept as separate
    rows so the transferred server is visible in the list.
    """
    from monitor_store import MonitorEntry
    added_servers = 0
    skipped_servers = 0
    added_monitors = 0
    skipped_monitors = 0
    seen = set()
    servers = list(source.get("servers", []) or [])
    session_nickname = str(source.get("nickname", "") or "").strip()

    existing_servers = {
        _source_key(s.name, s.host, s.tcp_port, s.username): s
        for s in server_store.servers
    } if server_store is not None else {}
    existing_monitors = {
        _source_key(m.name, m.host, m.tcp_port, m.username): m
        for m in (monitor_store.monitors if monitor_store is not None else [])
    }

    for item in servers:
        host = str(item.get("host", "") or "").strip()
        if not host:
            continue
        tcp = _as_port(item.get("tcp_port"), 10333)
        udp = _as_port(item.get("udp_port"), tcp)
        username = str(item.get("username", "") or "")
        name = str(item.get("name", "") or "").strip() or host
        key = _source_key(name, host, tcp, username)
        if key in seen:
            continue
        seen.add(key)
        password = str(item.get("password", "") or "")
        channel = str(item.get("channel", "") or "")
        encrypted = bool(item.get("encrypted", False))

        server_obj = existing_servers.get(key)
        if server_obj is not None or server_store is None:
            skipped_servers += 1
        else:
            server_obj = ServerEntry(
                name=name, host=host, tcp_port=tcp, udp_port=udp,
                username=username, password=password, channel=channel,
                encrypted=encrypted)
            server_store.add(server_obj)
            existing_servers[key] = server_obj
            added_servers += 1

        if monitor_store is not None and not is_web_login(username):
            monitor = existing_monitors.get(key)
            if monitor is not None:
                skipped_monitors += 1
            else:
                nickname = str(item.get("nickname", "") or "").strip() or session_nickname
                monitor = MonitorEntry(
                    name=name, host=host, tcp_port=tcp, udp_port=udp,
                    username=username, password=password, channel=channel,
                    encrypted=encrypted, nickname=nickname or name,
                    server_id=(server_obj.id if server_obj is not None else None),
                    auto_login=False)
                monitor_store.add(monitor)
                existing_monitors[key] = monitor
                added_monitors += 1
            if (monitor is not None and server_obj is not None
                    and not monitor.server_id):
                monitor.server_id = server_obj.id
                monitor_store.update(monitor)

    nickname_set = False
    if settings_store is not None and session_nickname:
        current = str(settings_store.get("display_name", "") or "").strip()
        if not current or current.lower() == "user":
            settings_store.set("display_name", session_nickname)
            nickname_set = True

    return {
        "source": source.get("name", "TeamTalk"),
        "servers_total": len(seen),
        "servers_added": added_servers,
        "servers_skipped": skipped_servers,
        "monitors_added": added_monitors,
        "monitors_skipped": skipped_monitors,
        "nickname_set": nickname_set,
    }
