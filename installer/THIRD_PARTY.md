# ColliderTalk Independent third-party notices

Local evaluation only. Redistribution review is incomplete. These notices do not grant a license for ColliderTalk. The copyright holders have not chosen one.

## Finding the notices

The independent build puts NOTICES.txt and its supporting files in `_internal/licenses`. Settings > About opens this inventory. The build appends the Python versions, Windows Cargo dependency graph, FFmpeg license and configuration reports, and hashes of the native files. Python and Rust dependency licenses are under python and cargo. License texts for the GNU and Mozilla licenses come from [SPDX license-list-data v3.26.0](https://github.com/spdx/license-list-data/tree/v3.26.0/text). The build checks their SHA-256 hashes.

## Qt and Python

This application uses dynamically loaded Qt, PySide6 and Shiboken. See the [Qt for Python licensing information](https://doc.qt.io/qtforpython-6/licenses.html), [Qt source archives](https://download.qt.io/archive/qt/) and [Qt for Python source](https://code.qt.io/cgit/pyside/pyside-setup.git/). See LGPL-3.0.txt and GPL-3.0.txt. The independent Widgets build excludes the Qt Virtual Keyboard plugin and library, Qt PDF image plugin, and their unused QML, Quick and PDF libraries. A commercial license is not assumed.

The application loads Qt libraries from _internal/PySide6. Compatible modified libraries can be tested by replacing the corresponding DLLs and plugins in a private copy of the application directory while the program is closed. Preserve users' ability to modify, relink and debug these libraries. Review the [Qt LGPL obligations](https://www.qt.io/development/open-source-lgpl-obligations) and provide the exact corresponding sources, build scripts, modifications and any required installation information before redistribution. Upstream links alone do not provide a source offer.

The Python package licenses apply separately from embedded libraries. CPython includes additional notices. See the PyInstaller bootloader license and exception under python. Verify the exact Python wheels, Qt third-party notices, OpenSSL, compiler runtimes, Windows redistributables, codecs and the bundled sounds and sound schemes before distribution.

## Multimedia

### Source and build records

#### Why the release gate stays closed

ColliderTalk uses three independent FFmpeg builds. Replacing one cannot resolve the other two. No matching complete source bundles or downstream commercial terms are present in this checkout.

1. The standalone recorder in backend/screen_recorder.py requires Windows gdigrab, software H.264 encoding with libx264 and the ultrafast preset, YUV420P output, MP4 stream copy and AAC encoding. The [BtbN LGPL builds](https://github.com/BtbN/FFmpeg-Builds#variants) explicitly omit libx264 and libx265. Removing the encoder or relying on a particular GPU breaks the existing software path. A different H.264 encoder requires a deliberately qualified recorder change, including distribution terms for that encoder. For the current executable, obtain the exact Gyan essentials source, build scripts and third-party patches or rebuild from pinned sources with the complete source package retained. The standalone process has its own GPL obligations.
2. The Python media path needs VP8 encoding through libvpx, VP8 decoding, audio conversion and local file playback, including H.264/AAC. It does not request x264 or x265 encoding. Removing their DLLs from the existing wheel is not a supported rebuild. Obtain explicit applicable downstream terms or rebuild PyAV and its complete dependency set together against unmodified FFmpeg without GPL-only components. Compare codec, container and filter support before changing the pinned wheel. Verify that existing MP4, voice and desktop tests pass and that no existing supported input silently disappears.
3. Acquire the exact corresponding Qt multimedia source and build materials from the supplier or build Qt and its FFmpeg backend together from a documented source set. Keep their imported library names and ABI separate from PyAV. Record source hashes, patches, compiler and build flags for each dependency. Make source available alongside the distribution as required by the [FFmpeg licensing checklist](https://ffmpeg.org/legal.html). The current binary inventory is evidence for comparison, not a corresponding-source bundle.

Run tests/test_recording_codecs.py through the independent suite to exercise the production H.264 options and MP4 muxer using synthetic frames and a tone. It checks that gdigrab is compiled in without opening it. With COLLIDER_CHECK_EXE=packaged the test invokes the packaged standalone executable and decodes the result with the test environment's PyAV. This check cannot establish legal rights, capture performance or hardware compatibility. Keep the release checks in place until all three build records and the remaining asset rights have been reviewed.

#### Versions and evidence

The local evaluation build compares the media files to hash-pinned Windows wheels. See installer/verify_media.py and the wheel report below. The byte comparison proves which published wheels supplied those binaries. It does not prove that rebuilding a particular source tree will reproduce them.

- [PyAV 19.1.0 Windows workflow](https://github.com/PyAV-Org/PyAV/blob/v19.1.0/.github/workflows/tests.yml) selects [FFmpeg vendor manifest](https://github.com/PyAV-Org/PyAV/blob/v19.1.0/scripts/ffmpeg-latest.json) for [pyav-ffmpeg 9.1-2](https://github.com/PyAV-Org/pyav-ffmpeg/tree/9.1-2). Its [configure patch](https://github.com/PyAV-Org/pyav-ffmpeg/blob/9.1-2/patches/ffmpeg.patch) moves x264 and x265 from the GPL list to the version 3 list. This accounts for the runtime label. The recipe identifies x264 revision 0480cb05fa188d37ae87e8f4fd8f1aea3711f7ee and x265 4.3. A [maintainer discussion](https://github.com/PyAV-Org/PyAV/issues/2270) mentions commercial exceptions but is insufficient evidence of downstream rights. Verify [x264](https://www.videolan.org/developers/x264.html) and [x265](https://www.x265.org/) terms for these exact builds.
- [Qt Multimedia's FFmpeg attribution](https://doc.qt.io/qt-6/qtmultimedia-attribution-ffmpeg.html) describes the LGPL build and points to qtmultimedia/src/3rdparty/ffmpeg. Obtain the precise Qt 6.12.1 source, patches, build configuration and FFmpeg n9.0.2 sources for these binaries. The wheel also includes separate Qt plugins.
- [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg) supplies the standalone Gyan essentials executable. Its Python wrapper license does not cover the executable. Obtain the matching Gyan 9.0.2 source package, build scripts and all enabled external libraries. Neither an unmodified FFmpeg source archive alone nor the local -version output fulfills that task.

This build uses [FFmpeg](https://ffmpeg.org/) through three distributions. See [FFmpeg's legal information](https://ffmpeg.org/legal.html), [source repository](https://git.ffmpeg.org/ffmpeg.git) and the build reports below. The Qt multimedia backend and PyAV load separate DLL sets. The standalone executable supplied by imageio-ffmpeg runs as a separate process. See LGPL-2.1.txt, LGPL-3.0.txt, GPL-2.0.txt and GPL-3.0.txt.

Release blocker in the audited Windows environment: PyAV 19.1.0 bundles FFmpeg 9.1 reporting LGPL version 3 or later while its configuration enables x264 and x265 and both codec DLLs are present. Establish the applicable codec rights and provenance or replace this wheel with a verified compatible build. Do not rely solely on the FFmpeg runtime license string. The Qt 6.12.1 libraries report FFmpeg 9.0.2 under LGPL version 2.1 or later. The [Gyan](https://www.gyan.dev/ffmpeg/builds/) standalone FFmpeg 9.0.2 build enables GPL and version 3. Obtain corresponding source, configuration, patches and dependency notices for each actual build before release. Recheck all reports when upgrading.

## Native libraries and accessibility

Cargo.lock pins crates and checksums. The Windows graph includes build dependencies. Opus and Speex sources are vendored in opusic-sys and speex-sys. See their upstream COPYING files in cargo. The speech processor uses [SpeexDSP 1.2.1](https://downloads.xiph.org/releases/speex/speexdsp-1.2.1.tar.gz) with the source checksum in native/audio_processing/CMakeLists.txt and includes Kiss FFT. See SpeexDSP-upstream.txt and KissFFT.txt. Review the MPL and BSD terms for speexdsp-resampler and provide covered source as required.

The optional [NVDA Controller Client](https://github.com/nvaccess/nvda/tree/master/extras/controllerClient) is reported separately below. If included, verify its supplied binary, version, matching source and license before redistribution. The absence of this component does not establish whether NVDA speech works in a live session.
