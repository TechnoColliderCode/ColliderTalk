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
(cd libvpx-*
 ./configure --target=x86_64-win64-gcc --prefix="$PWD/../prefix" --disable-examples --disable-tools --disable-docs --disable-unit-tests --enable-vp9-highbitdepth
 make -j6
 make install)
cd FFmpeg-e*
./configure --pkg-config=pkgconf --pkg-config-flags=--static --disable-autodetect --disable-network --disable-doc --disable-debug --disable-programs --enable-shared --disable-static --enable-libvpx --enable-zlib --extra-cflags="-I$prefix/include" --extra-ldflags="-L$prefix/lib -static-libgcc" --disable-indevs --disable-outdevs --disable-encoders --enable-encoder=libvpx_vp8,wrapped_avframe,pcm_s16le,rawvideo --disable-muxers --enable-muxer=wav,mp4,ogg,flac,rawvideo,matroska --disable-filters --enable-filter=scale,aformat,aresample,format,trim,atrim,null,anull,fps --disable-demuxers --enable-demuxer=matroska --disable-decoders --enable-decoder=vp8,ffv1,pcm_s16le --prefix="$prefix/shared"
# Make generated configuration reports portable across build directories.
sed -i "s|$prefix|BUILD_PREFIX|g" config.h
make -j7
make install
cp ../prefix/shared/bin/*.lib ../prefix/shared/lib/
