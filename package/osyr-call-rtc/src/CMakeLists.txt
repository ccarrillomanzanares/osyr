# osyr-call-rtc: the media helper of OSYR private calls (docs/CALLS-PLAN.md 4.3.1).
# Needs libdatachannel (with media), OpenSSL 3, libopus, nlohmann/json and, for real devices, libpulse-simple
# (PipeWire's pipewire-pulse on OSYR), and libvpx (the VP8 encoder) for video: the other side's video is never
# decoded here (osyr-call-view does it, sandboxed). -DOSYR_RTC_TESTS=ON builds the unit tests (framecrypt-test,
# groupframe-test, playout-test, rtp-test, videocrypt-test, vp8-test).
cmake_minimum_required(VERSION 3.16)
project(osyr-call-rtc CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()

option(OSYR_RTC_PULSE "PulseAudio/PipeWire microphone and loudspeaker" ON)
option(OSYR_RTC_TESTS "Build the unit tests" OFF)
set(OSYR_RTC_VERSION "0.4.0" CACHE STRING "Version printed by --version")

find_package(LibDataChannel REQUIRED)
find_package(OpenSSL 3 REQUIRED)
find_package(Threads REQUIRED)
find_package(PkgConfig REQUIRED)
pkg_check_modules(OPUS REQUIRED IMPORTED_TARGET opus)
pkg_check_modules(VPX REQUIRED IMPORTED_TARGET vpx)
find_path(NLOHMANN_JSON_INCLUDE nlohmann/json.hpp REQUIRED)

add_library(osyrframe STATIC framecrypt.cpp playout.cpp videocrypt.cpp vp8rtp.cpp)
target_include_directories(osyrframe PUBLIC ${CMAKE_CURRENT_SOURCE_DIR})
target_link_libraries(osyrframe PUBLIC OpenSSL::Crypto PkgConfig::OPUS Threads::Threads)
target_compile_options(osyrframe PRIVATE -Wall -Wextra)

add_executable(osyr-call-rtc main.cpp groupcall.cpp audio.cpp video.cpp wipeheap.cpp)
target_include_directories(osyr-call-rtc PRIVATE ${NLOHMANN_JSON_INCLUDE})
target_compile_definitions(osyr-call-rtc PRIVATE OSYR_RTC_VERSION="${OSYR_RTC_VERSION}")
target_compile_options(osyr-call-rtc PRIVATE -Wall -Wextra)
target_link_libraries(osyr-call-rtc PRIVATE osyrframe LibDataChannel::LibDataChannel OpenSSL::Crypto PkgConfig::VPX)
if(OSYR_RTC_PULSE)
  pkg_check_modules(PULSE REQUIRED IMPORTED_TARGET libpulse-simple)
  target_compile_definitions(osyr-call-rtc PRIVATE OSYR_RTC_PULSE)
  target_link_libraries(osyr-call-rtc PRIVATE PkgConfig::PULSE)
endif()
install(TARGETS osyr-call-rtc RUNTIME DESTINATION bin)

if(OSYR_RTC_TESTS)
  # test builds only (never the image's): {"op":"test_block"} drops this side's media as a broken path would (plan 5.8)
  # and {"op":"test_garbage"} sends random bytes as video frames (tests/call_rtc_video_cases.py); never a decoder
  target_compile_definitions(osyr-call-rtc PRIVATE OSYR_RTC_TEST_HOOKS)
  add_executable(framecrypt-test tests/framecrypt_test.cpp)
  target_include_directories(framecrypt-test PRIVATE ${NLOHMANN_JSON_INCLUDE})
  target_link_libraries(framecrypt-test PRIVATE osyrframe)
  add_executable(groupframe-test tests/groupframe_test.cpp)
  target_include_directories(groupframe-test PRIVATE ${NLOHMANN_JSON_INCLUDE})
  target_link_libraries(groupframe-test PRIVATE osyrframe)
  add_executable(rtp-test tests/rtp_test.cpp)
  target_include_directories(rtp-test PRIVATE ${CMAKE_CURRENT_SOURCE_DIR})
  add_executable(playout-test tests/playout_test.cpp)
  target_link_libraries(playout-test PRIVATE osyrframe)
  add_executable(videocrypt-test tests/videocrypt_test.cpp)
  target_include_directories(videocrypt-test PRIVATE ${NLOHMANN_JSON_INCLUDE})
  target_link_libraries(videocrypt-test PRIVATE osyrframe)
  add_executable(vp8-test tests/vp8_test.cpp)
  target_link_libraries(vp8-test PRIVATE osyrframe)
endif()
