"""Keep ColliderTalk's saved-server list and Monitor list in sync.

Adding a server on the Home screen also gives it an entry on the Monitor
list (stopped until the user starts it).  Adding a Monitor manually also
saves its server on the Home list.  Matching uses host, TCP port and
username so no duplicate rows are created.
"""


if __package__:
    from .bearware_login import is_web_login
else:
    from bearware_login import is_web_login


def _norm_key(host, tcp_port, username):
    try:
        port = int(tcp_port or 10333)
    except Exception:
        port = 10333
    return (str(host or "").strip().lower(), port,
            str(username or "").strip().lower())


def find_matching_server(server_store, host, tcp_port, username):
    key = _norm_key(host, tcp_port, username)
    for server in server_store.servers:
        if _norm_key(server.host, server.tcp_port, server.username) == key:
            return server
    return None


def find_matching_monitor(monitor_store, host, tcp_port, username):
    key = _norm_key(host, tcp_port, username)
    for monitor in monitor_store.monitors:
        if _norm_key(monitor.host, monitor.tcp_port, monitor.username) == key:
            return monitor
    return None


def ensure_monitor_for_server(monitor_store, server, nickname=""):
    """Make sure a server from the Home list has a Monitor entry.

    Returns (monitor, was_added).  An existing monitor is linked to the
    server (server_id) when it was not linked yet.
    """
    if monitor_store is None or server is None or is_web_login(server.username):
        return None, False
    # A linked monitor may deliberately use its own server credentials.
    for monitor in monitor_store.monitors:
        if (monitor.server_id == server.id and
                _norm_key(monitor.host, monitor.tcp_port, "") == _norm_key(server.host, server.tcp_port, "")):
            return monitor, False
    monitor = find_matching_monitor(
        monitor_store, server.host, server.tcp_port, server.username)
    if monitor is not None:
        changed = False
        if not monitor.server_id and getattr(server, "id", None):
            monitor.server_id = server.id
            changed = True
        if changed:
            monitor_store.update(monitor)
        return monitor, False
    from monitor_store import MonitorEntry
    name = (getattr(server, "name", "") or server.host or "Monitor").strip()
    monitor = MonitorEntry(
        name=name,
        host=server.host,
        tcp_port=server.tcp_port,
        udp_port=getattr(server, "udp_port", server.tcp_port),
        username=getattr(server, "username", ""),
        password=getattr(server, "password", ""),
        channel=getattr(server, "channel", ""),
        encrypted=bool(getattr(server, "encrypted", False)),
        nickname=nickname or name,
        server_id=getattr(server, "id", None),
        auto_login=False,
    )
    monitor_store.add(monitor)
    return monitor, True


def ensure_server_for_monitor(server_store, monitor):
    """Make sure a Monitor has a matching server on the Home list.

    `monitor` may be a MonitorEntry or a plain ServerEntry; returns
    (server, was_added).  An existing server is returned as-is.
    """
    if server_store is None or monitor is None:
        return None, False
    linked = server_store.by_id(getattr(monitor, "server_id", None))
    if linked and _norm_key(linked.host, linked.tcp_port, "") == _norm_key(monitor.host, monitor.tcp_port, ""):
        return linked, False
    existing = find_matching_server(
        server_store, monitor.host, monitor.tcp_port,
        getattr(monitor, "username", ""))
    if existing is not None:
        return existing, False
    from store import ServerEntry
    server = ServerEntry(
        name=(getattr(monitor, "name", "") or monitor.host or "Server").strip(),
        host=monitor.host,
        tcp_port=monitor.tcp_port,
        udp_port=getattr(monitor, "udp_port", monitor.tcp_port),
        username=getattr(monitor, "username", ""),
        password=getattr(monitor, "password", ""),
        channel=getattr(monitor, "channel", ""),
        encrypted=bool(getattr(monitor, "encrypted", False)),
    )
    server_store.add(server)
    return server, True


def sync_server_and_monitor_lists(server_store, monitor_store):
    """Two-way sync at startup: every saved server and monitor has a pair."""
    added_monitors = 0
    added_servers = 0
    # Existing servers -> make sure they appear on the Monitor list.
    for server in list(server_store.servers):
        _, added = ensure_monitor_for_server(monitor_store, server)
        if added:
            added_monitors += 1
    # Existing monitors -> make sure their servers are on the Home list.
    for monitor in list(monitor_store.monitors):
        server, added = ensure_server_for_monitor(server_store, monitor)
        if added:
            added_servers += 1
        if server is not None and not monitor.server_id:
            monitor.server_id = server.id
            monitor_store.update(monitor)
    return {"monitors_added": added_monitors, "servers_added": added_servers}
