cmake_minimum_required(VERSION 3.16)

project(Client VERSION 0.1 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD_REQUIRED ON)

set(EXAMGUARDIAN_FLAVOR "development" CACHE STRING "Client environment: development or production")
set_property(CACHE EXAMGUARDIAN_FLAVOR PROPERTY STRINGS development production)
if(NOT EXAMGUARDIAN_FLAVOR MATCHES "^(development|production)$")
    message(FATAL_ERROR "EXAMGUARDIAN_FLAVOR must be development or production")
endif()

find_package(Qt6 REQUIRED COMPONENTS Quick Concurrent Multimedia Network)

qt_standard_project_setup(REQUIRES 6.8)

qt_add_library(answer_sync STATIC src/network/answer_sync.cpp src/network/answer_sync.h)
target_link_libraries(answer_sync PUBLIC Qt6::Network)
target_include_directories(answer_sync PUBLIC src/network)

qt_add_executable(appClient
    src/main.cpp
)

qt_add_resources(appClient brand PREFIX "/brand" BASE "assets/brand"
    FILES assets/brand/favicon.png assets/brand/logo-dark.png)
if(WIN32)
    target_sources(appClient PRIVATE assets/brand/app.rc)
    set_source_files_properties(assets/brand/app.rc PROPERTIES INCLUDE_DIRECTORIES "${CMAKE_CURRENT_SOURCE_DIR}/assets/brand")
endif()

set(client_main_qml "qml/Main.qml")
set(client_process_qml "qml/screens/ProcessCheckScreen.qml")
if(EXAMGUARDIAN_FLAVOR STREQUAL "production")
    # Produce resource variants with no development policy lookup or override branches.
    file(READ "${CMAKE_CURRENT_SOURCE_DIR}/qml/Main.qml" production_main)
    string(REGEX REPLACE "    function bypass[^\n]*\n" "" production_main "${production_main}")
    string(REPLACE " && !bypass(\"focusEnforcement\")" "" production_main "${production_main}")
    string(REPLACE "        if (!bypass(\"focusEnforcement\")) {\n            mainWindow.flags = Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint\n            mainWindow.showFullScreen()\n        }" "        mainWindow.flags = Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint\n        mainWindow.showFullScreen()" production_main "${production_main}")
    file(READ "${CMAKE_CURRENT_SOURCE_DIR}/qml/screens/ProcessCheckScreen.qml" production_process)
    string(REPLACE [=[text: (typeof DevVM !== "undefined" && DevVM.active.length) ? "DEV — blocking overridden. Review the detected findings above." : "Environment checks passed. Continue to the exam rules."]=] [=[text: "Environment checks passed. Continue to the exam rules."]=] production_process "${production_process}")
    if(production_main MATCHES "DevVM|bypass\\(" OR production_process MATCHES "DevVM")
        message(FATAL_ERROR "A development override remains in the production QML resource.")
    endif()
    file(MAKE_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/production-qml")
    set(client_main_qml "${CMAKE_CURRENT_BINARY_DIR}/production-qml/Main.qml")
    set(client_process_qml "${CMAKE_CURRENT_BINARY_DIR}/production-qml/ProcessCheckScreen.qml")
    file(WRITE "${client_main_qml}" "${production_main}")
    file(WRITE "${client_process_qml}" "${production_process}")
    set_source_files_properties("${client_main_qml}" PROPERTIES QT_RESOURCE_ALIAS "qml/Main.qml")
    set_source_files_properties("${client_process_qml}" PROPERTIES QT_RESOURCE_ALIAS "qml/screens/ProcessCheckScreen.qml")
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS qml/Main.qml qml/screens/ProcessCheckScreen.qml)
endif()

set(recording_sources
    src/network/core_api_client.h
    src/network/core_api_client.cpp
    src/network/recordings/upload_store.h
    src/network/recordings/upload_store.cpp
    src/network/recordings/recording_recovery.h
    src/network/recordings/recording_recovery.cpp
)

