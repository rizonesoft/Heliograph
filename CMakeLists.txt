cmake_minimum_required(VERSION 4.0)
project(Heliograph LANGUAGES C)
include("${IMPOSSIBLE_SDK_DIR}/cmake/ImpossibleSDK.cmake")
include_directories(engine)
set(STORE engine/base.c engine/cache.c engine/store.c engine/archive.c)
set(CORE ${STORE} engine/given.c engine/json.c engine/jsonread.c engine/place.c engine/watch.c engine/feed.c engine/wiring.c engine/helio.c)

# helio version names the version of app.json and the wiring version helio setup writes (wiring 1 is every folder wired
# before helio.conf had a wiring line).
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${CMAKE_SOURCE_DIR}/app.json")
file(READ "${CMAKE_SOURCE_DIR}/app.json" app_json)
string(JSON HELIO_VERSION GET "${app_json}" version)
if(NOT HELIO_VERSION MATCHES "^[0-9A-Za-z.+-]+$")
    message(FATAL_ERROR "app.json: version must be letters, digits, dots, pluses and dashes, not '${HELIO_VERSION}'")
endif()
set(HELIO_WIRING 2)
set(VERSION_DEFINITIONS "HELIO_VERSION=\"${HELIO_VERSION}\"" "HELIO_WIRING=${HELIO_WIRING}")

impossible_add_program(helio CONSOLE TIER 0 SOURCES src/main.c src/plat_windows.c src/helio.rc ${CORE})
set_source_files_properties(src/helio.rc PROPERTIES OBJECT_DEPENDS "${CMAKE_SOURCE_DIR}/brand/icon.ico")
impossible_add_program(racer CONSOLE TIER 0 SOURCES tests/racer.c tests/racer_windows.c src/plat_windows.c ${CORE})
impossible_add_program(jsonread_check CONSOLE TIER 0 SOURCES tests/jsonread_check.c src/plat_windows.c engine/base.c engine/json.c engine/jsonread.c)
target_compile_definitions(helio PRIVATE ${VERSION_DEFINITIONS})
target_compile_definitions(racer PRIVATE HELIO_TEST_HOOKS ${VERSION_DEFINITIONS})
target_compile_definitions(jsonread_check PRIVATE ${VERSION_DEFINITIONS})

# helio with faults planted in the file calls of the SDK, for WindowsStorage in tests/test_helio.py. It never ships:
# ImpossibleFileTest marks it, and the SDK refuses a build folder that holds a marked program, so it has a folder of its
# own beside that one.
add_executable(storage_faults tests/storage_faults.c src/plat_windows.c ${CORE})
set_target_properties(storage_faults PROPERTIES RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}-tests")
target_compile_definitions(storage_faults PRIVATE ${VERSION_DEFINITIONS})
target_compile_options(storage_faults PRIVATE -std=c23 -ffunction-sections -fdata-sections -nostdlib -fno-builtin)
target_link_options(storage_faults PRIVATE -nostdlib -Wl,--gc-sections -Wl,-u,impossible_start -Wl,-e,impossible_start -Wl,--subsystem,console)
target_link_libraries(storage_faults PRIVATE ImpossibleFileTest)

# WSL sessions use the native program, so they never wait for WSL's bridge to Windows.
if(CMAKE_HOST_SYSTEM_NAME STREQUAL "Linux")
    file(GLOB headers CONFIGURE_DEPENDS engine/*.h)
    function(add_linux_program name)
        set(program "${CMAKE_BINARY_DIR}/linux/${name}")
        set(sources)
        set(extra_flags)
        foreach(definition IN LISTS VERSION_DEFINITIONS)
            list(APPEND extra_flags "-D${definition}")
        endforeach()
        if(name STREQUAL "racer")
            list(APPEND extra_flags -DHELIO_TEST_HOOKS)
        endif()
        foreach(source IN LISTS ARGN)
            list(APPEND sources "${CMAKE_SOURCE_DIR}/${source}")
        endforeach()
        add_custom_command(OUTPUT "${program}"
            COMMAND "${CMAKE_COMMAND}" -E make_directory "${CMAKE_BINARY_DIR}/linux"
            COMMAND cc -std=gnu23 -O2 -Wall -Wextra -Werror -fstack-protector-strong -D_FORTIFY_SOURCE=2
                ${extra_flags} -I "${CMAKE_SOURCE_DIR}/engine" ${sources} -o "${program}"
            DEPENDS ${sources} ${headers} VERBATIM)
        add_custom_target(${name}-linux ALL DEPENDS "${program}")
    endfunction()
    add_linux_program(helio src/main_linux.c src/plat_linux.c ${CORE})
    add_linux_program(racer tests/racer.c tests/racer_linux.c src/plat_linux.c ${CORE})
    add_linux_program(jsonread_check tests/jsonread_check.c src/plat_linux.c engine/base.c engine/json.c engine/jsonread.c)
endif()
