//! Unencrypted TeamTalk 5.14 voice for single-frame Opus rooms.
//! Frame sizes and field layout were observed on a private loopback server.
use super::Result;
use opus::{Application, Bandwidth, Bitrate, Channels, Decoder, Encoder};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::net::{SocketAddr, UdpSocket};
use std::time::{Duration, Instant};

const RATE: u32 = 48000;

#[derive(Clone, Copy, PartialEq)]
pub struct Profile([i32; 12]);

impl Profile {
    pub fn parse(value: &Value) -> Option<Self> {
        let fields: [i32; 12] = serde_json::from_str(value.as_str()?).ok()?;
        match fields {
            [3, rate @ (8000 | 12000 | 16000 | 24000 | 48000), 1 | 2, 2048 | 2049, 0..=10, 0..=1, 0..=1, 6000..=510000, 0..=1, 0..=1, frame, 1]
                if [10, 20, 40, 60].iter().any(|ms| frame == rate / 1000 * ms) =>
            {
                Some(Self(fields))
            }
            _ => None,
        }
    }

    // Opus packet duration is independent of the local PCM rate.
    pub fn samples(self) -> usize {
        (self.0[10] * RATE as i32 / self.0[1]) as usize
    }

    fn channels(self) -> Channels {
        if self.0[2] == 2 {
            Channels::Stereo
        } else {
            Channels::Mono
        }
    }

    fn encoder(self) -> opus::Result<Encoder> {
        let p = self.0;
        let app = if p[3] == 2048 {
            Application::Voip
        } else {
            Application::Audio
        };
        let mut encoder = Encoder::new(RATE, self.channels(), app)?;
        encoder.set_max_bandwidth(match p[1] {
            8000 => Bandwidth::Narrowband,
            12000 => Bandwidth::Mediumband,
            16000 => Bandwidth::Wideband,
            24000 => Bandwidth::Superwideband,
            _ => Bandwidth::Fullband,
        })?;
        encoder.set_complexity(p[4])?;
        encoder.set_inband_fec(p[5] == 1)?;
        encoder.set_dtx(p[6] == 1)?;
        // Cap the bitrate to fit one datagram even for long frames.
        let limit = 1200 * 8 * RATE as i32 / self.samples() as i32;
        encoder.set_bitrate(Bitrate::Bits(p[7].min(limit)))?;
        encoder.set_vbr(p[8] == 1)?;
        encoder.set_vbr_constraint(p[9] == 1)?;
        Ok(encoder)
    }
}

pub struct Voice {
    socket: UdpSocket,
    uid: u16,
    clock: Instant,
    sequence: u16,
    encoder: Option<(Profile, Encoder)>,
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
        Ok(Self {
            socket,
            uid,
            clock: Instant::now(),
            sequence: 0,
            encoder: None,
            decoders: HashMap::new(),
        })
    }

    pub fn reset(&mut self) {
        self.decoders.clear();
        self.encoder = None;
    }

    pub fn send(&mut self, channel: u16, profile: Profile, samples: &Value) -> Result<Value> {
        let pcm = samples
            .as_array()
            .filter(|v| v.len() == profile.samples())
            .ok_or("incorrect mono PCM length")?;
        let mut input = vec![0i16; profile.samples()];
        for (out, sample) in input.iter_mut().zip(pcm) {
            *out = sample
                .as_i64()
                .and_then(|v| i16::try_from(v).ok())
                .ok_or("invalid PCM16 sample")?;
        }
        if profile.channels() == Channels::Stereo {
            input = input.into_iter().flat_map(|x| [x, x]).collect();
        }
        let mut compressed = [0; 1200];
        if self.encoder.as_ref().map(|e| e.0) != Some(profile) {
            self.encoder = Some((
                profile,
                profile.encoder().map_err(|_| "invalid Opus settings")?,
            ));
        }
        let size = self
            .encoder
            .as_mut()
            .ok_or("Opus unavailable")?
            .1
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

    pub fn receive(&mut self, channel: u16, profile: Profile) -> Result<Value> {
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
            let decoder = Decoder::new(RATE, profile.channels()).map_err(|_| "Opus unavailable")?;
            self.decoders.insert(uid, (stream, decoder));
        }
        let decoder = &mut self.decoders.get_mut(&uid).unwrap().1;
        let mut pcm = vec![0i16; profile.samples() * profile.0[2] as usize];
        // A malformed datagram must not disable the entire call.
        if len == 0
            || decoder.decode(&packet[10..10 + len], &mut pcm, false).ok()
                != Some(profile.samples())
        {
            return Ok(Value::Null);
        }
        let count = pcm.len();
        Ok(json!({"user_id":uid,"sequence":sequence,"pcm":&pcm[..count]}))
    }
}
