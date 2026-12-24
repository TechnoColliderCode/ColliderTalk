'''Pure-Python TeamTalk 5 text protocol client for ColliderTalk monitors.

Ported from ColliderCom.  Implements the TCP-based TeamTalk text protocol
without requiring the native SDK or DLL, so monitors stay independent from
the main ColliderTalk connection and several monitors can run at once.
'''

import socket
import ssl
import threading
import time
import re
import sys
import os
import secrets
from collections import OrderedDict

if __package__:
    from .config import DATA_DIR
else:
    from config import DATA_DIR

DEBUG_LOG = os.path.join(DATA_DIR, 'monitor_debug.log')


def _dbg(msg):
    '''Opt-in diagnostics. Keep command contents and credentials out of logs.'''
    if os.environ.get("COLLIDERTALK_MONITOR_DEBUG") != "1":
        return
    try:
        with open(DEBUG_LOG, 'a', encoding='utf-8') as f:
            f.write(f"{time.strftime('%H:%M:%S')} {msg}\n")
    except Exception:
        pass


def _parse_parms(line):
    '''Parse a TeamTalk key=value line into an OrderedDict.

    Handles quoted values and bare values. Returns dict of str->str.
    '''
    result = OrderedDict()
    i = 0
    length = len(line)
    while i < length:
        while i < length and line[i] == ' ':
            i += 1
        if i >= length:
            return result
        key_start = i
        while i < length and line[i] not in ('=', ' ', '\t'):
            i += 1
        if i >= length or line[i] != '=':
            return result
        key = line[key_start:i].lower()
        i += 1
        if i >= length:
            result[key] = ''
            return result
        if line[i] == '"':
            i += 1
            val_start = i
            while i < length and line[i] != '"':
                if line[i] == '\\' and i + 1 < length:
                    i += 2
                else:
                    i += 1
            value = line[val_start:i]
            if i < length:
                i += 1
        else:
            val_start = i
            while i < length and line[i] not in (' ', '\t'):
                i += 1
            value = line[val_start:i]
        result[key] = value
    return result


