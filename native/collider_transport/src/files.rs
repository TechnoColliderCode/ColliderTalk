//! Secondary file connection. All paths originate at the local caller.
//! Use a bounded worker so file I/O never blocks the voice loop.
use super::{command, parse, Result, Transport};
use native_tls::TlsConnector;
use serde_json::{json, Value};
use std::fs::{File, OpenOptions};
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;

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
    tls_host: Option<&str>,
    req: &Value,
    cancelled: &AtomicBool,
) -> Result<Value> {
    let path = req["path"].as_str().ok_or("missing local path")?;
    let size = req["size"]
        .as_u64()
        .filter(|&s| s <= 8 * 1024 * 1024)
        .ok_or("file exceeds test limit")?;
    let upload = req["upload"].as_bool().ok_or("missing direction")?;
    let id = req["id"].as_u64().ok_or("missing transfer id")?;
    let key = req["key"].as_str().ok_or("missing transfer key")?;
    let fields = json!({"transferid":id,"filetxkey":key});
    let line = command(
        if upload { "sendfile" } else { "recvfile" },
        fields.as_object().unwrap(),
    )?;
    let timeout = Duration::from_secs(5);
    let tcp = TcpStream::connect_timeout(&peer, timeout).map_err(|_| "file connection failed")?;
    tcp.set_read_timeout(Some(timeout))
        .map_err(|_| "file timeout failed")?;
    tcp.set_write_timeout(Some(timeout))
        .map_err(|_| "file timeout failed")?;
    let stream: Box<dyn Transport> = match tls_host {
        Some(host) => Box::new(
            TlsConnector::new()
                .map_err(|_| "file TLS initialization failed")?
                .connect(host, tcp)
                .map_err(|_| "file TLS connection failed")?,
        ),
        None => Box::new(tcp),
    };
    let mut socket = BufReader::new(stream);
    if frame(&mut socket)?["event"] != "teamtalk" {
        return Err("missing file greeting");
    }
    if cancelled.load(Ordering::Acquire) {
        return Err("transfer cancelled");
    }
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
            if cancelled.load(Ordering::Acquire) {
                return Err("transfer cancelled");
            }
            let n = file.read(&mut block).map_err(|_| "upload read failed")?;
            if n == 0 {
                return Err("upload truncated");
            }
            socket
                .get_mut()
                .write_all(&block[..n])
                .map_err(|_| "upload failed")?;
        }
        if frame(&mut socket)?["event"] != "filecompleted" {
            return Err("upload incomplete");
        }
    } else {
        if ack["event"] != "fileready" {
            return Err("download refused");
        }
        let mut data = vec![0; size as usize];
        socket
            .get_mut()
            .write_all(b"filedeliver\r\n")
            .map_err(|_| "download request failed")?;
        socket
            .read_exact(&mut data)
            .map_err(|_| "download incomplete")?;
        if cancelled.load(Ordering::Acquire) {
            return Err("transfer cancelled");
        }
        let mut file = OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(path)
            .map_err(|_| "cannot create destination")?;
        file.write_all(&data).map_err(|_| "cannot write file")?;
    }
    Ok(json!(size))
}
