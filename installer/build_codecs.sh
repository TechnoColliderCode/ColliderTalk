#!/usr/bin/env bash
# Run from the repository root with Git Bash, WinLibs and GNU Make for MSYS.
set -eu
cd build/recorder
export PATH="$PWD:$PWD/../avtools/Lib/site-packages/pkgconf/.bin:/c/mingw64/bin:/usr/bin:$PATH"
export PKG_CONFIG_PATH="$PWD/prefix/lib/pkgconfig"
prefix="$(cygpath -m "$PWD/prefix")"
case "$prefix" in *' '*) echo "Choose a build directory without spaces" >&2; exit 1;; esac
mkdir -p prefix/lib prefix/include
cp "$(gcc -print-file-name=libpthread.a)" prefix/lib/
(cd zlib-1.3.1
 make -j4 -f win32/Makefile.gcc libz.a
 cp libz.a ../prefix/lib
 cp zconf.h zlib.h ../prefix/include)
(cd x264-*
 ./configure --prefix="$PWD/../prefix" --disable-cli --enable-static --bit-depth=8 --disable-opencl
 make -j6
 make install)
(cd libvpx-*
 ./configure --target=x86_64-win64-gcc --prefix="$PWD/../prefix" --disable-examples --disable-tools --disable-docs --disable-unit-tests --enable-vp9-highbitdepth
 make -j6
 make install)
CC=gcc ../avtools/Scripts/meson.exe setup dav1d-out dav1d-1.5.5 --buildtype=release --default-library=static --prefix="$prefix" --libdir=lib -Denable_tools=false -Denable_tests=false
../avtools/Scripts/meson.exe install -C dav1d-out
(cd FFmpeg-n9.0.2
./configure --pkg-config=pkgconf --pkg-config-flags=--static --disable-autodetect --disable-network --disable-doc --disable-debug --disable-ffplay --disable-ffprobe --disable-everything --enable-static --disable-shared --enable-gpl --enable-libx264 --enable-encoder=libx264,aac,rawvideo,pcm_s16le --enable-decoder=rawvideo,pcm_s16le,pcm_u8,pcm_s24le,pcm_s32le,pcm_f32le,pcm_f64le,pcm_alaw,pcm_mulaw,adpcm_ima_wav,adpcm_ms,mp3float,mp2float,flac,aac,aac_latm,alac,opus,vorbis,speex,ac3,eac3,dca,wavpack,mp3on4float,vp8,bmp,h264 --enable-parser=aac,ac3,flac,mpegaudio,opus,vorbis --enable-demuxer=rawvideo,wav,mov,ivf,mp3,flac,ogg,aac --enable-muxer=mp4,rawvideo,pcm_s16le --enable-indev=gdigrab --enable-protocol=file,pipe --enable-filter=scale,aresample,format,aformat,trim,atrim,fps,anull,null,atempo --extra-ldflags=-static
make -j6 ffmpeg.exe)
cd FFmpeg-e*
./configure --pkg-config=pkgconf --pkg-config-flags=--static --disable-autodetect --disable-network --disable-doc --disable-debug --disable-programs --enable-shared --disable-static --enable-libvpx --enable-libdav1d --enable-zlib --extra-cflags="-I$prefix/include" --extra-ldflags="-L$prefix/lib -static-libgcc" --disable-indevs --disable-outdevs --disable-encoders --enable-encoder=libvpx_vp8,wrapped_avframe,pcm_s16le,rawvideo --disable-muxers --enable-muxer=wav,mp4,ogg,flac,rawvideo,matroska --disable-filters --enable-filter=scale,aformat,aresample,format,trim,atrim,null,anull,fps --disable-demuxers --enable-demuxer=wav,mp3,ogg,flac,asf,mov,matroska,avi --prefix="$prefix/shared"
# Make generated configuration reports portable across build directories.
sed -i "s|$prefix|BUILD_PREFIX|g" config.h
make -j7
make install
cp ../prefix/shared/bin/*.lib ../prefix/shared/lib/
