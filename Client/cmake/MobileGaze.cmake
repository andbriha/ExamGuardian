# Keep the optional runtime separate from the Qt deployment. Never fetch at exam time.
option(EXAMGUARDIAN_MOBILEGAZE "Build local MobileGaze and palm detection support on x86-64" ON)
if(NOT EXAMGUARDIAN_MOBILEGAZE OR NOT CMAKE_SIZEOF_VOID_P EQUAL 8 OR
   NOT CMAKE_SYSTEM_PROCESSOR MATCHES "^(AMD64|amd64|x86_64|X86_64)$")
    return()
endif()
if(WIN32)
    set(ort_package onnxruntime-win-x64-1.22.0)
    set(ort_extension zip)
    set(ort_hash 174c616efc0271194488642a72f1a514e01487da4dfe84c49296d66e40ebe0da)
    set(ort_lib onnxruntime.dll)
elseif(CMAKE_SYSTEM_NAME STREQUAL "Linux")
    set(ort_package onnxruntime-linux-x64-1.22.0)
    set(ort_extension tgz)
    set(ort_hash 8344d55f93d5bc5021ce342db50f62079daf39aaafb5d311a451846228be49b3)
    set(ort_lib libonnxruntime.so.1.22.0)
else()
    return()
endif()

set(ort_archive "${ort_package}.${ort_extension}")
set(ort_root "${CMAKE_CURRENT_BINARY_DIR}/_deps/${ort_package}")
if(NOT EXISTS "${ort_root}/lib/${ort_lib}")
    file(MAKE_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/_deps")
    file(DOWNLOAD "https://github.com/microsoft/onnxruntime/releases/download/v1.22.0/${ort_archive}"
        "${ort_root}.${ort_extension}" EXPECTED_HASH SHA256=${ort_hash} TLS_VERIFY ON TIMEOUT 180)
    execute_process(COMMAND "${CMAKE_COMMAND}" -E tar xf "${ort_archive}"
        WORKING_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/_deps" RESULT_VARIABLE result)
    if(result)
        message(FATAL_ERROR "Could not unpack ONNX Runtime")
    endif()
endif()
file(SHA256 "${CMAKE_CURRENT_SOURCE_DIR}/assets/gaze/mobilegaze.onnx" gaze_digest)
if(NOT gaze_digest STREQUAL "7367559b5d95ca3d74d85cb117b38ccd6bb0f0ca5eb0311ecef4129baa9b8fbc")
    message(FATAL_ERROR "MobileGaze weights do not match the pinned model")
endif()
file(SHA256 "${CMAKE_CURRENT_SOURCE_DIR}/assets/gaze/palm.onnx" palm_digest)
if(NOT palm_digest STREQUAL "78ff51c38496b7fc8b8ebdb6cc8c1abb02fa6c38427c6848254cdaba57fcce7c")
    message(FATAL_ERROR "Palm weights do not match the pinned model")
endif()
target_include_directories(appClient SYSTEM PRIVATE "${ort_root}/include")
target_compile_definitions(appClient PRIVATE EG_MOBILEGAZE)
qt_add_resources(appClient gaze_model PREFIX "/gaze" BASE "assets/gaze" FILES assets/gaze/mobilegaze.onnx assets/gaze/palm.onnx)
add_custom_command(TARGET appClient POST_BUILD
    COMMAND ${CMAKE_COMMAND} -E make_directory "$<TARGET_FILE_DIR:appClient>/gaze"
    COMMAND ${CMAKE_COMMAND} -E copy_if_different "${ort_root}/lib/${ort_lib}" "${ort_root}/LICENSE"
        "${ort_root}/ThirdPartyNotices.txt" "${CMAKE_CURRENT_SOURCE_DIR}/assets/gaze/NOTICE.txt"
        "${CMAKE_CURRENT_SOURCE_DIR}/assets/gaze/LICENSE.txt" "$<TARGET_FILE_DIR:appClient>/gaze")
