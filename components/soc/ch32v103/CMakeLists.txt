cmake_minimum_required(VERSION 3.20)

if(NOT DEFINED ECOS_PROJECT_CONFIG OR ECOS_PROJECT_CONFIG STREQUAL "")
    message(FATAL_ERROR "ECOS_PROJECT_CONFIG must name the generated project CMake file")
endif()
if(NOT EXISTS "${ECOS_PROJECT_CONFIG}")
    message(FATAL_ERROR "Generated project CMake file does not exist: ${ECOS_PROJECT_CONFIG}")
endif()
include("${ECOS_PROJECT_CONFIG}")

# CMake preserves CMAKE_PROJECT_NAME in the build cache on reconfigure, even
# before this Target has called project().  Test the language state instead of
# using the project name; otherwise a second build can lose the C linker
# language and fail with "cannot determine linker language".
if(NOT CMAKE_C_COMPILER_LOADED)
    project(ecos_ch32v103 LANGUAGES C ASM)
else()
    if(NOT CMAKE_ASM_COMPILER_LOADED)
        enable_language(ASM)
    endif()
endif()

if(NOT DEFINED FIRMWARE_NAME OR FIRMWARE_NAME STREQUAL "")
    if(DEFINED CONFIG_FIRMWARE_NAME AND NOT CONFIG_FIRMWARE_NAME STREQUAL "")
        set(FIRMWARE_NAME "${CONFIG_FIRMWARE_NAME}")
    else()
        set(FIRMWARE_NAME "retrosoc_fw")
    endif()
endif()
set(FIRMWARE_NAME "${FIRMWARE_NAME}" CACHE STRING "Firmware output name")
set(SOC_ROOT "${CMAKE_CURRENT_LIST_DIR}")
set(OUTPUT_DIR "${CMAKE_BINARY_DIR}")

if(NOT ECOS_APP_SOURCES)
    message(FATAL_ERROR "The resolved project contains no application sources")
endif()
if(NOT ECOS_TARGET_SOURCES)
    message(FATAL_ERROR "The resolved project contains no Target sources")
endif()
if(NOT ECOS_LINKER_SCRIPT OR NOT EXISTS "${ECOS_LINKER_SCRIPT}")
    message(FATAL_ERROR "The resolved project linker script is invalid: ${ECOS_LINKER_SCRIPT}")
endif()

add_library(ecos_build_options INTERFACE)
target_compile_features(ecos_build_options INTERFACE c_std_11)
target_include_directories(ecos_build_options INTERFACE
    "${ECOS_GENERATED_INCLUDE_DIR}"
)
target_compile_options(ecos_build_options INTERFACE
    -Wall
    -Wextra
    -march=rv32imac_zicsr_zifencei
    -mabi=ilp32
    -nostdlib
    -ffreestanding
    -fno-builtin
    -msmall-data-limit=0
    -fdata-sections
    -ffunction-sections
)
if(DEFINED CONFIG_BUILD_OPT_FLAGS AND NOT CONFIG_BUILD_OPT_FLAGS STREQUAL "")
    target_compile_options(ecos_build_options INTERFACE "${CONFIG_BUILD_OPT_FLAGS}")
else()
    target_compile_options(ecos_build_options INTERFACE -Os)
endif()
if(CONFIG_BUILD_DEBUG STREQUAL "y")
    target_compile_options(ecos_build_options INTERFACE -g)
endif()
target_compile_options(ecos_build_options INTERFACE
    "$<$<COMPILE_LANGUAGE:C>:-include>"
    "$<$<COMPILE_LANGUAGE:C>:${ECOS_CONFIG_HEADER}>"
)
target_compile_definitions(ecos_build_options INTERFACE ECOS_SOC_CH32V103=1)
# Interrupt-capable builds use ordinary RV32 software-context handlers;
# no WCH private fast-interrupt compiler attributes or hardware stacking.

set(_ecos_component_include_dirs)
foreach(_ecos_component_key IN LISTS ECOS_COMPONENT_KEYS)
    list(APPEND _ecos_component_include_dirs
        ${ECOS_COMPONENT_${_ecos_component_key}_INCLUDE_DIRS}
    )
endforeach()
list(REMOVE_DUPLICATES _ecos_component_include_dirs)

add_library(ecos_target_objects OBJECT
    ${ECOS_TARGET_SOURCES}
    ${ECOS_TARGET_CAPABILITY_SOURCES}
)
target_include_directories(ecos_target_objects PRIVATE
    ${ECOS_TARGET_INCLUDE_DIRS}
    ${ECOS_TARGET_CAPABILITY_INCLUDE_DIRS}
    ${_ecos_component_include_dirs}
)
target_link_libraries(ecos_target_objects PRIVATE ecos_build_options)

add_executable(firmware
    ${ECOS_APP_SOURCES}
    $<TARGET_OBJECTS:ecos_target_objects>
)
set_target_properties(firmware PROPERTIES
    OUTPUT_NAME "${FIRMWARE_NAME}"
    SUFFIX ".elf"
)
target_include_directories(firmware PRIVATE ${ECOS_APP_INCLUDE_DIRS})
target_compile_definitions(firmware PRIVATE ${ECOS_APP_DEFINES})
target_link_libraries(firmware PRIVATE ecos_build_options)

include("${CMAKE_CURRENT_LIST_DIR}/../cmake/components.cmake")
ecos_link_components(firmware)

set(MAP_FILE "${OUTPUT_DIR}/${FIRMWARE_NAME}.map")
target_link_options(firmware PRIVATE
    -nostdlib
    -march=rv32imac_zicsr_zifencei
    -mabi=ilp32
    "-Wl,-e,_start"
    "-Wl,-m,elf32lriscv"
    "-Wl,-z,noexecstack"
    "-Wl,--no-relax"
    "-Wl,--build-id=none"
    "-Wl,-T,${ECOS_LINKER_SCRIPT}"
    "-Wl,--gc-sections"
    "-Wl,-Map,${MAP_FILE}"
)
set_property(TARGET firmware APPEND PROPERTY LINK_DEPENDS
    "${ECOS_LINKER_SCRIPT}"
    "${SOC_ROOT}/cmake/generate_outputs.cmake"
)

add_custom_command(TARGET firmware POST_BUILD
    COMMAND "${CMAKE_COMMAND}"
        "-DINPUT_ELF=$<TARGET_FILE:firmware>"
        "-DOUTPUT_DIR=${OUTPUT_DIR}"
        "-DFIRMWARE_NAME=${FIRMWARE_NAME}"
        "-DOBJCOPY=${CMAKE_OBJCOPY}"
        "-DOBJDUMP=${CMAKE_OBJDUMP}"
        "-DSIZE_TOOL=${CMAKE_SIZE}"
        -P "${SOC_ROOT}/cmake/generate_outputs.cmake"
    BYPRODUCTS
        "${MAP_FILE}"
        "${OUTPUT_DIR}/${FIRMWARE_NAME}.bin"
        "${OUTPUT_DIR}/${FIRMWARE_NAME}.hex"
        "${OUTPUT_DIR}/${FIRMWARE_NAME}.txt"
        "${OUTPUT_DIR}/${FIRMWARE_NAME}.size"
    VERBATIM
)

set(CMAKE_EXPORT_COMPILE_COMMANDS ON)
