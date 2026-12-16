# Component targets share one link contract across all SoC entry points.
function(ecos_link_components app_target)
    # Keep __FILE__ useful without embedding host-specific absolute paths.
    if(ECOS_SDK_ROOT AND ECOS_PROJECT_ROOT)
        target_compile_options(ecos_build_options INTERFACE
            "-fmacro-prefix-map=${ECOS_SDK_ROOT}/=sdk/"
            "-fmacro-prefix-map=${ECOS_PROJECT_ROOT}/=project/"
        )
    endif()

    foreach(_ecos_component_key IN LISTS ECOS_COMPONENT_KEYS)
        set(_ecos_component_target "ecos_component_${_ecos_component_key}")
        if(ECOS_COMPONENT_${_ecos_component_key}_SOURCES)
            add_library(${_ecos_component_target} STATIC
                ${ECOS_COMPONENT_${_ecos_component_key}_SOURCES}
            )
            target_include_directories(${_ecos_component_target} PUBLIC
                ${ECOS_COMPONENT_${_ecos_component_key}_INCLUDE_DIRS}
            )
            target_compile_definitions(${_ecos_component_target} PUBLIC
                ${ECOS_COMPONENT_${_ecos_component_key}_DEFINES}
            )
            target_link_libraries(${_ecos_component_target} PRIVATE ecos_build_options)
        else()
            add_library(${_ecos_component_target} INTERFACE)
            target_include_directories(${_ecos_component_target} INTERFACE
                ${ECOS_COMPONENT_${_ecos_component_key}_INCLUDE_DIRS}
            )
            target_compile_definitions(${_ecos_component_target} INTERFACE
                ${ECOS_COMPONENT_${_ecos_component_key}_DEFINES}
            )
        endif()
        if(ECOS_COMPONENT_${_ecos_component_key}_CMAKE_TARGET)
            add_library(
                "${ECOS_COMPONENT_${_ecos_component_key}_CMAKE_TARGET}"
                ALIAS
                ${_ecos_component_target}
            )
        endif()
    endforeach()
    foreach(_ecos_component_key IN LISTS ECOS_COMPONENT_KEYS)
        set(_ecos_component_target "ecos_component_${_ecos_component_key}")
        if(ECOS_COMPONENT_${_ecos_component_key}_SOURCES)
            set(_ecos_component_scope PUBLIC)
        else()
            set(_ecos_component_scope INTERFACE)
        endif()
        foreach(_ecos_dependency_key IN LISTS ECOS_COMPONENT_${_ecos_component_key}_DEPENDENCIES)
            target_link_libraries(${_ecos_component_target} ${_ecos_component_scope}
                "ecos_component_${_ecos_dependency_key}"
            )
        endforeach()
        foreach(_ecos_dependency_key IN LISTS ECOS_COMPONENT_${_ecos_component_key}_PRIVATE_DEPENDENCIES)
            if(ECOS_COMPONENT_${_ecos_component_key}_SOURCES)
                set(_ecos_private_scope PRIVATE)
            else()
                set(_ecos_private_scope INTERFACE)
            endif()
            target_link_libraries(${_ecos_component_target} ${_ecos_private_scope}
                "ecos_component_${_ecos_dependency_key}"
            )
        endforeach()
    endforeach()
    foreach(_ecos_component_key IN LISTS ECOS_COMPONENT_ROOT_KEYS)
        target_link_libraries(${app_target} PRIVATE "ecos_component_${_ecos_component_key}")
    endforeach()
endfunction()
