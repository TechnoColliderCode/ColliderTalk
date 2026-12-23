//! TeamTalk legacy media envelope. The channel secret is supplied over verified TLS.
//! The legacy checksum is not an authentication tag.
use super::Result;
use aes::cipher::{block_padding::Pkcs7, BlockDecryptMut, BlockEncryptMut, KeyIvInit};
use aes::Aes256;
use zeroize::Zeroizing;

pub type Key = Zeroizing<[u8; 32]>;

pub fn parse(value: serde_json::Value) -> Option<Key> {
    let serde_json::Value::String(s) = value else {
        return None;
    };
    let text = Zeroizing::new(s);
    if text.len() != 64 || !text.bytes().all(|b| b.is_ascii_hexdigit()) {
        return None;
    }
    let mut key = Zeroizing::new([0; 32]);
    for (i, b) in key.iter_mut().enumerate() {
        *b = u8::from_str_radix(&text[i * 2..i * 2 + 2], 16).ok()?;
    }
    key.iter().any(|b| *b != 0).then_some(key)
}

pub fn wrap(packet: &[u8], key: &Key) -> Result<Vec<u8>> {
    if !(9..=1500).contains(&packet.len())
        || !matches!(packet[0], 3 | 5 | 7 | 9 | 11 | 13 | 15 | 17 | 147 | 149)
    {
        return Err("invalid media packet");
    }
    let header = if packet[0] & 128 != 0 { 10 } else { 8 };
    if packet.len() <= header {
        return Err("missing media payload");
    }
    let mut body = Zeroizing::new(packet[header..].to_vec());
    let check = crc32fast::hash(&body) as u16;
    body.extend(check.to_le_bytes());
    let encrypted = cbc::Encryptor::<Aes256>::new((&**key).into(), &Default::default())
        .encrypt_padded_vec_mut::<Pkcs7>(&body);
    let mut out = packet[..header].to_vec();
    out[0] += 1;
    out.extend((0x1000 | encrypted.len() as u16).to_le_bytes());
    out.extend(encrypted);
    Ok(out)
}

pub fn unwrap(packet: &[u8], key: &Key) -> Option<Vec<u8>> {
    let header = if packet.first()? & 128 != 0 { 10 } else { 8 };
    let offset = header + 2;
    if !(offset + 16..=1536).contains(&packet.len())
        || !matches!(packet[0], 4 | 6 | 8 | 10 | 12 | 14 | 16 | 18 | 148 | 150)
        || u16::from_le_bytes([packet[header], packet[header + 1]])
            != (0x1000 | (packet.len() - offset) as u16)
    {
        return None;
    }
    let plain = Zeroizing::new(
        cbc::Decryptor::<Aes256>::new((&**key).into(), &Default::default())
            .decrypt_padded_vec_mut::<Pkcs7>(&packet[offset..])
            .ok()?,
    );
    let (payload, check) = plain.split_at(plain.len().checked_sub(2)?);
    if check != (crc32fast::hash(payload) as u16).to_le_bytes() {
        return None;
    }
    let mut out = packet[..header].to_vec();
    out[0] -= 1;
    out.extend(payload);
    Some(out)
}
