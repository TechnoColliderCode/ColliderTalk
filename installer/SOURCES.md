ColliderTalk Independent dependency sources

Use the tagged repository for the application source, build scripts and pinned dependency download index. When a separate third-party source ZIP is prepared for release, keep it together with the matching installer and checksums. That ZIP contains third-party source archives, native-media build scripts, license information and a file inventory. No application license is granted here. This evaluation bundle has not been cleared for publication.

1. Check the contents

Extract the GitHub repository archive or the separate third-party source ZIP to a short path without spaces, such as C:\ctsrc. Run python installer/source_bundle.py with CPython 3.14 to verify every cached archive against installer/source-lock.json. Use --fetch to download missing files. The lock lists upstream download URLs and SHA-256 digests. Original archive licenses and copyright notices apply. The licenses/NOTICES.txt file identifies the binaries, build configurations and versions. The licenses/upstream directory includes third-party notices. Some archives cover additional platforms and unused source files.

2. Build the two independent media components

Use Windows x64 with Git for Windows, CPython 3.14 x64, uv, Visual Studio C++ build tools and WinLibs MinGW-w64 UCRT POSIX GCC 15.1.0 r2 installed in C:\mingw64. The WinLibs bundle supplies binutils 2.44, NASM 2.16.03 and Yasm 1.3.0. Run .\prepare_independent.ps1 in a clean extraction. The script verifies the source archives, obtains the pinned GNU Make executable for Git Bash and installs the build tools. Tool downloads require network access unless already cached. The shell recipe in installer/build_codecs.sh builds zlib, libvpx and the restricted independent FFmpeg shared libraries. It changes the local path in the generated FFmpeg configuration report to BUILD_PREFIX for portability. The build uses the upstream source archives without edits to codec implementations.

Find the shared libraries under build/recorder/prefix/shared/bin. installer/build_av.py compiles the PyAV source distribution and uses delvewheel to isolate its DLL names. The resulting wheel is in build/media-wheels. To run a modified build, work in a private copy, adjust the source pins for your changes and rebuild. Replace the complete matching av and av.libs sets or use an ABI-compatible replacement with matching import names. Hash checks run during packaging only.

3. Identify the other components

Qt 6.12.1 sources include qtbase, qtsvg, qtimageformats, qtmultimedia and qtshadertools. PySide6 and Shiboken sources are together in pyside-setup. The Windows package uses the native Qt Windows Media Foundation multimedia plugin. The Qt FFmpeg plugin and its DLLs are excluded. The Qt v6.12.1 supermodule includes coin/instructions and Windows provisioning recipes. The independent Media Foundation source reader is built from native/windows_media using the Windows SDK. A byte-identical Qt rebuild has not been verified. Review the Qt build documentation at https://doc.qt.io/qt-6/build-sources.html and https://doc.qt.io/qtforpython-6/building_from_source/index.html.

Prism and prismatoid 0.18.4 include the NVDA backend and Python binding. For native speech processing see SpeexDSP 1.2.1 and native/audio_processing. The .crate files are gzip-compressed tar archives from the Cargo.lock graph, including speex-sys and opusic-sys with their codec sources. Not every package in the lock is linked on Windows. The Mesa and LLVM archives cover the Qt software renderer. Its executable sections match Qt’s 64-bit Mesa 11.2.2 archive referenced in coin/provisioning/common/windows/mesa_llvmpipe.ps1. The OpenSSL archives match the versions reported by Python and cryptography. Build tools, Windows system files and the application source tree are separate.

4. Before publishing

Confirm the exact corresponding sources, patches and build scripts for the supplier-built Qt and PySide6 components, Windows runtime redistribution rights and remaining notices. Obtain the publisher's application license decision and review any applicable codec patent obligations for the intended distribution. Provide equivalent access to the complete corresponding source for each approved installer, preserving older versions. A separate source ZIP can be generated once with python installer/source_bundle.py --bundle after generating the matching binary inventory. Local installer builds skip this step by default. Do not substitute a link to an upstream homepage.