set(catalog_sources
    src/network/exams/exam_catalog.cpp
    src/network/exams/exam_catalog.h
    src/network/exams/interruption_client.cpp
    src/network/exams/interruption_client.h
)

set(exam_sources
    src/viewmodels/listening_player.cpp
    src/viewmodels/listening_player.h
    src/viewmodels/exam_viewmodel.cpp
    src/viewmodels/exam_viewmodel.h
    ${catalog_sources}
    src/network/auth_service.cpp
    src/network/auth_service.h
    src/system/input_blocker.cpp
    src/system/input_blocker.h
)

set(inference_sources
    src/media/frame_encoder.cpp
    src/media/frame_encoder.h
    src/network/ml_api_client.h
    src/network/ml_api_client.cpp
    src/network/inference/inference_transport.h
    src/network/inference/continuous_analysis_client.h
    src/network/inference/continuous_analysis_client.cpp
    src/network/inference/verification_client.h
    src/network/inference/verification_client.cpp
)

qt_add_qml_module(appClient
    URI Client
    VERSION 0.1
    QML_FILES
        ${client_main_qml}
        qml/session/ExamEntryStack.qml
        qml/session/ExamCapture.qml
        qml/session/ExamSession.qml
        qml/session/RecordingStream.qml
        qml/session/EnvironmentMonitor.qml
        qml/screens/AppIcon.qml
        qml/screens/AppButton.qml
        qml/screens/StageHeading.qml
        qml/screens/AnswerCard.qml
        qml/screens/LoginScreen.qml
        qml/screens/ExamSelectionScreen.qml
        qml/screens/SetupCheckDialog.qml
        qml/screens/CameraCheckDialog.qml
        qml/screens/CameraPreview.qml
        qml/screens/AgreementScreen.qml
        ${client_process_qml}
        qml/screens/GazeMath.js
        qml/screens/GazeCalibration.qml
        qml/screens/QuestionTimeline.qml
        qml/screens/GazeTimeline.qml
        qml/screens/DeskCheck.qml
        qml/screens/MediaCheckScreen.qml
        qml/screens/Scratchpad.qml
        qml/screens/InteractionFields.qml
        qml/screens/ExamScreen.qml
    SOURCES
        src/media/gaze_worker.cpp
        src/media/gaze_worker.h
        src/media/local_onnx_model.h
        src/media/desk_analysis.h
        src/media/desk_analysis.cpp
        src/media/palm_detector.cpp
        src/media/mobile_gaze.cpp
        src/media/mobile_gaze.h
        src/media/setup_hardware_probe.h
        src/media/setup_hardware_probe.cpp
        src/media/exam_audio_session.h
        src/media/exam_audio_session.cpp
        src/core/audio_capture.h
        src/core/pronunciation_player.h
        src/core/camera_policy.h
        src/core/media_validator.h
        src/core/media_validator.cpp
        src/system/process_scanner.h
        src/system/process_scanner.cpp
        src/system/environment_detector.h
        src/system/environment_detector.cpp
        src/system/vm_windows.cpp
        src/system/vm_windows.h
        src/system/smbios_parser.h
        src/system/vm_policy.h
        ${inference_sources}
        ${recording_sources}
        src/viewmodels/process_viewmodel.h
        src/viewmodels/process_viewmodel.cpp
        src/viewmodels/media_viewmodel.h
        src/viewmodels/media_viewmodel.cpp
        src/network/exams/manual_admission_client.h
        src/network/exams/manual_admission_client.cpp
        ${exam_sources}
)

target_include_directories(appClient PRIVATE
    src
    src/core
    src/system
    src/network
    src/media
    src/viewmodels
)

include(cmake/MobileGaze.cmake)

qt_add_resources(appClient pronunciation PREFIX "/pronunciation" BASE "assets/pronunciation"
    FILES assets/pronunciation/MA.wav assets/pronunciation/MI.wav assets/pronunciation/MU.wav)

