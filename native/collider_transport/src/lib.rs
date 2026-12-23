//! Independent TeamTalk 5 text, file and voice transport. No TeamTalk SDK linkage.
//! The caller serializes requests for each session, including its destruction.
mod files;
mod voice;
use native_tls::TlsConnector;
use serde_json::{json, Map, Value};
use std::ffi::{c_char, CStr, CString};
use std::io::{self, Read, Write};
use std::net::{TcpStream, ToSocketAddrs};
use std::time::{Duration, Instant};

const LIMIT: usize = 64 * 1024;
type Result<T> = std::result::Result<T, &'static str>;
trait Transport: Read + Write {}
impl<T: Read + Write> Transport for T {}

struct Connection {
    plain_peer: Option<std::net::SocketAddr>,
    voice: Option<voice::Voice>,
    user_id: u16,
    channel: u16,
    opus_channels: std::collections::HashSet<u16>,
    socket: Box<dyn Transport + Send>,
    buffer: Vec<u8>,
    last_ping: Instant,
    interval: Duration,
}

fn identifier(name: &str) -> bool {
    !name.is_empty() && name.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_')
}

fn command(name: &str, args: &Map<String, Value>) -> Result<String> {
    if !identifier(name) {
        return Err("invalid command");
    }
    let mut line = name.to_owned();
    for (key, value) in args {
        if !identifier(key) {
            return Err("invalid field");
        }
        line.push(' ');
        line.push_str(key);
        line.push('=');
        match value {
            Value::String(text) => {
                line.push('"');
                for ch in text.chars() {
                    match ch {
                        '\0' => return Err("invalid text"),
                        '\n' => line.push_str("\\n"),
                        '\r' => line.push_str("\\r"),
                        '"' | '\\' => {
                            line.push('\\');
                            line.push(ch);
                        }
                        _ => line.push(ch),
                    }
                }
                line.push('"');
            }
            Value::Number(n) if n.is_i64() || n.is_u64() => line.push_str(&n.to_string()),
            Value::Bool(b) => line.push(if *b { '1' } else { '0' }),
            Value::Array(v) if v.iter().all(Value::is_i64) => line.push_str(&value.to_string()),
            _ => return Err("unsupported field type"),
        }
    }
    if line.len() + 2 > LIMIT {
        return Err("command too long");
    }
    line.push_str("\r\n");
    Ok(line)
}

fn parse(line: &str) -> Result<Value> {
    let (event, rest) = line.split_once(' ').unwrap_or((line, ""));
    if !identifier(event) {
        return Err("invalid event");
    }
    let mut fields = Map::new();
    let mut rest = rest.trim_start();
    while !rest.is_empty() {
        let (key, tail) = rest.split_once('=').ok_or("missing field value")?;
        if !identifier(key) {
            return Err("invalid field name");
        }
        let mut value = String::new();
        if let Some(quoted) = tail.strip_prefix('"') {
            let mut chars = quoted.chars();
            loop {
                match chars.next().ok_or("incomplete quote")? {
                    '"' => break,
                    '\\' => value.push(match chars.next().ok_or("incomplete escape")? {
                        'r' => '\r',
                        'n' => '\n',
                        c => c,
                    }),
                    c => value.push(c),
                }
            }
            rest = chars.as_str();
        } else {
            let end = tail.find(' ').unwrap_or(tail.len());
            value.push_str(&tail[..end]);
            rest = &tail[end..];
        }
        fields.insert(key.to_ascii_lowercase(), Value::String(value));
        rest = rest.trim_start();
    }
    Ok(json!({"event":event.to_ascii_lowercase(),"fields":fields}))
}

