# ColliderTalk Independent third-party notices

Local evaluation only. Redistribution review is incomplete. These notices do not grant a license for ColliderTalk. The copyright holders have not chosen one.

## Finding the notices

The independent build puts NOTICES.txt and its supporting files in `_internal/licenses`. Settings > About opens this inventory. The build appends the Python versions, Windows Cargo dependency graph, FFmpeg license and configuration reports, and hashes of the native files. Python and Rust dependency licenses are under python and cargo. License texts for the GNU and Mozilla licenses come from [SPDX license-list-data v3.26.0](https://github.com/spdx/license-list-data/tree/v3.26.0/text). The build checks their SHA-256 hashes.

## Qt and Python

This application uses dynamically loaded Qt, PySide6 and Shiboken. See the [Qt for Python licensing information](https://doc.qt.io/qtforpython-6/licenses.html), [Qt source archives](https://download.qt.io/archive/qt/) and [Qt for Python source](https://code.qt.io/cgit/pyside/pyside-setup.git/). See LGPL-3.0.txt and GPL-3.0.txt. The independent Widgets build excludes the Qt Virtual Keyboard plugin and library, Qt PDF image plugin, and their unused QML, Quick and PDF libraries. A commercial license is not assumed.

The application loads Qt libraries from _internal/PySide6. Compatible modified libraries can be tested by replacing the corresponding DLLs and plugins in a private copy of the application directory while the program is closed. Preserve users' ability to modify, relink and debug these libraries. Consult the [Qt LGPL obligations](https://www.qt.io/development/open-source-lgpl-obligations). The pinned source download index identifies the relevant Qt modules and Qt for Python sources and scripts. Keep complete corresponding sources available with each approved release.

The Python package licenses apply separately from embedded libraries. CPython includes additional notices. See the PyInstaller bootloader license and exception under python. Qt includes the Mesa 11.2.2 software OpenGL renderer using LLVM 3.6.2. See the Mesa and LLVM notices under upstream and their pinned source archives. The build uses OpenSSL 3.5.9 through Python and OpenSSL 4.1.1 through cryptography. See upstream for their licenses and notices. Microsoft Windows runtime files remain under the applicable Microsoft terms. Windows supplies the system UCRT and API-set libraries. The remaining app-local MSVC runtime files are listed in the binary inventory. See DISTRIBUTION.md in the tagged repository for the publisher eligibility and patent review. The publisher must confirm eligibility under the [Visual Studio redistribution terms](https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files). The installer is built with [Inno Setup](https://jrsoftware.org/isinfo.php).

## Source and multimedia

Use the release-tag source download index and rebuild instructions in the ColliderTalk repository. GitHub automatically generates repository archives. The separate ColliderTalk-Independent-Sources.zip, when prepared for a release, contains the pinned third-party archives, build records and notices; local evaluation builds do not regenerate it. Download URLs and SHA-256 hashes appear in the inventory below. The upstream directory contains additional notices taken from the archived sources, including attribution records for Qt. Some upstream trees cover additional platforms and optional components. The native inventory identifies the files installed by this build.

The independent client uses [FFmpeg](https://ffmpeg.org/legal.html) in two ways and Windows Media Foundation for recording and media decoding.

- Setup detects a compatible separately installed FFmpeg executable or downloads the pinned Gyan FFmpeg 9.1 full build directly from its upstream release. That executable retains its own upstream licenses and notices, including GPL terms for the full build. It is installed separately under the user profile and is not part of the ColliderTalk application payload or its corresponding-source ZIP. See [Gyan builds and source information](https://www.gyan.dev/ffmpeg/builds/). Recording requests Windows Media Foundation H.264 and AAC encoders; advanced input is decoded by the external executable into lossless FFV1 and PCM. The imageio-ffmpeg executable is a test dependency.
- PyAV 19.1.0 (BSD-3-Clause) loads separate shared FFmpeg libraries built from e31618adba855f74c5b838f156cfddf3b76d10f9 under LGPL version 2.1 or later. These use libvpx 1.17.0 and zlib 1.3.1. The build enables only VP8, FFV1 and PCM decoders, disables network input and excludes H.264, HEVC, AAC, AV1 and VP9 decoders. BUILD_PREFIX in the configuration report represents the local codec installation directory. Delvewheel renames these libraries to isolate their ABI. See upstream for the component notices and libvpx patent grant.
- PySide6 Addons supplies the Windows Media Foundation multimedia plugin. Its FFmpeg plugin and matching DLLs are excluded from this installer. The pinned source download index identifies the relevant Qt and PySide6 sources. The separate Windows Media Foundation reader is built from native/windows_media with the Windows SDK.

See LGPL-2.1.txt and LGPL-3.0.txt for library terms. Compatible replacements can be installed under _internal/av.libs and _internal/PySide6 with the corresponding names and ABI. Close ColliderTalk before changing libraries. Users may modify and debug these libraries under their applicable licenses.

## Sounds

The standard recordings and all original sound schemes come from Josepher's collection. Alex confirmed permission to use them for distribution. Imported schemes remain the user's own files.

## Native libraries and accessibility

Cargo.lock pins crates and checksums. The Windows graph includes build dependencies. Opus and Speex sources are vendored in opusic-sys and speex-sys. See their upstream COPYING files in cargo. The speech processor uses [SpeexDSP 1.2.1](https://downloads.xiph.org/releases/speex/speexdsp-1.2.1.tar.gz) with the source checksum in native/audio_processing/CMakeLists.txt and includes Kiss FFT. See SpeexDSP-upstream.txt and KissFFT.txt. The speex-sys archive contains MPL and BSD material. The speexdsp-resampler crate uses BSD-3-Clause.

## Screen reader support

[Prismatoid 0.18.4](https://pypi.org/project/prismatoid/0.18.4/) supplies the Python prism module and its native backend under MPL-2.0. See prismatoid/NOTICE, LICENSE and LICENSES for bundled components including the NVDA interface definitions. The installer includes the full wheel license tree. Provide access to the matching [Prism source](https://github.com/ethindp/prism) under its terms. The independent build rejects a separate NVDA Controller Client DLL.