set_target_properties(appClient PROPERTIES
    MACOSX_BUNDLE_BUNDLE_VERSION ${PROJECT_VERSION}
    MACOSX_BUNDLE_SHORT_VERSION_STRING ${PROJECT_VERSION_MAJOR}.${PROJECT_VERSION_MINOR}
    MACOSX_BUNDLE TRUE
    WIN32_EXECUTABLE TRUE
)


target_link_libraries(appClient
    PRIVATE answer_sync Qt6::Quick Qt6::Concurrent Qt6::Multimedia Qt6::Network
)

if(WIN32)
    target_link_libraries(appClient PRIVATE user32 version setupapi advapi32 crypt32 wintrust wtsapi32)
endif()

include(GNUInstallDirs)
option(EXAMGUARDIAN_BUILD_TESTS "Build disk queue contract tests" OFF)
option(EXAMGUARDIAN_REHEARSAL "Enable the isolated Qt rehearsal driver" OFF)
if(EXAMGUARDIAN_REHEARSAL)
    if(NOT EXAMGUARDIAN_BUILD_TESTS OR NOT EXAMGUARDIAN_FLAVOR STREQUAL "development")
        message(FATAL_ERROR "The rehearsal driver requires a development test build.")
    endif()
    target_sources(appClient PRIVATE tests/rehearsal.cpp)
    target_compile_definitions(appClient PRIVATE EXAMGUARDIAN_REHEARSAL)
    set_target_properties(appClient PROPERTIES WIN32_EXECUTABLE FALSE)
