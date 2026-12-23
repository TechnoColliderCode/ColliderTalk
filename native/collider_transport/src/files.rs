//! Secondary file connection. All paths originate at the local caller.
//! Use a bounded worker so file I/O never blocks the voice loop.
use super::{command, parse, Result, Transport};
use native_tls::TlsConnector;
use serde_json::{json, Value};
use std::fs::File;
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{Shutdown, SocketAddr, TcpStream};
use std::path::Path;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::Mutex;
use std::time::Duration;

#[derive(Default)]
pub struct Progress {
    stopped: AtomicBool,
    pub bytes: AtomicU64,
    socket: Mutex<Option<TcpStream>>,
}

impl Progress {
    pub fn cancel(&self) {
        self.stopped.store(true, Ordering::Release);
        if let Ok(guard) = self.socket.lock() {
            if let Some(socket) = guard.as_ref() {
                let _ = socket.shutdown(Shutdown::Both);
            }
        }
    }

    pub fn check(&self) -> Result<()> {
        if self.stopped.load(Ordering::Acquire) {
            return Err("transfer cancelled");
        }
        Ok(())
    }
}

fn frame(socket: &mut BufReader<Box<dyn Transport>>) -> Result<Value> {
    let mut line = String::new();
    socket
        .take(65536)
        .read_line(&mut line)
        .map_err(|_| "file response failed")?;
    if !line.ends_with('\n') {
        return Err("incomplete file response");
    }
    parse(line.trim_end())
}

pub fn transfer(
    peer: SocketAddr,
    tls: Option<&(String, TlsConnector)>,
    req: &Value,
    progress: &Progress,
) -> Result<Value> {
    let path = req["path"].as_str().ok_or("missing local path")?;
    let size = req["size"]
        .as_u64()
        .filter(|&s| (1..=i64::MAX as u64).contains(&s))
        .ok_or("invalid file size")?;
    let upload = req["upload"].as_bool().ok_or("missing direction")?;
    let id = req["id"].as_u64().ok_or("missing transfer id")?;
    let key = req["key"].as_str().ok_or("missing transfer key")?;
    let fields = json!({"transferid":id,"filetxkey":key});
    let line = command(
        if upload { "sendfile" } else { "recvfile" },
        fields.as_object().unwrap(),
    )?;
    let timeout = Duration::from_secs(5);
    progress.check()?;
    let tcp = TcpStream::connect_timeout(&peer, timeout).map_err(|_| "file connection failed")?;
    *progress
        .socket
        .lock()
        .map_err(|_| "file socket unavailable")? =
        Some(tcp.try_clone().map_err(|_| "cannot track file socket")?);
    progress.check()?;
    tcp.set_read_timeout(Some(timeout))
        .map_err(|_| "file timeout failed")?;
    tcp.set_write_timeout(Some(timeout))
        .map_err(|_| "file timeout failed")?;
    let stream: Box<dyn Transport> = match tls {
        Some((host, connector)) => Box::new(
            connector
                .connect(host, tcp)
                .map_err(|_| "file TLS connection failed")?,
        ),
        None => Box::new(tcp),
    };
    let mut socket = BufReader::new(stream);
    if frame(&mut socket)?["event"] != "teamtalk" {
        return Err("missing file greeting");
    }
    progress.check()?;
    socket
        .get_mut()
        .write_all(line.as_bytes())
        .map_err(|_| "transfer request failed")?;
    let ack = frame(&mut socket)?;
    if ack["fields"]["filesize"]
        .as_str()
        .and_then(|s| s.parse::<u64>().ok())
        != Some(size)
    {
        return Err("unexpected transfer size");
    }
    if upload {
        if ack["event"] != "filedeliver" {
            return Err("upload refused");
        }
        let mut file = File::open(path)
            .map_err(|_| "cannot open source")?
            .take(size);
        let mut block = [0; 16384];
        while file.limit() > 0 {
            progress.check()?;
            let n = file.read(&mut block).map_err(|_| "upload read failed")?;
            if n == 0 {
                return Err("upload truncated");
            }
            socket
                .get_mut()
                .write_all(&block[..n])
                .map_err(|_| "upload failed")?;
            progress.bytes.store(size - file.limit(), Ordering::Relaxed);
        }
        if frame(&mut socket)?["event"] != "filecompleted" {
            return Err("upload incomplete");
        }
    } else {
        if ack["event"] != "fileready" {
            return Err("download refused");
        }
        let dest = Path::new(path);
        if dest.exists() {
            return Err("destination already exists");
        }
        let mut tmp = tempfile::Builder::new()
            .prefix(".collidertalk-")
            .tempfile_in(dest.parent().ok_or("invalid destination")?)
            .map_err(|_| "cannot create temporary file")?;
        socket
            .get_mut()
            .write_all(b"filedeliver\r\n")
            .map_err(|_| "download request failed")?;
        let mut block = [0; 65536];
        let mut completed = 0u64;
        while completed < size {
            progress.check()?;
            let n = (size - completed).min(block.len() as u64) as usize;
            socket
                .read_exact(&mut block[..n])
                .map_err(|_| "download incomplete")?;
            tmp.write_all(&block[..n])
                .map_err(|_| "cannot write download")?;
            completed += n as u64;
            progress.bytes.store(completed, Ordering::Relaxed);
        }
        tmp.as_file()
            .sync_all()
            .map_err(|_| "cannot finish download")?;
        progress.check()?;
        tmp.persist_noclobber(dest)
            .map_err(|_| "cannot save download without overwriting")?;
    }
    Ok(json!(size))
}
