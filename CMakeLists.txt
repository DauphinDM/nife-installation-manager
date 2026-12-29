cmake_minimum_required(VERSION 3.20)
project(nife_installation_manager LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

find_package(PkgConfig QUIET)
if(PkgConfig_FOUND)
    pkg_check_modules(MANAGER QUIET IMPORTED_TARGET libcurl>=7.85 libarchive glib-2.0 json-c>=0.15)
endif()
if(NOT MANAGER_FOUND)
    message(FATAL_ERROR "nifeinstall helper needs libcurl, libarchive, GLib and json-c development packages")
endif()
find_package(Threads REQUIRED)

add_library(nifeinstall SHARED native/installer/nifeinstall.cpp)
target_include_directories(nifeinstall PRIVATE native/installer)
target_compile_features(nifeinstall PRIVATE cxx_std_20)
target_compile_options(nifeinstall PRIVATE -Wall -Wextra -Wpedantic)
target_link_libraries(nifeinstall PRIVATE PkgConfig::MANAGER Threads::Threads)
set_target_properties(nifeinstall PROPERTIES
    OUTPUT_NAME nifeinstall
    PREFIX "lib"
    CXX_EXTENSIONS OFF
    CXX_VISIBILITY_PRESET hidden
    VISIBILITY_INLINES_HIDDEN YES
)
if(CMAKE_CXX_COMPILER_ID MATCHES "^(GNU|Clang)$")
    target_link_options(nifeinstall PRIVATE
        "-Wl,--version-script=${CMAKE_CURRENT_SOURCE_DIR}/native/installer/nifeinstall.map"
        "-Wl,--exclude-libs,ALL"
    )
endif()

set(NIFEINSTALL_STAGE_DIR "${CMAKE_BINARY_DIR}/share/nife/native/linux-x64")
add_custom_command(TARGET nifeinstall POST_BUILD
    COMMAND ${CMAKE_COMMAND} -E make_directory "${NIFEINSTALL_STAGE_DIR}"
    COMMAND ${CMAKE_COMMAND} -E copy_if_different
        "$<TARGET_FILE:nifeinstall>" "${NIFEINSTALL_STAGE_DIR}/libnifeinstall.so"
    COMMENT "Staging libnifeinstall.so"
    VERBATIM
)
