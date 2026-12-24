#include <windows.h>
#include <mfapi.h>
#include <mferror.h>
#include <mfidl.h>
#include <mfreadwrite.h>
#include <wrl/client.h>
#include <fcntl.h>
#include <io.h>
#include <cstdio>
#include <filesystem>
#include <stdexcept>
#include <string>
#include <vector>

using Microsoft::WRL::ComPtr;

static void check(HRESULT result) {
    if (FAILED(result)) {
        fprintf(stderr, "Media Foundation error 0x%08lx\n", static_cast<unsigned long>(result));
        throw std::runtime_error("Media Foundation operation failed");
    }
}

struct MediaEnvironment {
    MediaEnvironment() {
        check(CoInitializeEx(nullptr, COINIT_MULTITHREADED));
        HRESULT result = MFStartup(MF_VERSION, MFSTARTUP_FULL);
        if (FAILED(result)) {
            CoUninitialize();
            check(result);
        }
    }
    ~MediaEnvironment() {
        MFShutdown();
        CoUninitialize();
    }
};

static void write_bytes(const void* data, size_t length) {
    if (length && fwrite(data, 1, length, stdout) != length)
        throw std::runtime_error("Could not write decoded sample");
}

static void write_frame(UINT32 kind, UINT32 width, UINT32 height, LONGLONG time,
                        const BYTE* data, UINT32 length) {
    write_bytes(&kind, sizeof(kind));
    write_bytes(&width, sizeof(width));
    write_bytes(&height, sizeof(height));
    write_bytes(&time, sizeof(time));
    write_bytes(&length, sizeof(length));
    write_bytes(data, length);
}

static void wave_header() {
    // Streaming PCM, with unknown RIFF and data lengths until the pipe closes.
    const BYTE header[] = {
        'R','I','F','F', 255,255,255,255, 'W','A','V','E',
        'f','m','t',' ', 16,0,0,0, 1,0, 2,0, 128,187,0,0,
        0,238,2,0, 4,0, 16,0, 'd','a','t','a', 255,255,255,255
    };
    write_bytes(header, sizeof(header));
}

static void configure_audio(IMFSourceReader* reader, DWORD stream, UINT32 channels) {
    ComPtr<IMFMediaType> format;
    check(MFCreateMediaType(&format));
    check(format->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Audio));
    check(format->SetGUID(MF_MT_SUBTYPE, MFAudioFormat_PCM));
    check(format->SetUINT32(MF_MT_AUDIO_BITS_PER_SAMPLE, 16));
    check(format->SetUINT32(MF_MT_AUDIO_SAMPLES_PER_SECOND, 48000));
    check(format->SetUINT32(MF_MT_AUDIO_NUM_CHANNELS, channels));
    check(format->SetUINT32(MF_MT_AUDIO_BLOCK_ALIGNMENT, channels * 2));
    check(format->SetUINT32(MF_MT_AUDIO_AVG_BYTES_PER_SECOND, channels * 96000));
    check(reader->SetCurrentMediaType(stream, nullptr, format.Get()));
    check(reader->GetCurrentMediaType(stream, &format));
    UINT32 rate = 0, bits = 0, actual_channels = 0;
    check(format->GetUINT32(MF_MT_AUDIO_SAMPLES_PER_SECOND, &rate));
    check(format->GetUINT32(MF_MT_AUDIO_BITS_PER_SAMPLE, &bits));
    check(format->GetUINT32(MF_MT_AUDIO_NUM_CHANNELS, &actual_channels));
    if (rate != 48000 || bits != 16 || actual_channels != channels)
        throw std::runtime_error("Unexpected PCM format");
}

static void configure_video(IMFSourceReader* reader, DWORD stream) {
    ComPtr<IMFMediaType> format;
    check(MFCreateMediaType(&format));
    check(format->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Video));
    check(format->SetGUID(MF_MT_SUBTYPE, MFVideoFormat_RGB32));
    check(reader->SetCurrentMediaType(stream, nullptr, format.Get()));
}

