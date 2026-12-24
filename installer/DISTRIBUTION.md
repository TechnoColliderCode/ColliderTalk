# Distribution review

## Microsoft runtime

The independent installer targets Windows 10 and later. Windows provides the Universal CRT and API-set DLLs. The packaging specification excludes these system files. The remaining app-local VC++ runtime DLLs originate from CPython 3.14.10, PySide6 Essentials and Shiboken 6.12.1, and NumPy 2.5.5. NumPy's wheel includes a renamed MSVCP140 DLL used by its native extensions. Keep that DLL and its matching imports together. The inventory records all included runtime paths and hashes.

Microsoft permits redistribution by eligible Visual Studio licensees under the applicable terms and REDIST list. Community is available to qualifying individual developers creating free or paid apps. The publisher must establish which Visual Studio license applies to their development and distribution, including the treatment of the runtime from the NumPy wheel. A downloaded wheel or a zero-cost application does not itself establish that eligibility. No publisher agreement or declaration has been made on Josepher's behalf.

- https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files
- https://learn.microsoft.com/visualstudio/releases/2026/redistribution
- https://learn.microsoft.com/en-us/cpp/windows/universal-crt-deployment
- https://visualstudio.microsoft.com/vs/community/

## Codec patents

The client requests Windows Media Foundation H.264 and AAC encoding for screen recording through a separately installed FFmpeg process. Media streaming and bot playback prefer the Windows Media Foundation Source Reader. The linked FFmpeg libraries contain only VP8, FFV1 and PCM decoders. Additional formats are decoded by a separate FFmpeg installation. VP8 through libvpx, Opus and Speex support the TeamTalk media transport. Their upstream notices and any express patent grants accompany the corresponding source download.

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

The project has no budget for patent-license payments. Windows Media Foundation handles primary recording and decoding. Qt's duplicate FFmpeg backend is excluded. Operating-system media availability alone does not establish downstream patent coverage. Qt identifies potential patent obligations for operating-system codecs in its [multimedia licensing information](https://doc.qt.io/qt-6.12/qtmultimedia-index.html).

### Follow-up decoder checks

With the existing Microsoft HEVC Video Extension 2.5.55.0 installed, the Windows reader subsequently decoded HEVC Main and Main 10 successfully, including both MP4 sample entry variants. H.264 High 10 and High 4:4:4 Predictive still failed in the Windows reader. Microsoft's [H.264 decoder documentation](https://learn.microsoft.com/en-us/windows/win32/medfound/h-264-video-decoder) lists Baseline, Main and High profiles.

The separate FFmpeg provider decodes local media into lossless FFV1 video and PCM through a Matroska pipe. Setup reuses a compatible installed provider or downloads Gyan FFmpeg 9.1 full build from its upstream release, validates SHA-256 f9a83be8f97b8989a223a15e4af234accd0842bacf7c126af5a3aae759785e48 and installs it separately. The full FFmpeg build is distributed by upstream and retains its own notices. The ColliderTalk payload has no standalone FFmpeg executable and no linked H.264, HEVC, AAC, VP9 or AV1 decoder. Automatic download and invocation of FFmpeg still need to be included in any patent assessment.

The [Access Advance HEVC FAQ](https://accessadvance.com/faq/) explicitly addresses software available as a free download. It identifies circumstances in which coverage may be unnecessary and invites publishers to discuss their specific product. Via LA publishes a conditional zero-per-unit tier for [AVC](https://www.via-la.com/licensing-programs/avc-h-264/). Its former HEVC/VVC pool was acquired by Access Advance in December 2025 and is now [VCL Advance](https://www.via-la.com/licensing-programs/hevc-vvc/), whose published tier applies to covered products and sales. Neither statement establishes ColliderTalk's coverage. Ask the applicable licensors whether a completely free, open-source TeamTalk client distributed with Windows codecs and automatically detected or downloaded independently installed media decoding requires any agreement, registration, minimum payment or reporting. Confirm the intended distribution territories before agreeing to terms.

Patent permissions depend on the actual codec implementation, territory, use and distribution. FFmpeg's software licenses and source availability do not establish rights to third-party patents. Microsoft's [Windows 10 retail license terms](https://www.microsoft.com/content/dam/microsoft/usetm/documents/windows/10/retail-packaged/UseTerms_Retail_Windows_10_English.pdf) describe consumer personal and noncommercial patent coverage for AVC and certain other formats. The applicable editions and intended uses still need review.

- https://ffmpeg.org/legal.html
- https://www.via-la.com/licensing-programs/avc-h-264/
- https://www.via-la.com/licensing-programs/aac/
- https://www.via-la.com/licensing-programs/hevc-vvc/
- https://accessadvance.com/licensing-programs/hevc-advance/
- https://accessadvance.com/faq/

Before publishing binaries, the publisher needs to establish applicable rights for the planned territories and distribution volumes. Obtain written terms or a qualified assessment of coverage where required. No patent agreements have been accepted or fees incurred. The user-visible media format support depends on a compatible external FFmpeg installation.

### Product-specific inquiry for the publisher

ColliderTalk is intended to be an independently developed, freely downloadable TeamTalk client with no patent-payment budget. It transmits VP8 and Opus/Speex, uses Windows Media Foundation for H.264/AAC recording and supported decoding, and invokes an existing or automatically downloaded FFmpeg executable for advanced local file decoding. The FFmpeg executable is not included in the application's payload. Please confirm whether this distribution model qualifies for your freely downloadable software exception or other zero-cost coverage, including any registration, agreement, reporting, minimum payment or per-unit royalty requirements. Confirmation should specify the covered codecs and territories. The publisher should supply its identity, planned download volumes and distribution territories before submitting. This is a request for information and does not accept terms.

## Publication

The publisher must choose the application license and complete the runtime and patent determinations above. Make the complete matching third-party corresponding sources and checksums available with equivalent access alongside each approved installer. GitHub repository archives supply the application source. Generate a separate verified dependency ZIP when needed to meet corresponding-source access obligations; direct links must identify the exact required sources and maintain equivalent access under the applicable licenses. The current build is for local evaluation.
