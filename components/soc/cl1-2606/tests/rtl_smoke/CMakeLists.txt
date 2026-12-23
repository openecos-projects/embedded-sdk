cmake_minimum_required(VERSION 3.20)
project(ecos_cl1_2606_rtl_smoke LANGUAGES C)

if(NOT DEFINED ECOS_TARGET_DIR OR ECOS_TARGET_DIR STREQUAL "")
    message(FATAL_ERROR "ECOS_TARGET_DIR must point to the selected SDK Target")
endif()

# Keep the heap below the simulator's stage/result words at 0x01803fec/f0.
add_link_options("-Wl,--defsym=__rtl_mailbox=0x01803fe0")
include("${ECOS_TARGET_DIR}/CMakeLists.txt")