static void video_frame(IMFSourceReader* reader, DWORD stream, IMFSample* sample, LONGLONG time) {
    ComPtr<IMFMediaType> format;
    check(reader->GetCurrentMediaType(stream, &format));
    UINT32 width = 0, height = 0;
    check(MFGetAttributeSize(format.Get(), MF_MT_FRAME_SIZE, &width, &height));
    if (!width || !height || width > 4096 || height > 2160)
        throw std::runtime_error("Unsupported video dimensions");
    ComPtr<IMFMediaBuffer> buffer;
    check(sample->ConvertToContiguousBuffer(&buffer));
    std::vector<BYTE> pixels(static_cast<size_t>(width) * height * 4);
    ComPtr<IMF2DBuffer> two_dimensional;
    if (SUCCEEDED(buffer.As(&two_dimensional))) {
        BYTE* row = nullptr;
        LONG stride = 0;
        check(two_dimensional->Lock2D(&row, &stride));
        const auto pitch = stride < 0 ? -static_cast<int64_t>(stride) : stride;
        if (!row || pitch < static_cast<int64_t>(width) * 4) {
            two_dimensional->Unlock2D();
            throw std::runtime_error("Unexpected video stride");
        }
        for (UINT32 y = 0; y < height; ++y)
            memcpy(pixels.data() + static_cast<size_t>(y) * width * 4,
                   row + static_cast<ptrdiff_t>(y) * stride, width * 4);
        check(two_dimensional->Unlock2D());
    } else {
        BYTE* bytes = nullptr;
        DWORD length = 0;
        LONG stride = 0;
        UINT32 stored_stride = 0;
        if (SUCCEEDED(format->GetUINT32(MF_MT_DEFAULT_STRIDE, &stored_stride)))
            stride = static_cast<LONG>(stored_stride);
        else
            check(MFGetStrideForBitmapInfoHeader(MFVideoFormat_RGB32.Data1, width, &stride));
        check(buffer->Lock(&bytes, nullptr, &length));
        const auto pitch = static_cast<size_t>(stride < 0 ? -static_cast<int64_t>(stride) : stride);
        if (pitch < width * 4 || pitch * height > length) {
            buffer->Unlock();
            throw std::runtime_error("Unexpected RGB buffer size");
        }
        for (UINT32 y = 0; y < height; ++y)
            memcpy(pixels.data() + static_cast<size_t>(y) * width * 4,
                   bytes + (stride < 0 ? height - 1 - y : y) * pitch, width * 4);
        check(buffer->Unlock());
    }
    for (size_t i = 3; i < pixels.size(); i += 4)
        pixels[i] = 255;
    write_frame(2, width, height, time, pixels.data(), static_cast<UINT32>(pixels.size()));
}