endif()
if(EXAMGUARDIAN_BUILD_TESTS)
    enable_testing()
    add_executable(pcm_resampler_test tests/pcm_resampler_test.cpp)
    target_include_directories(pcm_resampler_test PRIVATE src/core)
    add_test(NAME pcm_resampling COMMAND pcm_resampler_test)
    find_package(Qt6 REQUIRED COMPONENTS Test QuickTest)
    qt_add_executable(exam_session_test tests/exam_session_test.cpp)
    target_link_libraries(exam_session_test PRIVATE Qt6::QuickTest Qt6::Multimedia)
    add_test(NAME exam_recording_lifecycle COMMAND exam_session_test -input "${CMAKE_CURRENT_SOURCE_DIR}/tests/session")
    add_test(NAME camera_preflight COMMAND exam_session_test -input "${CMAKE_CURRENT_SOURCE_DIR}/tests/cameras")
    qt_add_executable(desk_frame_test tests/desk_frame_test.cpp src/media/desk_analysis.cpp src/media/palm_detector.cpp)
    target_include_directories(desk_frame_test PRIVATE src/media)
    target_link_libraries(desk_frame_test PRIVATE Qt6::Test Qt6::Gui)
    add_test(NAME desk_framing COMMAND desk_frame_test)
    set_tests_properties(camera_preflight PROPERTIES ENVIRONMENT "QT_QPA_PLATFORM=offscreen;QT_QUICK_BACKEND=software")
    set_tests_properties(exam_recording_lifecycle PROPERTIES ENVIRONMENT "QT_QPA_PLATFORM=offscreen")

    qt_add_executable(continuous_frame_test tests/continuous_frame_test.cpp
        ${inference_sources})
    target_compile_definitions(continuous_frame_test PRIVATE EXAMGUARDIAN_TEST_LOOPBACK)
    target_include_directories(continuous_frame_test PRIVATE src/network src/media)
    target_link_libraries(continuous_frame_test PRIVATE Qt6::Test Qt6::Multimedia Qt6::Concurrent Qt6::Network)
    add_test(NAME continuous_frame_delivery COMMAND continuous_frame_test)
    qt_add_executable(server_connection_policy_test tests/server_connection_policy_test.cpp)
    target_include_directories(server_connection_policy_test PRIVATE src/network)
    target_link_libraries(server_connection_policy_test PRIVATE Qt6::Test Qt6::Network)
    if(WIN32)
        target_link_libraries(server_connection_policy_test PRIVATE crypt32)
    endif()
    add_test(NAME server_connection_policy COMMAND server_connection_policy_test)
    qt_add_executable(listening_player_test tests/listening_player_test.cpp
        src/viewmodels/listening_player.cpp src/viewmodels/listening_player.h)
    target_include_directories(listening_player_test PRIVATE src/viewmodels)
    target_link_libraries(listening_player_test PRIVATE Qt6::Test Qt6::Network Qt6::Multimedia)
    add_test(NAME listening_playback COMMAND listening_player_test)
    set_tests_properties(listening_playback PROPERTIES ENVIRONMENT "QT_MEDIA_BACKEND=ffmpeg")

    qt_add_executable(quiet_exam_test tests/quiet_exam_test.cpp)
    qt_add_resources(quiet_exam_test test_brand PREFIX "/brand" BASE "assets/brand"
        FILES assets/brand/favicon.png assets/brand/logo-dark.png)
    target_compile_definitions(quiet_exam_test PRIVATE QUIET_QML_DIR="${CMAKE_CURRENT_SOURCE_DIR}/qml/screens")
    target_link_libraries(quiet_exam_test PRIVATE Qt6::Test Qt6::Quick)
    add_test(NAME quiet_exam_screens COMMAND quiet_exam_test)
    set_tests_properties(quiet_exam_screens PROPERTIES ENVIRONMENT "QT_QPA_PLATFORM=offscreen")
    qt_add_executable(answer_sync_test tests/answer_sync_test.cpp)
    target_link_libraries(answer_sync_test PRIVATE answer_sync Qt6::Test)
    add_test(NAME answer_sync_contract COMMAND answer_sync_test)

    qt_add_executable(exam_catalog_test tests/exam_catalog_test.cpp ${catalog_sources})
    target_compile_definitions(exam_catalog_test PRIVATE EXAMGUARDIAN_TEST_LOOPBACK)
    target_include_directories(exam_catalog_test PRIVATE src/network)
    target_link_libraries(exam_catalog_test PRIVATE Qt6::Test Qt6::Gui Qt6::Network)
    add_test(NAME exam_catalog_contract COMMAND exam_catalog_test)
    qt_add_executable(upload_queue_test tests/upload_queue_test.cpp ${recording_sources})
    target_compile_definitions(upload_queue_test PRIVATE EXAMGUARDIAN_TEST_LOOPBACK)
    target_include_directories(upload_queue_test PRIVATE src/network)
    target_link_libraries(upload_queue_test PRIVATE Qt6::Test Qt6::Network Qt6::Multimedia)
    if(WIN32)
        target_link_libraries(upload_queue_test PRIVATE crypt32)
    endif()
    add_test(NAME disk_queue_contract COMMAND upload_queue_test)
    qt_add_executable(environment_scan_test tests/environment_scan_test.cpp
        src/system/process_scanner.cpp src/system/environment_detector.cpp src/system/vm_windows.cpp
        src/viewmodels/process_viewmodel.cpp src/viewmodels/process_viewmodel.h)
    target_include_directories(environment_scan_test PRIVATE src/system src/viewmodels)
    target_link_libraries(environment_scan_test PRIVATE Qt6::Test Qt6::Multimedia Qt6::Concurrent)
    if(WIN32)
        target_link_libraries(environment_scan_test PRIVATE user32 version setupapi advapi32 wintrust wtsapi32)
    endif()
    add_test(NAME environment_scan COMMAND environment_scan_test)
    set_tests_properties(environment_scan PROPERTIES ENVIRONMENT "QT_QPA_PLATFORM=offscreen")
    qt_add_executable(vm_policy_test tests/vm_policy_test.cpp)
    target_include_directories(vm_policy_test PRIVATE src/system)
    target_link_libraries(vm_policy_test PRIVATE Qt6::Test)
    add_test(NAME vm_evidence_policy COMMAND vm_policy_test)
    qt_add_executable(setup_hardware_probe_test tests/setup_hardware_probe_test.cpp
        src/media/setup_hardware_probe.cpp src/media/setup_hardware_probe.h)
    target_include_directories(setup_hardware_probe_test PRIVATE src/media)
    target_link_libraries(setup_hardware_probe_test PRIVATE Qt6::Test Qt6::Gui Qt6::Multimedia)
    add_test(NAME setup_hardware_probe COMMAND setup_hardware_probe_test)
    set_tests_properties(setup_hardware_probe PROPERTIES ENVIRONMENT "QT_QPA_PLATFORM=offscreen")
    qt_add_executable(verification_capture_test tests/verification_capture_test.cpp
        src/core/media_validator.cpp src/core/media_validator.h
        src/core/pronunciation_player.h src/core/audio_capture.h
        src/media/exam_audio_session.cpp src/media/exam_audio_session.h)
    target_include_directories(verification_capture_test PRIVATE src/core src/media)
    target_link_libraries(verification_capture_test PRIVATE Qt6::Test Qt6::Multimedia)
    add_test(NAME automatic_verification_capture COMMAND verification_capture_test)
    qt_add_executable(catalog_preview tests/catalog_preview.cpp ${exam_sources})
    target_include_directories(catalog_preview PRIVATE src/viewmodels src/network src/system)
    target_compile_definitions(catalog_preview PRIVATE CATALOG_SOURCE_DIR="${CMAKE_CURRENT_SOURCE_DIR}/qml/screens")
    target_link_libraries(catalog_preview PRIVATE answer_sync Qt6::Quick Qt6::Network Qt6::Multimedia)
    if(WIN32)
        target_link_libraries(catalog_preview PRIVATE user32)
    endif()
    qt_add_executable(native_core_contract tests/native_core_contract.cpp ${exam_sources})
    target_compile_definitions(native_core_contract PRIVATE EXAMGUARDIAN_TEST_LOOPBACK)
    target_include_directories(native_core_contract PRIVATE src/viewmodels src/network src/system)
    target_link_libraries(native_core_contract PRIVATE answer_sync Qt6::Quick Qt6::Network Qt6::Multimedia)
    if(WIN32)
        target_link_libraries(native_core_contract PRIVATE user32)
    endif()
