//! Xiph Speex operates on native-rate 20 ms frames. The GUI uses 48 kHz mono.
use super::Result;
use speex_sys as ffi;
use speexdsp_resampler::State;
use std::ffi::c_void;

#[derive(Clone, Copy, PartialEq)]
pub struct Settings {
    pub band: i32,
    pub quality: i32,
    pub frames: usize,
    pub vbr: Option<(i32, i32, i32)>,
}

pub struct Codec {
    state: *mut c_void,
    bits: ffi::SpeexBits,
    encoding: bool,
    samples: usize,
    resampler: State,
}

impl Codec {
    pub fn new(settings: Settings, encoding: bool) -> Result<Self> {
        let rate = 8000usize << settings.band;
        let (src, dst) = if encoding {
            (48000, rate)
        } else {
            (rate, 48000)
        };
        let resampler = State::new(1, src, dst, 5).map_err(|_| "Speex resampler failed")?;
        // SAFETY: the validated band selects a built-in static mode. We own
        // the returned state and bit storage until Drop, with no shared calls.
        unsafe {
            let mode = ffi::speex_lib_get_mode(settings.band);
            if mode.is_null() {
                return Err("unknown Speex mode");
            }
            let state = if encoding {
                ffi::speex_encoder_init(mode)
            } else {
                ffi::speex_decoder_init(mode)
            };
            if state.is_null() {
                return Err("Speex initialization failed");
            }
            let mut bits = std::mem::zeroed();
            ffi::speex_bits_init(&mut bits);
            let mut codec = Self {
                state,
                bits,
                encoding,
                samples: rate / 50,
                resampler,
            };
            let mut size = 0i32;
            let ptr = std::ptr::addr_of_mut!(size).cast();
            let rc = if encoding {
                ffi::speex_encoder_ctl(state, ffi::SPEEX_GET_FRAME_SIZE, ptr)
            } else {
                ffi::speex_decoder_ctl(state, ffi::SPEEX_GET_FRAME_SIZE, ptr)
            };
            if rc != 0 || size as usize != codec.samples {
                return Err("unexpected Speex frame size");
            }
            if encoding {
                codec.set(ffi::SPEEX_SET_QUALITY, settings.quality)?;
                if let Some((bitrate, max, dtx)) = settings.vbr {
                    codec.set(ffi::SPEEX_SET_VBR, 1)?;
                    let mut q = settings.quality as f32;
                    if ffi::speex_encoder_ctl(
                        state,
                        ffi::SPEEX_SET_VBR_QUALITY,
                        std::ptr::addr_of_mut!(q).cast(),
                    ) != 0
                    {
                        return Err("invalid Speex VBR quality");
                    }
                    if bitrate > 0 {
                        codec.set(ffi::SPEEX_SET_ABR, bitrate)?;
                    }
                    if max > 0 {
                        codec.set(ffi::SPEEX_SET_VBR_MAX_BITRATE, max)?;
                    }
                    codec.set(ffi::SPEEX_SET_DTX, dtx)?;
                }
            }
            Ok(codec)
        }
    }

    fn set(&mut self, key: i32, mut value: i32) -> Result<()> {
        // SAFETY: private callers only pass integer encoder controls.
        if unsafe { ffi::speex_encoder_ctl(self.state, key, std::ptr::addr_of_mut!(value).cast()) }
            != 0
        {
            return Err("invalid Speex setting");
        }
        Ok(())
    }

    fn convert(&mut self, input: &[i16], output: &mut [i16]) -> Result<()> {
        let src: Vec<f32> = input.iter().map(|&x| x as f32).collect();
        let mut dst = vec![0.; output.len()];
        let counts = self
            .resampler
            .process_float(0, &src, &mut dst)
            .map_err(|_| "Speex resampling failed")?;
        if counts != (src.len(), dst.len()) {
            return Err("incomplete Speex block");
        }
        for (sample, value) in output.iter_mut().zip(dst) {
            *sample = value as i16;
        }
        Ok(())
    }

    pub fn encode(&mut self, input: &[i16], output: &mut [u8]) -> Result<usize> {
        if !self.encoding || !input.len().is_multiple_of(960) {
            return Err("invalid Speex input");
        }
        let mut frame = vec![0i16; self.samples];
        // SAFETY: each buffer matches the queried frame size. The bit writer
        // is reset per packet and the destination has a checked capacity.
        unsafe {
            ffi::speex_bits_reset(&mut self.bits);
            for chunk in input.as_chunks::<960>().0 {
                self.convert(chunk, &mut frame)?;
                if ffi::speex_encode_int(self.state, frame.as_mut_ptr(), &mut self.bits) < 0 {
                    return Err("Speex encode failed");
                }
            }
            let size = ffi::speex_bits_nbytes(&mut self.bits);
            if size <= 0 || size as usize > output.len() {
                return Err("invalid Speex packet size");
            }
            if ffi::speex_bits_write(&mut self.bits, output.as_mut_ptr().cast(), size) != size {
                return Err("Speex packet write failed");
            }
            Ok(size as usize)
        }
    }

    pub fn decode(&mut self, input: &[u8], output: &mut [i16]) -> Result<()> {
        if self.encoding
            || input.is_empty()
            || input.len() > 1200
            || !output.len().is_multiple_of(960)
        {
            return Err("invalid Speex packet");
        }
        let mut frame = vec![0i16; self.samples];
        // SAFETY: read_from copies exactly the bounded datagram payload.
        // Each decoder call writes one native-rate frame into owned storage.
        unsafe {
            ffi::speex_bits_read_from(&mut self.bits, input.as_ptr().cast(), input.len() as i32);
            for chunk in output.as_chunks_mut::<960>().0 {
                if ffi::speex_decode_int(self.state, &mut self.bits, frame.as_mut_ptr()) != 0 {
                    return Err("invalid Speex frame");
                }
                self.convert(&frame, chunk)?;
            }
        }
        Ok(())
    }
}

impl Drop for Codec {
    fn drop(&mut self) {
        // SAFETY: construction guarantees exclusive ownership and the matching mode.
        unsafe {
            ffi::speex_bits_destroy(&mut self.bits);
            if self.encoding {
                ffi::speex_encoder_destroy(self.state);
            } else {
                ffi::speex_decoder_destroy(self.state);
            }
        }
    }
}
