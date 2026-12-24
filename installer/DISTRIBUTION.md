# Distribution review

## Microsoft runtime

The independent installer targets Windows 10 and later. Windows provides the Universal CRT and API-set DLLs. The packaging specification excludes these system files. The remaining app-local VC++ runtime DLLs originate from CPython 3.14.10, PySide6 Essentials and Shiboken 6.12.1, and NumPy 2.5.5. NumPy's wheel includes a renamed MSVCP140 DLL used by its native extensions. Keep that DLL and its matching imports together. The inventory records all included runtime paths and hashes.

Microsoft permits redistribution by eligible Visual Studio licensees under the applicable terms and REDIST list. Community is available to qualifying individual developers creating free or paid apps. The publisher must establish which Visual Studio license applies to their development and distribution, including the treatment of the runtime from the NumPy wheel. A downloaded wheel or a zero-cost application does not itself establish that eligibility. No publisher agreement or declaration has been made on Josepher's behalf.

- https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files
- https://learn.microsoft.com/visualstudio/releases/2026/redistribution
- https://learn.microsoft.com/en-us/cpp/windows/universal-crt-deployment
- https://visualstudio.microsoft.com/vs/community/

## Codec patents

The installer includes H.264 encoding through x264 and AAC encoding through FFmpeg for screen recording. Its media player and bot decode AAC and H.264, and the general-purpose linked FFmpeg libraries also decode HEVC, VP9, AV1 and other codecs. VP8 through libvpx, Opus and Speex support the TeamTalk media transport. Their upstream notices and any express patent grants accompany the corresponding source download.

Patent permissions depend on the actual codec implementation, territory, use and distribution. FFmpeg's software licenses and source availability do not establish rights to third-party patents. The AVC program has a zero-royalty tier under certain conditions, which should be distinguished from coverage under the patent license. AAC and HEVC have separate licensing programs. AV1 and VP9 also have asserted patent portfolios outside upstream royalty-free commitments.

- https://ffmpeg.org/legal.html
- https://www.via-la.com/licensing-programs/avc-h-264/
- https://www.via-la.com/licensing-programs/aac/
- https://www.via-la.com/licensing-programs/hevc-vvc/
- https://accessadvance.com/licensing-programs/hevc-advance/
- https://accessadvance.com/faq/

Before publishing binaries, the publisher needs to establish applicable rights for the planned territories and distribution volumes. Obtain written terms or a qualified assessment of coverage where required. No patent agreements have been accepted or fees incurred. The existing codec and container support is preserved. A release with a reduced codec set would require separate qualification and would change supported media functionality.

## Publication

The publisher must choose the application license and complete the runtime and patent determinations above. Make the matching third-party source ZIP and checksums available alongside each approved installer. The current build is for local evaluation.