endif()
install(TARGETS appClient
    BUNDLE DESTINATION .
    LIBRARY DESTINATION ${CMAKE_INSTALL_LIBDIR}
    RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR}
)

if(EXAMGUARDIAN_FLAVOR STREQUAL "development")
    target_compile_definitions(appClient PRIVATE EXAMGUARDIAN_DEVELOPMENT)
    target_sources(appClient PRIVATE src/development/development_viewmodel.cpp src/development/development_viewmodel.h)
    target_include_directories(appClient PRIVATE src/development)
    qt_add_resources(appClient "development_qml" PREFIX "/development" FILES qml/development/DevelopmentWindow.qml)
    if(EXAMGUARDIAN_BUILD_TESTS)
        qt_add_executable(native_development_contract tests/native_development_contract.cpp src/development/development_viewmodel.cpp src/development/development_viewmodel.h ${exam_sources})
        target_compile_definitions(native_development_contract PRIVATE EXAMGUARDIAN_DEVELOPMENT)
        target_include_directories(native_development_contract PRIVATE src/development src/viewmodels src/network src/system)
        target_link_libraries(native_development_contract PRIVATE answer_sync Qt6::Quick Qt6::Network Qt6::Multimedia)
        add_test(NAME local_development_controls COMMAND native_development_contract)
        if(WIN32)
            target_link_libraries(native_development_contract PRIVATE user32)
        endif()
    endif()
endif()
