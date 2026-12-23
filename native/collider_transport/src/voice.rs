//! Unencrypted TeamTalk 5.14 voice for the default mono Opus room profile.
//! Frame sizes and field layout were observed on a private loopback server.
use super::Result;
use opus::{Application, Bitrate, Channels, Decoder, Encoder};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::net::{SocketAddr, UdpSocket};
use std::time::{Duration, Instant};

const SAMPLES: usize = 1920;
const RATE: u32 = 48000;

pub struct Voice {
    socket: UdpSocket,
    uid: u16,
    clock: Instant,
    sequence: u16,
    encoder: Encoder,
    decoders: HashMap<u16, (u8, Decoder)>,
}

fn header(kind: u8, uid: u16, channel: u16, timestamp: u32) -> Vec<u8> {
    let mut bytes = Vec::with_capacity(1280);
    let route = u32::from(kind) | u32::from(uid) << 8 | u32::from(channel) << 20;
    bytes.extend(route.to_le_bytes());
    bytes.extend(timestamp.to_le_bytes());
    bytes
}

impl Voice {
    pub fn open(peer: SocketAddr, uid: u16) -> Result<Self> {
        if !(1..=4095).contains(&uid) || peer.port() == 0 {
            return Err("invalid UDP parameters");
        }
        let socket = UdpSocket::bind(if peer.is_ipv4() {
            "0.0.0.0:0"
        } else {
            "[::]:0"
        })
        .map_err(|_| "UDP bind failed")?;
        socket.connect(peer).map_err(|_| "UDP connect failed")?;
        socket
            .set_read_timeout(Some(Duration::from_secs(2)))
            .map_err(|_| "UDP timeout setup failed")?;
        let mut hello = header(1, uid, 0, 0);
        hello.extend([1, 16, 1]);
        socket.send(&hello).map_err(|_| "UDP greeting failed")?;
        let mut reply = [0; 64];
        let n = socket
            .recv(&mut reply)
            .map_err(|_| "UDP greeting timed out")?;
        hello[1..4].fill(0);
        if reply[..n] != hello {
            return Err("unexpected UDP response");
        }
        socket
            .set_nonblocking(true)
            .map_err(|_| "UDP setup failed")?;
        let mut encoder = Encoder::new(RATE, Channels::Mono, Application::Voip)
            .map_err(|_| "Opus unavailable")?;
        encoder
            .set_bitrate(Bitrate::Bits(32000))
            .map_err(|_| "Opus bitrate failed")?;
        encoder
            .set_inband_fec(true)
            .map_err(|_| "Opus FEC failed")?;
        Ok(Self {
            socket,
            uid,
            clock: Instant::now(),
            sequence: 0,
            encoder,
            decoders: HashMap::new(),
        })
    }

    pub fn send(&mut self, channel: u16, samples: &Value) -> Result<Value> {
        let pcm = samples
            .as_array()
            .filter(|v| v.len() == SAMPLES)
            .ok_or("expected 1920 mono samples")?;
        let mut input = [0i16; SAMPLES];
        for (out, sample) in input.iter_mut().zip(pcm) {
            *out = sample
                .as_i64()
                .and_then(|v| i16::try_from(v).ok())
                .ok_or("invalid PCM16 sample")?;
        }
        let mut compressed = [0; 1200];
        let size = self
            .encoder
            .encode(&input, &mut compressed)
            .map_err(|_| "Opus encoding failed")?;
        let mut packet = header(
            3,
            self.uid,
            channel,
            self.clock.elapsed().as_millis() as u32,
        );
        packet.extend((0x4000 | size as u16).to_le_bytes());
        packet.extend_from_slice(&compressed[..size]);
        packet.extend([3, 16, 1]);
        packet.extend(self.sequence.to_le_bytes());
        self.socket.send(&packet).map_err(|_| "voice send failed")?;
        self.sequence = self.sequence.wrapping_add(1);
        Ok(Value::Null)
    }

    pub fn receive(&mut self, channel: u16) -> Result<Value> {
        let mut packet = [0u8; 2048];
        let n = match self.socket.recv(&mut packet) {
            Ok(n) => n,
            Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => return Ok(Value::Null),
            Err(_) => return Err("UDP receive failed"),
        };
        if n < 16 || packet[0] != 3 {
            return Ok(Value::Null);
        }
        let route = u32::from_le_bytes(packet[0..4].try_into().unwrap());
        let uid = ((route >> 8) & 4095) as u16;
        if route >> 20 != u32::from(channel) || uid == 0 {
            return Ok(Value::Null);
        }
        let field = u16::from_le_bytes([packet[8], packet[9]]);
        let len = usize::from(field & 4095);
        if field >> 12 != 4 || len + 15 != n || packet[n - 5..n - 3] != [3, 16] {
            return Ok(Value::Null);
        }
        let stream = packet[n - 3];
        let sequence = u16::from_le_bytes([packet[n - 2], packet[n - 1]]);
        if self.decoders.get(&uid).map(|v| v.0) != Some(stream) {
            let decoder = Decoder::new(RATE, Channels::Mono).map_err(|_| "Opus unavailable")?;
            self.decoders.insert(uid, (stream, decoder));
        }
        let decoder = &mut self.decoders.get_mut(&uid).unwrap().1;
        let mut pcm = [0i16; SAMPLES];
        let count = decoder
            .decode(&packet[10..10 + len], &mut pcm, false)
            .map_err(|_| "invalid Opus packet")?;
        Ok(json!({"user_id":uid,"sequence":sequence,"pcm":&pcm[..count]}))
    }
}