impl Connection {
    fn connect(req: &Value) -> Result<(Self, Value)> {
        let host = req["host"].as_str().ok_or("missing host")?;
        let port = req["port"]
            .as_u64()
            .and_then(|p| u16::try_from(p).ok())
            .filter(|p| *p != 0)
            .ok_or("invalid port")?;
        let tls = req["tls"].as_bool().ok_or("explicit TLS choice required")?;
        let timeout = Duration::from_secs(7);
        let tcp = (host, port)
            .to_socket_addrs()
            .map_err(|_| "address lookup failed")?
            .find_map(|addr| TcpStream::connect_timeout(&addr, timeout).ok())
            .ok_or("connection failed")?;
        tcp.set_read_timeout(Some(timeout))
            .map_err(|_| "timeout setup failed")?;
        tcp.set_write_timeout(Some(timeout))
            .map_err(|_| "timeout setup failed")?;
        let plain_peer = if tls { None } else { tcp.peer_addr().ok() };
        let poll = Some(Duration::from_millis(100));
        let socket: Box<dyn Transport + Send> = if tls {
            let stream = TlsConnector::new()
                .map_err(|_| "TLS initialization failed")?
                .connect(host, tcp)
                .map_err(|_| "TLS connection failed")?;
            stream
                .get_ref()
                .set_read_timeout(poll)
                .map_err(|_| "timeout setup failed")?;
            Box::new(stream)
        } else {
            tcp.set_read_timeout(poll)
                .map_err(|_| "timeout setup failed")?;
            Box::new(tcp)
        };
        let mut conn = Self {
            plain_peer,
            voice: None,
            user_id: 0,
            channel: 0,
            opus_channels: Default::default(),
            socket,
            buffer: Vec::new(),
            last_ping: Instant::now(),
            interval: Duration::from_secs(20),
        };
        let start = Instant::now();
        while start.elapsed() < timeout {
            let hello = conn.poll()?;
            if hello.is_null() {
                continue;
            }
            if hello["event"] != "teamtalk" {
                return Err("unexpected server greeting");
            }
            conn.user_id = hello["fields"]["userid"]
                .as_str()
                .and_then(|s| s.parse().ok())
                .ok_or("missing user ID")?;
            let secs = hello["fields"]["usertimeout"]
                .as_str()
                .and_then(|s| s.parse::<u64>().ok())
                .unwrap_or(60);
            conn.interval = Duration::from_secs((secs / 2).clamp(1, 30));

            return Ok((conn, hello));
        }
        Err("server greeting timed out")
    }

    fn poll(&mut self) -> Result<Value> {
        if self.last_ping.elapsed() >= self.interval {
            self.socket
                .write_all(b"ping\r\n")
                .map_err(|_| "keepalive failed")?;
            self.last_ping = Instant::now();
        }
        if !self.buffer.contains(&b'\n') {
            let mut chunk = [0u8; 8192];
            match self.socket.read(&mut chunk) {
                Ok(0) => return Err("server closed connection"),
                Ok(n) => self.buffer.extend_from_slice(&chunk[..n]),
                Err(e)
                    if matches!(
                        e.kind(),
                        io::ErrorKind::WouldBlock | io::ErrorKind::TimedOut
                    ) =>
                {
                    return Ok(Value::Null)
                }
                Err(_) => return Err("receive failed"),
            }
        }
        let Some(end) = self.buffer.iter().position(|&b| b == b'\n') else {
            return if self.buffer.len() > LIMIT {
                Err("frame too long")
            } else {
                Ok(Value::Null)
            };
        };
        if end > LIMIT {
            return Err("frame too long");
        }
        let bytes: Vec<_> = self.buffer.drain(..=end).collect();
        let event = parse(
            std::str::from_utf8(&bytes)
                .map_err(|_| "invalid UTF-8")?
                .trim_end_matches(['\r', '\n']),
        )?;
        let fields = &event["fields"];
        let cid = fields["chanid"]
            .as_str()
            .and_then(|v| v.parse::<u16>().ok())
            .unwrap_or(0);
        match event["event"].as_str() {
            Some("addchannel" | "updatechannel") if fields.get("audiocodec").is_some() => {
                if fields["audiocodec"] == "[3,48000,1,2048,10,1,0,32000,1,0,1920,1]" {
                    self.opus_channels.insert(cid);
                } else {
                    self.opus_channels.remove(&cid);
                }
            }
            Some("removechannel") => {
                self.opus_channels.remove(&cid);
            }
            Some("joined") => self.channel = cid,
            Some("left" | "kicked" | "logout") => self.channel = 0,
            _ => {}
        }
        Ok(event)
    }

