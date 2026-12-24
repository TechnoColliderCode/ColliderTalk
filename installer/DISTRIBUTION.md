# Distribution review

## Microsoft runtime

The independent installer targets Windows 10 and later. Windows provides the Universal CRT and API-set DLLs. The packaging specification excludes these system files. The remaining app-local VC++ runtime DLLs originate from CPython 3.14.10, PySide6 Essentials and Shiboken 6.12.1, and NumPy 2.5.5. NumPy's wheel includes a renamed MSVCP140 DLL used by its native extensions. Keep that DLL and its matching imports together. The inventory records all included runtime paths and hashes.

Microsoft permits redistribution by eligible Visual Studio licensees under the applicable terms and REDIST list. Community is available to qualifying individual developers creating free or paid apps. The publisher must establish which Visual Studio license applies to their development and distribution, including the treatment of the runtime from the NumPy wheel. A downloaded wheel or a zero-cost application does not itself establish that eligibility. No publisher agreement or declaration has been made on Josepher's behalf.

- https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files
- https://learn.microsoft.com/visualstudio/releases/2026/redistribution
- https://learn.microsoft.com/en-us/cpp/windows/universal-crt-deployment
- https://visualstudio.microsoft.com/vs/community/

## Codec patents

The installer includes H.264 and AAC encoding through the Windows Media Foundation wrappers for screen recording. Its media streaming and bot prefer the Windows Media Foundation Source Reader. The independent linked FFmpeg libraries retain fallback decoders for HEVC, VP9, AV1 and other codecs. VP8 through libvpx, Opus and Speex support the TeamTalk media transport. Their upstream notices and any express patent grants accompany the corresponding source download.

### TeamTalk comparison

BearWare's SDK documentation lists Opus, Speex and WebM for conferencing. The public library build enables libvpx, Opus and Speex, with Windows Media Foundation and FFmpeg under MSVC. Its Windows FFmpeg sample uses the upstream configuration without explicitly enabling GPL encoders such as x264. Windows Media Foundation supplies H.264 and AAC codecs. BearWare's freeware license describes redistribution of the official software, and the public documentation does not disclose patent pool agreements or fees.

- [TeamTalk SDK codec documentation](https://bearware.dk/?page_id=393)
- [TeamTalk library build options](https://github.com/BearWare/TeamTalk5/blob/master/Library/TeamTalkLib/CMakeLists.txt)
- [TeamTalk Windows FFmpeg build](https://github.com/BearWare/TeamTalk5/blob/master/Library/TeamTalkLib/build/ffmpeg/build-ffmpeg-win.bat_sample)
- [TeamTalk freeware license](https://github.com/BearWare/TeamTalk5/blob/master/Setup/Installer/Windows/License.txt)
- [Windows Media Foundation formats](https://learn.microsoft.com/en-us/windows/win32/medfound/supported-media-formats-in-media-foundation)

### Zero-cost target

Opus includes royalty-free patent grants and VP8 includes Google's patent grant. Speex is distributed with its upstream permissive license. See [Opus licensing](https://opus-codec.org/license/) and [WebM licensing](https://www.webmproject.org/license/).

Via LA's published AVC schedule lists a zero per-unit royalty for the first 100,000 eligible units annually. Its [AAC standard schedule](https://www.via-la.com/aac-license-fees-structures/) lists $0.98 per unit for the first 500,000 units. The AAC FAQ describes fees on sales of encoders or decoders. Applicability to a free installer and any initial or minimum fees require confirmation under the actual terms. HEVC, AV1 and VP9 have additional licensing programs or asserted patent portfolios.

The project has no budget for patent-license payments. Windows Media Foundation now handles the primary recording and decoding paths, and the package excludes x264 and Qt's duplicate FFmpeg backend. Operating-system media availability alone does not establish downstream patent coverage. Qt explicitly identifies patent obligations as potentially applicable to operating-system codecs in its [multimedia licensing information](https://doc.qt.io/qt-6.12/qtmultimedia-index.html). The Windows reader could not decode synthetic HEVC, 10-bit H.264 or 4:4:4 H.264 files on this test PC. The independent compatibility decoder retains these formats. Removing it would reduce media compatibility. The distribution review remains open.

### Follow-up decoder checks

With the existing Microsoft HEVC Video Extension 2.5.55.0 installed, the Windows reader subsequently decoded HEVC Main and Main 10 successfully, including both MP4 sample entry variants. H.264 High 10 and High 4:4:4 Predictive still failed in the Windows reader. Microsoft's [H.264 decoder documentation](https://learn.microsoft.com/en-us/windows/win32/medfound/h-264-video-decoder) lists Baseline, Main and High profiles.

An independently installed FFmpeg executable was tested with one-second synthetic H.264 High 10, H.264 High 4:4:4 and HEVC Main 10 files containing video and audio. In every case it produced ten lossless FFV1 video frames and approximately 49,000 PCM samples via a local Matroska pipe. This could support a separate media-provider integration without packaging that decoder executable. It would require the provider on each machine, and its applicable patent rights would still need confirmation. Keep the existing compatibility decoder until that installation and playback experience is qualified.

The [Access Advance HEVC FAQ](https://accessadvance.com/faq/) explicitly addresses software available as a free download. It identifies circumstances in which coverage may be unnecessary and invites publishers to discuss their specific product. Via LA publishes zero-per-unit tiers under conditions for [AVC](https://www.via-la.com/licensing-programs/avc-h-264/) and [HEVC](https://www.via-la.com/licensing-programs/hevc-vvc/). Neither statement establishes ColliderTalk's coverage. Ask the applicable licensors whether a completely free, open-source TeamTalk client distributed with Windows codecs and optional independently installed media decoding requires any agreement, registration, minimum payment or reporting. Confirm the intended distribution territories before agreeing to terms.

Patent permissions depend on the actual codec implementation, territory, use and distribution. FFmpeg's software licenses and source availability do not establish rights to third-party patents. Microsoft's [Windows 10 retail license terms](https://www.microsoft.com/content/dam/microsoft/usetm/documents/windows/10/retail-packaged/UseTerms_Retail_Windows_10_English.pdf) describe consumer personal and noncommercial patent coverage for AVC and certain other formats. The applicable editions and intended uses still need review.

- https://ffmpeg.org/legal.html
- https://www.via-la.com/licensing-programs/avc-h-264/
- https://www.via-la.com/licensing-programs/aac/
- https://www.via-la.com/licensing-programs/hevc-vvc/
- https://accessadvance.com/licensing-programs/hevc-advance/
- https://accessadvance.com/faq/

Before publishing binaries, the publisher needs to establish applicable rights for the planned territories and distribution volumes. Obtain written terms or a qualified assessment of coverage where required. No patent agreements have been accepted or fees incurred. The existing codec and container support is preserved. A release with a reduced codec set would require separate qualification and would change supported media functionality.

## Publication

The publisher must choose the application license and complete the runtime and patent determinations above. Make the matching third-party source ZIP and checksums available alongside each approved installer. The current build is for local evaluation.