class TTClient:
    '''TeamTalk text protocol client.

    Connects to a TeamTalk server over TCP (optionally SSL) and
    implements the text-based command/response protocol.
    '''

    PROTOCOL_VERSION = '5.14'
    CLIENT_NAME = 'ColliderTalk Monitor'
    CLIENT_VERSION = '100'

    STATE_DISCONNECTED = 'disconnected'
    STATE_CONNECTING = 'connecting'
    STATE_CONNECTED = 'connected'
    STATE_LOGGING_IN = 'loggingIn'
    STATE_LOGGED_IN = 'loggedIn'
    STATE_LOGIN_ERROR = 'loginError'

    def __init__(self, server_config, event_callback=None):
        '''
        Args:
            server_config: dict with keys: name, host, port, username, password,
                           nickname, encrypted, channel, chanpassword, etc.
            event_callback: callable(event_name: str, data: dict) for all events.
        '''
        self.config = server_config
        self.name = server_config.get('name', 'Unknown')
        self.host = server_config.get('host', '')
        self.port = int(server_config.get('port', 10333))
        self.username = server_config.get('username', '')
        self.password = server_config.get('password', '')
        self.nickname = server_config.get('nickname', 'ColliderCom User')
        self.encrypted = bool(server_config.get('encrypted', 0))
        self.channel = server_config.get('channel', '')
        self.chanpassword = server_config.get('chanpassword', '')
        self.statusmode = int(server_config.get('statusmode', 0))
        self.statusmsg = server_config.get('statusmsg', '')

        self.state = self.STATE_DISCONNECTED
        self.userid = None
        self.sock = None
        self._ssl_sock = None
        self._lock = threading.Lock()
        self._watcher_thread = None
        self._pinger_thread = None
        self._running = False
        self._cmd_id = 0
        self._usertimeout = 60

        self.users = OrderedDict()
        self.channels = OrderedDict()
        self.me = None
        self._nick_cache = {}
        self._channel_id = None

        self._event_callback = event_callback

    def _emit(self, event, data=None):
        '''Dispatch an event to the callback.'''
        if self._event_callback:
            try:
                self._event_callback(event, data or {})
            except Exception:
                pass

    def _next_id(self):
        self._cmd_id += 1
        return self._cmd_id

    def _send(self, line, recipient=None):
        '''Send a line to the server.'''
        if not self.sock:
            return False
        with self._lock:
            try:
                if recipient is not None:
                    uid, connection_id = recipient
                    if not connection_id or self.users.get(uid, {}).get("connection_id") != connection_id:
                        return False
                data = (line + '\r\n').encode('utf-8')
                transport = self._ssl_sock if self.encrypted else self.sock
                if transport is not None:
                    transport.sendall(data)
                    return True
            except Exception:
                self._handle_disconnect()
        return False

    def _remember_user(self, parms):
        uid = parms.get("userid", "")
        if not uid:
            return
        with self._lock:
            user = self.users.get(uid)
            if user is None:
                user = {"connection_id": secrets.token_hex(16)}
                self.users[uid] = user
            user.update({key: value for key, value in parms.items() if key != "connection_id"})

    def connect(self):
        '''Connect to the server and start receiver/pinger threads.'''
        if self.state not in (self.STATE_DISCONNECTED, self.STATE_LOGIN_ERROR):
            _dbg(f'CONNECT skipped, state={self.state}')
            return
        _dbg(f'CONNECT to {self.host}:{self.port}')
        self.state = self.STATE_CONNECTING
        self._emit('_connecting_', {'name': self.name})
        try:
            self.sock = socket.create_connection((self.host, self.port), timeout=10)
            self.sock.settimeout(7)
            if self.encrypted:
                # Never consume a cleartext greeting on an encrypted profile.
                ctx = ssl.create_default_context()
                self._ssl_sock = ctx.wrap_socket(self.sock, server_hostname=self.host)
            transport = self._ssl_sock if self.encrypted else self.sock
            welcome = self._read_line(transport)
            transport.settimeout(None)

            if not welcome:
                raise ConnectionError('No welcome line received')

            if welcome.lower().startswith('teamtalk ') or welcome.lower().startswith('welcome'):
                parms = _parse_parms(welcome.split(' ', 1)[1] if ' ' in welcome else '')
                self.userid = parms.get('userid')
                self._usertimeout = int(parms.get('usertimeout', '60'))
                self._emit('welcome', dict(parms))
            else:
                raise ConnectionError(f'Unexpected welcome: {welcome}')

            self.state = self.STATE_CONNECTED
            self._running = True

            self._watcher_thread = threading.Thread(target=self._watcher, daemon=True)
            self._watcher_thread.start()

            self._pinger_thread = threading.Thread(target=self._pinger, daemon=True)
            self._pinger_thread.start()

            self._emit('_connected_', {'name': self.name})
        except Exception as e:
            self.state = self.STATE_DISCONNECTED
            self._emit('_connect_error_', {'name': self.name, 'error': str(e)})
            self._cleanup_socket()

    def login(self):
        '''Send login command after connecting.'''
        if self.state != self.STATE_CONNECTED:
            _dbg(f'LOGIN skipped, state={self.state}')
            return
        _dbg('LOGIN sending login command')
        self.state = self.STATE_LOGGING_IN
        cmd_id = self._next_id()
        parts = [
            'login',
            f'id={cmd_id}',
            f'username="{self.username}"',
            f'password="{self.password}"',
            f'nickname="{self.nickname}"',
            f'clientname="{self.CLIENT_NAME} ({sys.platform})"',
            f'version={self.CLIENT_VERSION}',
            f'protocol={self.PROTOCOL_VERSION}',
            f'udpport={self.port}']
        self._send(' '.join(parts))

    def join_channel(self, chanid, password=''):
        '''Join a channel by ID.'''
        if password:
            self._send(f'join chanid={chanid} password="{password}"')
            return
        self._send(f'join chanid={chanid}')

    def join_channel_by_name(self, name, password=''):
        '''Join a channel by name (server will match).'''
        if password:
            self._send(f'join channel="{name}" password="{password}"')
            return
        self._send(f'join channel="{name}"')

    def leave_channel(self):
        '''Leave the current channel.'''
        self._send('leave')

    def send_channel_message(self, message):
        '''Send a message to the current channel.'''
        chanid = self._channel_id if self._channel_id is not None else ''
        self._send(f'message type=2 chanid={chanid} content="{message}"')

    def send_private_message(self, userid, message, connection_id=None):
        '''Send a private message to a user.'''
        safe = str(message or '').replace('\\', '\\\\').replace('"', '\\"')
        safe = safe.replace('\r', ' ').replace('\n', ' ')
        return self._send(f'message type=1 destuserid={userid} content="{safe}"',
                          recipient=(str(userid), connection_id))

    def send_broadcast(self, message):
        '''Send a broadcast message to all users.'''
        self._send(f'message type=3 content="{message}"')

    def change_nickname(self, nick):
        '''Change nickname.'''
        self._send(f'changenick nickname="{nick}"')

    def request_channel_list(self):
        '''Request the full channel list.'''
        self._send('listchan')

    def request_user_list(self):
        '''Request the full user list.'''
        self._send('listuser')

    def disconnect(self):
        '''Disconnect from the server.'''
        try:
            self._send('quit')
        except Exception:
            pass
        self._running = False
        self.state = self.STATE_DISCONNECTED
        self._cleanup_socket()
        self.users.clear()
        self.channels.clear()
        self.me = None
        self._emit('_disconnected_', {'name': self.name})

    def _cleanup_socket(self):
        try:
            if self._ssl_sock:
                self._ssl_sock.close()
        except Exception:
            pass
        try:
            if self.sock:
                self.sock.close()
        except Exception:
            pass
        self.sock = None
        self._ssl_sock = None

    def _handle_disconnect(self):
        if self._running:
            self._running = False
            self.state = self.STATE_DISCONNECTED
            self._cleanup_socket()
            self._emit('_disconnected_', {'name': self.name})

    def _read_line(self, sock):
        '''Read a \\r\\n terminated line from a socket.'''
        buf = b''
        while True:
            chunk = sock.recv(1)
            if not chunk:
                raise ConnectionError('Connection closed')
            if chunk == b'\r':
                continue
            if chunk == b'\n':
                return buf.decode('utf-8', errors='replace').strip()
            buf += chunk

    def _watcher(self):
        '''Background thread: read lines from server and dispatch events.'''
        sock = self._ssl_sock if self.encrypted else self.sock
        while self._running and sock:
            try:
                line = self._read_line(sock)

                if not line:
                    continue

                if line.lower().startswith('teamtalk '):
                    line = line[len('teamtalk '):]

                if line.strip().lower() == 'pong':
                    continue

                self._process_line(line)
            except Exception:
                if self._running:
                    self._handle_disconnect()
                return

    def _pinger(self):
        '''Background thread: send keepalive pings.'''
        interval = max(self._usertimeout * 0.5, 5)
        while self._running:
            time.sleep(interval)
            if self._running:
                self._send('ping')

    def _process_line(self, line):
        '''Parse and dispatch a single protocol line.'''
        _dbg('Received server frame')

        if line.lower().startswith('begin'):
            self._in_block = True
            self._block_lines = []
            _dbg('BLOCK START')
            return

        if line.lower().startswith('end'):
            _dbg(f'BLOCK END, {len(getattr(self, "_block_lines", []))} lines')
            if self._in_block and hasattr(self, '_block_lines'):
                self._process_block(self._block_lines)
            self._in_block = False
            self._block_lines = []
            return

        if getattr(self, '_in_block', False):
            self._block_lines.append(line)
            return

        self._emit('_rawline_', {'name': self.name, 'line': line[:120]})

        parts = line.split(None, 1)
        if not parts:
            return

        cmd = parts[0].lower()
        parms_str = parts[1] if len(parts) > 1 else ''
        parms = _parse_parms(parms_str)

        handler = getattr(self, f'_event_{cmd}', None)
        if handler:
            handler(parms, line)
            return

        self._emit(cmd, dict(parms))

    def _process_block(self, lines):
        '''Process lines inside a begin/end response block.'''
        _dbg(f'PROCESS BLOCK: {len(lines)} lines')
        found_ok = False
        found_error = None
        for line in lines:
            parts = line.split(None, 1)
            if not parts:
                continue
            cmd = parts[0].lower()
            parms_str = parts[1] if len(parts) > 1 else ''
            parms = _parse_parms(parms_str)

            if cmd == 'addchannel' and 'chanid' in parms and 'channel' in parms:
                cid = parms['chanid']
                self.channels[cid] = dict(parms)
                _dbg(f'  STORED CHANNEL: chanid={cid} channel={parms["channel"]}')
                continue

            if cmd == 'adduser' and 'userid' in parms:
                self._remember_user(parms)
                continue

            if cmd == 'accepted':
                self.me = dict(parms)
                if parms.get('userid'):
                    self.userid = parms.get('userid')
                continue

            if cmd == 'loggedin':
                uid = parms.get('userid', '')
                if uid:
                    self._remember_user(parms)
                    self._nick_cache[uid] = parms.get('nickname', '')
                continue

            if cmd == 'ok':
                found_ok = True
                continue

            if cmd == 'error':
                found_error = parms.get('message', 'Unknown error')

        _dbg(f'Total channels now: {len(self.channels)}')
        if found_error:
            _dbg('Server returned an error')
            self.state = self.STATE_LOGIN_ERROR
            self._emit('_error_', {'name': self.name, 'error': found_error})
            self._handle_disconnect()
            return

        if found_ok and self.state == self.STATE_LOGGING_IN:
            self.state = self.STATE_LOGGED_IN
            _dbg('LOGIN OK (from block) - sending status')
            self._send_status()
            self._emit('loggedin',
                       {'name': self.name,
                        'userid': self.userid,
                        'nickname': self.nickname})

        self._try_auto_join()

    def _event_ok(self, parms, raw):
        cmd_id = parms.get('id', '')
        _dbg(f'EVENT OK: id={cmd_id} state={self.state}')
        self._emit('ok', dict(parms))

        if self.state == self.STATE_LOGGING_IN:
            self.state = self.STATE_LOGGED_IN
            _dbg('LOGIN OK - sending status')
            self._send_status()
            self._emit('loggedin',
                       {'name': self.name,
                        'userid': self.userid,
                        'nickname': self.nickname})
            self._try_auto_join()

    def _send_status(self):
        '''Send status mode and message after login.'''
        cmd = f'changestatus statusmode={self.statusmode} statusmsg="{self.statusmsg}"'
        _dbg('Sending status')
        self._send(cmd)

    def _try_auto_join(self):
        '''Try to auto-join the configured channel. Joins only once.'''
        _dbg(f"TRY AUTO-JOIN: state={self.state} channel='{self.channel}' has_joined={getattr(self, '_has_joined', False)}")

        if self.state != self.STATE_LOGGED_IN:
            _dbg('SKIP: not logged in')
            return
        if not self.channel:
            _dbg('SKIP: no channel configured')
            return
        if getattr(self, '_has_joined', False):
            _dbg('SKIP: already joined')
            return

        _dbg(f'Channels available: {len(self.channels)}')
        for cid, ch in self.channels.items():
            _dbg(f"  chanid={cid} channel='{ch.get('channel', '?')}'")

        raw_target = self.channel.strip()
        target = raw_target.strip('/').lower()
        _dbg(f"Looking for: '{target}'")
        for cid, ch in self.channels.items():
            chname_full = str(ch.get('channel', '') or '').strip().lower()
            chname = chname_full.strip('/')
            if not chname_full:
                continue
            _dbg(f"  comparing '{chname_full}' vs '{target}'")

            # A plain "/" means the server root channel.
            is_root = (not target and chname_full == '/')
            if (is_root or str(cid).lower() == target or target == chname_full
                    or (target and chname and (target == chname
                                               or target in chname_full
                                               or chname in target))):
                self._has_joined = True
                self._channel_id = cid
                pw = f' password="{self.chanpassword}"' if self.chanpassword else ''
                cmd = f'join chanid={cid}{pw}'
                _dbg('Joining channel')
                self._send(cmd)
                self._emit('_debug_', {'name': self.name, 'message': f'>>> JOINED: {cmd}'})
                return

        _dbg(f"NO MATCH for '{target}'")

    def _event_error(self, parms, raw):
        if self.state == self.STATE_LOGGING_IN:
            self.state = self.STATE_LOGIN_ERROR
        self._emit('error', {'name': self.name,
                             'message': parms.get('message', raw),
                             **dict(parms)})

    def _event_accepted(self, parms, raw):
        '''Server accepted login and sent user info.'''
        self.me = dict(parms)
        self.userid = parms.get('userid', self.userid)
        self._emit('accepted', dict(parms))

    def _event_loggedin(self, parms, raw):
        self._remember_user(parms)
        self._emit('loggedin', {'name': self.name, **dict(parms)})

    def _event_loggedout(self, parms, raw):
        uid = parms.get('userid', '')
        with self._lock:
            nick = self.users.pop(uid, {}).get('nickname', '') or self._nick_cache.pop(uid, f'User#{uid}')
        self._emit('loggedout', {'name': self.name, 'nickname': nick, **dict(parms)})

    def _event_adduser(self, parms, raw):
        uid = parms.get('userid', '')
        self._remember_user(parms)
        nick = parms.get('nickname', '')
        if nick:
            self._nick_cache[uid] = nick
        self._emit('adduser', {'name': self.name, **dict(parms)})

    def _event_removeuser(self, parms, raw):
        uid = parms.get('userid', '')
        with self._lock:
            user = self.users.get(uid, {})
            nick = user.get('nickname', f'User#{uid}')
            me = self.me or {}
            if int(me.get('usertype', 1)) == 2 or int(me.get('userrights', 0)) & 2:
                user['chanid'] = '0'
            else:
                self.users.pop(uid, None)
        self._emit('removeuser', {'name': self.name, 'nickname': nick, **dict(parms)})

    def _event_updateuser(self, parms, raw):
        uid = parms.get('userid', '')
        if uid in self.users:
            self._remember_user(parms)
        nick = parms.get('nickname', '')
        if nick:
            self._nick_cache[uid] = nick
        self._emit('updateuser', {'name': self.name, **dict(parms)})

    def _event_addchannel(self, parms, raw):
        cid = parms.get('chanid', '')
        self.channels[cid] = dict(parms)
        self._emit('addchannel', {'name': self.name, **dict(parms)})

        if self.channel and self.state == self.STATE_LOGGED_IN:
            self._try_auto_join()
            return

    def _event_removechannel(self, parms, raw):
        cid = parms.get('chanid', '')
        self.channels.pop(cid, None)
        self._emit('removechannel', {'name': self.name, **dict(parms)})

    def _event_updatechannel(self, parms, raw):
        cid = parms.get('chanid', '')
        if cid in self.channels:
            self.channels[cid].update(parms)
        self._emit('updatechannel', {'name': self.name, **dict(parms)})

    def _event_joined(self, parms, raw):
        if parms.get('chanid') is not None:
            self._channel_id = parms.get('chanid')
        self._emit('joined', {'name': self.name, **dict(parms)})

    def _event_left(self, parms, raw):
        self._emit('left', {'name': self.name, **dict(parms)})

    def _event_messagedeliver(self, parms, raw):
        '''Incoming message.'''
        msg_type = int(parms.get('type', '1'))
        src_uid = parms.get('srcuserid', '')
        content = parms.get('content', '')

        sender_info = dict(self.users.get(src_uid, {}))
        sender = sender_info.get('nickname', f'User#{src_uid}')

        type_labels = {
            1: 'whisper',
            2: 'channel',
            3: 'broadcast',
            4: 'custom'}
        self._emit('messagedeliver',
                   {'name': self.name,
                    'type': msg_type,
                    'type_name': type_labels.get(msg_type, 'unknown'),
                    'sender': sender,
                    'sender_id': src_uid,
                    'content': content,
                    **dict(parms),
                    'sender_connection_id': sender_info.get('connection_id'),
                    'sender_username': sender_info.get('username'),
                    'sender_nickname': sender_info.get('nickname')})

    def _event_kicked(self, parms, raw):
        self._emit('kicked', {'name': self.name, **dict(parms)})

    def _event_serverupdate(self, parms, raw):
        self._emit('serverupdate', {'name': self.name, **dict(parms)})

    def _event_stats(self, parms, raw):
        self._emit('stats', {'name': self.name, **dict(parms)})

    def _event_addfile(self, parms, raw):
        self._emit('addfile', {'name': self.name, **dict(parms)})

    def _event_removefile(self, parms, raw):
        self._emit('removefile', {'name': self.name, **dict(parms)})
