cmake_minimum_required(VERSION 3.24)
project(collider_dsp C)
include(FetchContent)
set(archive "https://downloads.xiph.org/releases/speex/speexdsp-1.2.1.tar.gz")
if(EXISTS "${CMAKE_BINARY_DIR}/../speexdsp-1.2.1.tar.gz")
  set(archive "${CMAKE_BINARY_DIR}/../speexdsp-1.2.1.tar.gz")
endif()
FetchContent_Declare(speexdsp URL "${archive}" TLS_VERIFY TRUE
  URL_HASH SHA256=8c777343e4a6399569c72abc38a95b24db56882c83dbdb6c6424a5f4aeb54d3d)
FetchContent_MakeAvailable(speexdsp)
set(src "${speexdsp_SOURCE_DIR}/libspeexdsp")
add_library(collider_dsp SHARED exports.def
  ${src}/preprocess.c ${src}/mdf.c ${src}/filterbank.c ${src}/fftwrap.c
  ${src}/kiss_fft.c ${src}/kiss_fftr.c)
target_include_directories(collider_dsp PRIVATE "${speexdsp_SOURCE_DIR}/include")
target_compile_definitions(collider_dsp PRIVATE FLOATING_POINT USE_KISS_FFT EXPORT= _USE_MATH_DEFINES)
