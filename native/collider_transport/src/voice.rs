//! TeamTalk 5.14 voice for Opus and Speex rooms.
//! Frame sizes and field layout were observed on a private loopback server.
use super::{media_crypto, speex, Result};
use opus::{Application, Bandwidth, Bitrate, Channels, Decoder, Encoder};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::net::{SocketAddr, UdpSocket};
use std::time::{Duration, Instant};

const RATE: u32 = 48000;

#[derive(Clone, Copy, PartialEq)]
pub enum Profile {
    Opus([i32; 12]),
    Speex(speex::Settings),
}

impl Profile {
    pub fn parse(value: &Value) -> Option<Self> {
        let fields: Vec<i32> = serde_json::from_str(value.as_str()?).ok()?;
        match fields.as_slice() {
            [3, rate @ (8000 | 12000 | 16000 | 24000 | 48000), 1 | 2, 2048 | 2049, 0..=10, 0..=1, 0..=1, 6000..=510000, 0..=1, 0..=1, frame, count @ 1..=12]
                if [10, 20, 40, 60].iter().any(|ms| {
                    *frame == rate / 1000 * ms
                        && matches!(ms * count, 10 | 20 | 40 | 60 | 80 | 100 | 120)
                }) =>
            {
                Some(Self::Opus(fields.try_into().ok()?))
            }
            &[1, band @ 0..=2, quality @ 0..=10, n @ 1..=6, 0..=1] => {
                Some(Self::Speex(speex::Settings {
                    band,
                    quality,
                    frames: n as usize,
                    vbr: None,
                }))
            }
            &[2, band @ 0..=2, quality @ 0..=10, rate @ 0..=128000, max @ 0..=128000, dtx @ 0..=1, n @ 1..=6, 0..=1] => {
                Some(Self::Speex(speex::Settings {
                    band,
                    quality,
                    frames: n as usize,
                    vbr: Some((rate, max, dtx)),
                }))
            }
            _ => None,
        }
    }

    pub fn samples(self) -> usize {
        match self {
            Self::Opus(p) => (p[10] * RATE as i32 / p[1] * p[11]) as usize,
            Self::Speex(s) => 960 * s.frames,
        }
    }

    fn channels(self) -> Channels {
        if matches!(self,Self::Opus(p) if p[2]==2) {
            Channels::Stereo
        } else {
            Channels::Mono
        }
    }

    fn encoder(self) -> Result<VoiceEncoder> {
        match self {
            Self::Speex(s) => Ok(VoiceEncoder::Speex(Box::new(speex::Codec::new(s, true)?))),
            Self::Opus(p) => Ok(VoiceEncoder::Opus(
                self.opus(p).map_err(|_| "invalid Opus settings")?,
                p,
            )),
        }
    }

    fn decoder(self) -> Result<VoiceDecoder> {
        match self {
            Self::Speex(s) => Ok(VoiceDecoder::Speex(Box::new(speex::Codec::new(s, false)?))),
            Self::Opus(_) => Ok(VoiceDecoder::Opus(
                Decoder::new(RATE, self.channels()).map_err(|_| "Opus unavailable")?,
            )),
        }
    }

