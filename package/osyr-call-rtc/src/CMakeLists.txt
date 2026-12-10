# osyr-call-rtc: the media helper of OSYR private calls (docs/CALLS-PLAN.md 4.3.1).
# Needs libdatachannel (with media), OpenSSL 3, libopus, nlohmann/json and, for real devices, libpulse-simple
# (PipeWire's pipewire-pulse on OSYR). -DOSYR_RTC_TESTS=ON builds the unit tests (framecrypt-test, playout-test, rtp-test).
cmake_minimum_required(VERSION 3.16)
project(osyr-call-rtc CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()

option(OSYR_RTC_PULSE "PulseAudio/PipeWire microphone and loudspeaker" ON)
option(OSYR_RTC_TESTS "Build the unit tests" OFF)
set(OSYR_RTC_VERSION "0.1.0" CACHE STRING "Version printed by --version")

find_package(LibDataChannel REQUIRED)
find_package(OpenSSL 3 REQUIRED)
find_package(Threads REQUIRED)
find_package(PkgConfig REQUIRED)
pkg_check_modules(OPUS REQUIRED IMPORTED_TARGET opus)
find_path(NLOHMANN_JSON_INCLUDE nlohmann/json.hpp REQUIRED)

add_library(osyrframe STATIC framecrypt.cpp playout.cpp)
target_include_directories(osyrframe PUBLIC ${CMAKE_CURRENT_SOURCE_DIR})
target_link_libraries(osyrframe PUBLIC OpenSSL::Crypto PkgConfig::OPUS Threads::Threads)
target_compile_options(osyrframe PRIVATE -Wall -Wextra)

add_executable(osyr-call-rtc main.cpp audio.cpp wipeheap.cpp)
target_include_directories(osyr-call-rtc PRIVATE ${NLOHMANN_JSON_INCLUDE})
target_compile_definitions(osyr-call-rtc PRIVATE OSYR_RTC_VERSION="${OSYR_RTC_VERSION}")
target_compile_options(osyr-call-rtc PRIVATE -Wall -Wextra)
target_link_libraries(osyr-call-rtc PRIVATE osyrframe LibDataChannel::LibDataChannel OpenSSL::Crypto)
if(OSYR_RTC_PULSE)
  pkg_check_modules(PULSE REQUIRED IMPORTED_TARGET libpulse-simple)
  target_compile_definitions(osyr-call-rtc PRIVATE OSYR_RTC_PULSE)
  target_link_libraries(osyr-call-rtc PRIVATE PkgConfig::PULSE)
endif()
install(TARGETS osyr-call-rtc RUNTIME DESTINATION bin)

if(OSYR_RTC_TESTS)
  add_executable(framecrypt-test tests/framecrypt_test.cpp)
  target_include_directories(framecrypt-test PRIVATE ${NLOHMANN_JSON_INCLUDE})
  target_link_libraries(framecrypt-test PRIVATE osyrframe)
  add_executable(rtp-test tests/rtp_test.cpp)
  target_include_directories(rtp-test PRIVATE ${CMAKE_CURRENT_SOURCE_DIR})
  add_executable(playout-test tests/playout_test.cpp)
  target_link_libraries(playout-test PRIVATE osyrframe)
endif()