    fn audio(&mut self, req: &Value) -> Result<Value> {
        if req["op"] == "open_voice" {
            let mut peer = self.plain_peer.ok_or("encrypted voice unsupported")?;
            let port = req["port"]
                .as_u64()
                .and_then(|p| u16::try_from(p).ok())
                .ok_or("invalid port")?;
            peer.set_port(port);
            self.voice = Some(voice::Voice::open(peer, self.user_id)?);
            return Ok(Value::Null);
        }
        if !(1..=4095).contains(&self.channel) || !self.opus_channels.contains(&self.channel) {
            return Err("voice requires a joined default Opus channel");
        }
        let voice = self.voice.as_mut().ok_or("voice not open")?;
        if req["op"] == "send_voice" {
            voice.send(self.channel, &req["pcm"])
        } else {
            voice.receive(self.channel)
        }
    }
}

#[derive(Default)]
pub struct Session(Option<Connection>);
impl Session {
    fn handle(&mut self, req: Value) -> Result<Value> {
        match req["op"].as_str() {
            Some("connect") if self.0.is_none() => {
                let (conn, hello) = Connection::connect(&req)?;
                self.0 = Some(conn);
                Ok(hello)
            }
            Some("open_voice" | "send_voice" | "receive_voice") => {
                self.0.as_mut().ok_or("not connected")?.audio(&req)
            }
            Some("transfer") => {
                let peer = self
                    .0
                    .as_ref()
                    .and_then(|c| c.plain_peer)
                    .ok_or("requires a plaintext test session")?;
                files::transfer(peer, &req)
            }
            Some("poll") => self.0.as_mut().ok_or("not connected")?.poll(),
            Some("send") => {
                let line = command(
                    req["command"].as_str().ok_or("missing command")?,
                    req["fields"].as_object().ok_or("missing fields")?,
                )?;
                self.0
                    .as_mut()
                    .ok_or("not connected")?
                    .socket
                    .write_all(line.as_bytes())
                    .map_err(|_| "send failed")?;
                Ok(Value::Null)
            }
            _ => Err("invalid operation or session state"),
        }
    }
}

#[no_mangle]
pub extern "C" fn ct_new() -> *mut Session {
    Box::into_raw(Box::new(Session::default()))
}

/// # Safety
/// session must be a live, exclusively held ct_new handle. Input is a NUL-terminated
/// UTF-8 JSON object. Free the returned string exactly once with ct_free.
#[no_mangle]
pub unsafe extern "C" fn ct_request(session: *mut Session, input: *const c_char) -> *mut c_char {
    if session.is_null() || input.is_null() {
        return std::ptr::null_mut();
    }
    let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
        let req = serde_json::from_slice(CStr::from_ptr(input).to_bytes())
            .map_err(|_| "invalid request")?;
        (*session).handle(req)
    }))
    .unwrap_or_else(|_| {
        (*session).0 = None;
        Err("internal error")
    });
    let response = match result {
        Ok(value) => json!({"result":value}),
        Err(error) => json!({"error":error}),
    };
    CString::new(response.to_string()).unwrap().into_raw()
}

/// # Safety
/// Only pass a live pointer returned by ct_request, once.
#[no_mangle]
pub unsafe extern "C" fn ct_free(s: *mut c_char) {
    if !s.is_null() {
        drop(CString::from_raw(s));
    }
}

/// # Safety
/// Only pass an exclusively held live handle returned by ct_new, once.
#[no_mangle]
pub unsafe extern "C" fn ct_close(s: *mut Session) {
    if !s.is_null() {
        drop(Box::from_raw(s));
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn quoted_text_round_trip() {
        let args = json!({"content":"hello \"Sam\" \\ café\r\nnext","chanid":1});
        let line = command("message", args.as_object().unwrap()).unwrap();
        assert_eq!(line.lines().count(), 1);
        assert_eq!(
            parse(line.trim_end()).unwrap()["fields"]["content"],
            args["content"]
        );
    }
    #[test]
    fn malformed_commands_and_frames() {
        assert!(command("bad\ncommand", &Map::new()).is_err());
        assert!(parse("message content=\"unfinished").is_err());
        assert!(parse("joined chanid=1").is_ok());
    }
}