    fn opus(self, p: [i32; 12]) -> opus::Result<Encoder> {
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

enum VoiceEncoder {
    Opus(Encoder, [i32; 12]),
    Speex(Box<speex::Codec>),
}

impl VoiceEncoder {
    fn encode(&mut self, input: &[i16], output: &mut [u8]) -> Result<usize> {
        match self {
            Self::Speex(codec) => codec.encode(input, output),
            Self::Opus(enc, p) if p[11] == 1 => enc
                .encode(input, output)
                .map_err(|_| "Opus encoding failed"),
            Self::Opus(enc, p) => {
                let count = p[11] as usize;
                // Use the standard Opus packet format, bounded by one UDP payload.
                let mut frames = Vec::with_capacity(count);
                let capacity = (output.len() - 2 * count) / count;
                for chunk in input.chunks_exact(input.len() / count) {
                    frames.push(
                        enc.encode_vec(chunk, capacity)
                            .map_err(|_| "Opus frame failed")?,
                    );
                }
                let refs: Vec<_> = frames.iter().map(Vec::as_slice).collect();
                // A mode change within the block prevents repacketization.
                // In that case let libopus select one mode for the entire duration.
                if let Ok(n) =
                    opus::Repacketizer::new().and_then(|mut rp| rp.combine(&refs, output))
                {
                    return Ok(n);
                }
                *enc = Profile::Opus(*p)
                    .opus(*p)
                    .map_err(|_| "Opus reset failed")?;
                enc.encode(input, output)
                    .map_err(|_| "Opus packet encoding failed")
            }
        }
    }
}

enum VoiceDecoder {
    Opus(Decoder),
    Speex(Box<speex::Codec>),
}

struct StreamDecoder {
    stream: u8,
    last: Option<(u16, Instant)>,
    codec: VoiceDecoder,
}

pub struct Voice {
    socket: UdpSocket,
    uid: u16,
    clock: Instant,
    sequence: [u16; 2],
    encoder: [Option<(Profile, VoiceEncoder)>; 2],
    decoders: HashMap<u16, StreamDecoder>,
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
            sequence: [0; 2],
            encoder: [None, None],
            decoders: HashMap::new(),
        })
    }

    pub fn forget_user(&mut self, uid: u16) {
        self.decoders.remove(&uid);
        self.decoders.remove(&(uid | 4096));
    }

    pub fn reset(&mut self) {
        self.decoders.clear();
        self.encoder = [None, None];
    }

    pub fn send(
        &mut self,
        channel: u16,
        profile: Profile,
        samples: &Value,
        media: bool,
        key: Option<&media_crypto::Key>,
    ) -> Result<Value> {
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
        let slot = usize::from(media);
        let encoder = &mut self.encoder[slot];
        if encoder.as_ref().map(|e| e.0) != Some(profile) {
            *encoder = Some((profile, profile.encoder()?));
        }
        let size = encoder
            .as_mut()
            .ok_or("encoder unavailable")?
            .1
            .encode(&input, &mut compressed)?;
        let mut packet = header(
            if media { 7 } else { 3 },
            self.uid,
            channel,
            self.clock.elapsed().as_millis() as u32,
        );
        packet.extend((0x4000 | size as u16).to_le_bytes());
        packet.extend_from_slice(&compressed[..size]);
        packet.extend([3, 16, 1]);
        packet.extend(self.sequence[slot].to_le_bytes());
        if let Some(key) = key {
            packet = media_crypto::wrap(&packet, key)?;
        }
        self.socket.send(&packet).map_err(|_| "voice send failed")?;
        self.sequence[slot] = self.sequence[slot].wrapping_add(1);
        Ok(Value::Null)
    }

    pub fn media(
        &mut self,
        channel: u16,
        req: &Value,
        key: Option<&media_crypto::Key>,
    ) -> Result<Value> {
        let kind = req["kind"]
            .as_u64()
            .filter(|n| matches!(n, 5 | 9 | 11 | 13 | 15 | 17 | 19 | 21))
            .ok_or("unsupported media kind")? as u8;
        let timestamp = req["timestamp"]
            .as_u64()
            .and_then(|n| u32::try_from(n).ok())
            .ok_or("invalid timestamp")?;
        let fields = req["body"]
            .as_array()
            .filter(|b| (3..=1250).contains(&b.len()))
            .ok_or("invalid packet size")?;
        let mut packet = header(kind, self.uid, channel, timestamp);
        if matches!(kind, 19 | 21) {
            let target = req["recipient"]
                .as_u64()
                .filter(|id| (1..=4095).contains(id))
                .ok_or("invalid desktop recipient")? as u16;
            packet[0] |= 0x80;
            packet.extend(target.to_le_bytes());
        }
        for byte in fields {
            packet.push(
                byte.as_u64()
                    .and_then(|n| u8::try_from(n).ok())
                    .ok_or("invalid media field")?,
            );
        }
        if let Some(key) = key {
            packet = media_crypto::wrap(&packet, key)?;
        }
        self.socket.send(&packet).map_err(|_| "media send failed")?;
        Ok(Value::Null)
    }

    pub fn receive(
        &mut self,
        channel: u16,
        profile: Profile,
        key: Option<&media_crypto::Key>,
    ) -> Result<Value> {
        let mut packet = [0u8; 2048];
        let n = match self.socket.recv(&mut packet) {
            Ok(n) => n,
            Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => return Ok(Value::Null),
            Err(_) => return Err("UDP receive failed"),
        };
        let decoded;
        let packet = if let Some(key) = key {
            let Some(inner) = media_crypto::unwrap(&packet[..n], key) else {
                return Ok(Value::Null);
            };
            decoded = inner;
            decoded.as_slice()
        } else {
            &packet[..n]
        };
        let n = packet.len();
        if n < 11 {
            return Ok(Value::Null);
        }
        let route = u32::from_le_bytes(packet[0..4].try_into().unwrap());
        let uid = ((route >> 8) & 4095) as u16;
        if route >> 20 != u32::from(channel) || (uid == 0 && packet[0] != 13) {
            return Ok(Value::Null);
        }
        if matches!(packet[0], 147 | 149) {
            if n < 14 || u16::from_le_bytes([packet[8], packet[9]]) != self.uid {
                return Ok(Value::Null);
            }
            return Ok(json!({"user_id":uid, "kind":packet[0]&127, "body":&packet[10..]}));
        }
        if matches!(packet[0], 5 | 9 | 11 | 13 | 15 | 17) {
            let time = u32::from_le_bytes(packet[4..8].try_into().unwrap());
            return Ok(
                json!({"user_id":uid,"kind":packet[0],"timestamp":time,"body":&packet[8..]}),
            );
        }
        if n < 16 || !matches!(packet[0], 3 | 7) {
            return Ok(Value::Null);
        }
        let field = u16::from_le_bytes([packet[8], packet[9]]);
        let len = usize::from(field & 4095);
        if field >> 12 != 4 || len + 15 != n || packet[n - 5..n - 3] != [3, 16] {
            return Ok(Value::Null);
        }
        let stream = packet[n - 3];
        let sequence = u16::from_le_bytes([packet[n - 2], packet[n - 1]]);
        let id = if packet[0] == 7 { uid | 4096 } else { uid };
        if self.decoders.get(&id).map(|v| v.stream) != Some(stream) {
            self.decoders.insert(
                id,
                StreamDecoder {
                    stream,
                    last: None,
                    codec: profile.decoder()?,
                },
            );
        }
        let state = self.decoders.get_mut(&id).unwrap();
        // Late or duplicate packets must not advance the stateful decoder.
        if let Some((last, received)) = state.last {
            let delta = sequence.wrapping_sub(last);
            if received.elapsed() < Duration::from_millis(500) && !(1..32768).contains(&delta) {
                return Ok(Value::Null);
            }
        }
        let decoder = &mut state.codec;
        let mut pcm = vec![0i16; profile.samples() * profile.channels() as usize];
        let payload = &packet[10..10 + len];
        let valid = match decoder {
            VoiceDecoder::Opus(d) => {
                len > 0 && d.decode(payload, &mut pcm, false).ok() == Some(profile.samples())
            }
            VoiceDecoder::Speex(d) => d.decode(payload, &mut pcm).is_ok(),
        };
        if !valid {
            return Ok(Value::Null);
        }
        state.last = Some((sequence, Instant::now()));
        let count = pcm.len();
        Ok(
            json!({"user_id":uid,"media":packet[0] == 7,"stream":stream,"sequence":sequence,"pcm":&pcm[..count]}),
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reject_unsupported_intervals_and_modes() {
        for profile in [
            "[0]",
            "[1,3,5,1,0]",
            "[1,0,11,1,0]",
            "[2,1,5,0,0,0,7,0]",
            "[3,48000,2,2049,10,1,0,64000,1,0,960,8]",
            "[3,48000,2,2049,10,1,0,64000,1,0,960,0]",
        ] {
            assert!(Profile::parse(&json!(profile)).is_none());
        }
    }

    #[test]
    fn opus_packet_duration() {
        for count in [2, 3, 4, 5, 6] {
            let profile = Profile::Opus([3, 48000, 1, 2049, 10, 1, 0, 64000, 1, 0, 960, count]);
            let mut encoder = profile.encoder().unwrap();
            let mut output = [0u8; 1200];
            let input = vec![0i16; profile.samples()];
            let n = encoder.encode(&input, &mut output).unwrap();
            assert_eq!(
                opus::packet::get_nb_samples(&output[..n], 48000).unwrap(),
                profile.samples()
            );
        }
    }
}
