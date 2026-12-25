cmake_minimum_required(VERSION 3.21)

project(DoroCollision VERSION 1.3.3 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

find_package(CommonLibSSE CONFIG REQUIRED)

add_library(${PROJECT_NAME} SHARED src/main.cpp)
set(DORO_VENDOR_INCLUDE "" CACHE PATH "Optional include directory for CommonLibSSE dependencies")
if (DORO_VENDOR_INCLUDE)
    target_include_directories(${PROJECT_NAME} PRIVATE "${DORO_VENDOR_INCLUDE}")
endif()
target_compile_definitions(${PROJECT_NAME} PRIVATE NOMINMAX)
target_link_libraries(${PROJECT_NAME} PRIVATE CommonLibSSE::CommonLibSSE)

if (MSVC)
    target_compile_options(${PROJECT_NAME} PRIVATE /EHsc)
endif()

set(DORO_XWIN_ROOT "" CACHE PATH "Optional xwin sysroot used for WSL cross-linking")
if (DORO_XWIN_ROOT AND EXISTS "${DORO_XWIN_ROOT}")
    file(GLOB msvc_versions LIST_DIRECTORIES true RELATIVE "${DORO_XWIN_ROOT}/VC/Tools/MSVC" "${DORO_XWIN_ROOT}/VC/Tools/MSVC/*")
    file(GLOB sdk_versions LIST_DIRECTORIES true RELATIVE "${DORO_XWIN_ROOT}/Windows Kits/10/Lib" "${DORO_XWIN_ROOT}/Windows Kits/10/Lib/*")
    list(SORT msvc_versions)
    list(SORT sdk_versions)
    list(LENGTH msvc_versions msvc_count)
    list(LENGTH sdk_versions sdk_count)
    if (msvc_count GREATER 0 AND sdk_count GREATER 0)
        list(GET msvc_versions -1 msvc_ver)
        list(GET sdk_versions -1 sdk_ver)
        target_link_options(${PROJECT_NAME} PRIVATE
            "/LIBPATH:${DORO_XWIN_ROOT}/VC/Tools/MSVC/${msvc_ver}/lib/x86_64"
            "/LIBPATH:${DORO_XWIN_ROOT}/Windows Kits/10/Lib/${sdk_ver}/um/x86_64"
            "/LIBPATH:${DORO_XWIN_ROOT}/Windows Kits/10/Lib/${sdk_ver}/ucrt/x86_64"
        )
    endif()
endif()