static void decode(const wchar_t* filename, bool audio, bool video, bool raw_audio,
                   bool probe, bool wave, LONGLONG start) {
    std::filesystem::path path(filename);
    if (!path.is_absolute() || path.root_name().native().size() != 2 ||
        !std::filesystem::is_regular_file(path))
        throw std::runtime_error("Choose a local media file");

    ComPtr<IMFAttributes> settings;
    check(MFCreateAttributes(&settings, 1));
    check(settings->SetUINT32(MF_SOURCE_READER_ENABLE_VIDEO_PROCESSING, TRUE));
    ComPtr<IMFByteStream> file;
    check(MFCreateFile(MF_ACCESSMODE_READ, MF_OPENMODE_FAIL_IF_NOT_EXIST,
                       MF_FILEFLAGS_NONE, path.c_str(), &file));
    ComPtr<IMFSourceReader> reader;
    check(MFCreateSourceReaderFromByteStream(file.Get(), settings.Get(), &reader));
    check(reader->SetStreamSelection(MF_SOURCE_READER_ALL_STREAMS, FALSE));
    DWORD audio_stream = MF_SOURCE_READER_INVALID_STREAM_INDEX;
    DWORD video_stream = MF_SOURCE_READER_INVALID_STREAM_INDEX;
    for (DWORD stream = 0; stream < 64; ++stream) {
        ComPtr<IMFMediaType> type;
        HRESULT result = reader->GetNativeMediaType(stream, 0, &type);
        if (result == MF_E_INVALIDSTREAMNUMBER) break;
        check(result);
        GUID major;
        check(type->GetGUID(MF_MT_MAJOR_TYPE, &major));
        if (audio && major == MFMediaType_Audio && audio_stream == MF_SOURCE_READER_INVALID_STREAM_INDEX) {
            configure_audio(reader.Get(), stream, raw_audio ? 2 : 1);
            check(reader->SetStreamSelection(stream, TRUE));
            audio_stream = stream;
        } else if (video && major == MFMediaType_Video && video_stream == MF_SOURCE_READER_INVALID_STREAM_INDEX) {
            configure_video(reader.Get(), stream);
            check(reader->SetStreamSelection(stream, TRUE));
            video_stream = stream;
        }
    }
    if (audio_stream == MF_SOURCE_READER_INVALID_STREAM_INDEX &&
        video_stream == MF_SOURCE_READER_INVALID_STREAM_INDEX)
        throw std::runtime_error("No supported media streams");
    if (start > 0) {
        PROPVARIANT position;
        PropVariantInit(&position);
        position.vt = VT_I8;
        position.hVal.QuadPart = start;
        check(reader->SetCurrentPosition(GUID_NULL, position));
    }
    if (wave) wave_header();
    while (true) {
        DWORD stream = 0, flags = 0;
        LONGLONG timestamp = 0;
        ComPtr<IMFSample> sample;
        check(reader->ReadSample(MF_SOURCE_READER_ANY_STREAM, 0, &stream, &flags, &timestamp, &sample));
        if (flags & MF_SOURCE_READERF_ERROR)
            throw std::runtime_error("Windows Media Foundation stream error");
        if (flags & MF_SOURCE_READERF_CURRENTMEDIATYPECHANGED) {
            ComPtr<IMFMediaType> type;
            check(reader->GetCurrentMediaType(stream, &type));
            GUID subtype;
            check(type->GetGUID(MF_MT_SUBTYPE, &subtype));
            if (stream == audio_stream) {
                UINT32 rate = 0, channels = 0, bits = 0;
                check(type->GetUINT32(MF_MT_AUDIO_SAMPLES_PER_SECOND, &rate));
                check(type->GetUINT32(MF_MT_AUDIO_NUM_CHANNELS, &channels));
                check(type->GetUINT32(MF_MT_AUDIO_BITS_PER_SAMPLE, &bits));
                if (subtype != MFAudioFormat_PCM || rate != 48000 ||
                    channels != (raw_audio ? 2u : 1u) || bits != 16)
                    throw std::runtime_error("Windows PCM format changed");
            } else if (stream == video_stream && subtype != MFVideoFormat_RGB32) {
                throw std::runtime_error("Windows video format changed");
            }
        }
        if (sample && probe) return;
        if (sample && stream == video_stream) {
            video_frame(reader.Get(), stream, sample.Get(), timestamp);
        } else if (sample && stream == audio_stream) {
            ComPtr<IMFMediaBuffer> buffer;
            check(sample->ConvertToContiguousBuffer(&buffer));
            BYTE* bytes = nullptr;
            DWORD length = 0;
            check(buffer->Lock(&bytes, nullptr, &length));
            if (raw_audio) {
                // SourceReader may seek to an earlier compressed packet.
                const LONGLONG maximum = static_cast<LONGLONG>(length / 4) * 10000000 / 48000;
                const auto missing = timestamp < start - maximum ? length / 4 :
                    (start > timestamp ? (start - timestamp) * 48000 / 10000000 : 0);
                const size_t skip = static_cast<size_t>(missing) * 4;
                if (skip < length) write_bytes(bytes + skip, length - skip);
            }
            else write_frame(1, 0, 0, timestamp, bytes, length);
            check(buffer->Unlock());
        }
        if (flags & MF_SOURCE_READERF_ENDOFSTREAM) {
            check(reader->SetStreamSelection(stream, FALSE));
            if (stream == audio_stream) audio_stream = MF_SOURCE_READER_INVALID_STREAM_INDEX;
            if (stream == video_stream) video_stream = MF_SOURCE_READER_INVALID_STREAM_INDEX;
            if (audio_stream == MF_SOURCE_READER_INVALID_STREAM_INDEX &&
                video_stream == MF_SOURCE_READER_INVALID_STREAM_INDEX) {
                if (probe) throw std::runtime_error("No decoded audio samples");
                break;
            }
        }
    }
}

int wmain(int argc, wchar_t** argv) {
    if (argc < 3 || argc > 4) return 2;
    _setmode(_fileno(stdout), _O_BINARY);
    try {
        MediaEnvironment environment;
        const std::wstring mode(argv[1]);
        if (mode != L"pcm" && mode != L"wav" && mode != L"probe-pcm" && mode != L"audio" &&
            mode != L"video" && mode != L"both") return 2;
        LONGLONG start = argc == 4 ? std::stoll(argv[3]) : 0;
        if (start < 0 || start > 8640000000000LL) return 2;
        decode(argv[2], mode != L"video", mode == L"video" || mode == L"both",
               mode == L"pcm" || mode == L"wav" || mode == L"probe-pcm",
               mode == L"probe-pcm", mode == L"wav", start);
        return fflush(stdout) == 0 ? 0 : 1;
    } catch (const std::exception& error) {
        fprintf(stderr, "%s\n", error.what());
        return 1;
    }
}
