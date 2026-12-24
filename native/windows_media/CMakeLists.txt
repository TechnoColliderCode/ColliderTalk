cmake_minimum_required(VERSION 3.24)
project(collider_windows_media LANGUAGES CXX)
add_executable(collider_windows_media reader.cpp)
target_compile_features(collider_windows_media PRIVATE cxx_std_17)
target_compile_definitions(collider_windows_media PRIVATE UNICODE _UNICODE NOMINMAX)
target_link_libraries(collider_windows_media PRIVATE mfplat mfreadwrite mfuuid ole32 propsys)
set_property(TARGET collider_windows_media PROPERTY
    MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")
