cmake_minimum_required(VERSION 3.20)

if(NOT DEFINED ECOS_PROJECT_CONFIG OR ECOS_PROJECT_CONFIG STREQUAL "")
    message(FATAL_ERROR "ECOS_PROJECT_CONFIG must name the generated project CMake file")
endif()
if(NOT EXISTS "${ECOS_PROJECT_CONFIG}")
    message(FATAL_ERROR "Generated project CMake file does not exist: ${ECOS_PROJECT_CONFIG}")
endif()
include("${ECOS_PROJECT_CONFIG}")

if(CMAKE_PROJECT_NAME)
    enable_language(ASM)
else()
    project(ecos_ysyx_2512_2 LANGUAGES C ASM)
endif()

set(SOC_ROOT "${CMAKE_CURRENT_LIST_DIR}")
include("${SOC_ROOT}/../ysyx-2512-common/cmake/firmware.cmake")
