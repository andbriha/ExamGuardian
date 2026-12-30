// Compiled only in explicitly opted-in development test builds.
#include "client_config.h"
#include "exam_viewmodel.h"
#include "core_api_client.h"
#include <QGuiApplication>
#include <QJsonDocument>
#include <QMediaCaptureSession>
#include <QMediaRecorder>
#include <QMediaFormat>
#include <QVideoFrameInput>
#include <QVideoFrame>
#include <QStandardPaths>
#include <QSslConfiguration>
#include <QSslCertificate>
#include <QTextStream>
#include <QUuid>

static void event(const QString &message) { QTextStream(stdout) << message << Qt::endl; }

static void encodeClip(const QUrl &target, int seed, int seconds, std::function<void()> done) {
    const int frames = seconds * 15;
    auto *capture = new QMediaCaptureSession(qApp);
    auto *input = new QVideoFrameInput(capture);
    auto *recorder = new QMediaRecorder(capture);
    capture->setVideoFrameInput(input);
    capture->setRecorder(recorder);
    QMediaFormat format(QMediaFormat::MPEG4);
    format.setVideoCodec(QMediaFormat::VideoCodec::H264);
    recorder->setMediaFormat(format);
    recorder->setOutputLocation(target);
    recorder->setVideoFrameRate(15);
    recorder->setAutoStop(true);
    QObject::connect(recorder, &QMediaRecorder::errorOccurred, capture, [](QMediaRecorder::Error, const QString &why) {
        qWarning() << why;
        qApp->exit(3);
    });
    QObject::connect(recorder, &QMediaRecorder::recorderStateChanged, capture, [capture, done](QMediaRecorder::RecorderState state) {
        if (state == QMediaRecorder::StoppedState) {
            capture->deleteLater();
            done();
        }
    });
    QObject::connect(input, &QVideoFrameInput::readyToSendVideoFrame, capture, [input, seed, frames, i=0]() mutable {
        if (i == frames) {
            if (input->sendVideoFrame({})) ++i;
            return;
        }
        if (i > frames) return;
        QImage image(320, 240, QImage::Format_RGB32);
        image.fill(QColor::fromHsv((seed + i * 7) % 360, 150, 200));
        QVideoFrame frame(image);
        frame.setStartTime(i * 1000000LL / 15);
        frame.setEndTime((i+1) * 1000000LL / 15);
        if (input->sendVideoFrame(frame)) ++i;
    }, Qt::QueuedConnection);
    recorder->record();
}

int rehearse(QGuiApplication &app) {
    const int port = qEnvironmentVariableIntValue("EXAMGUARDIAN_TEST_TLS_PORT");
    const auto login = qEnvironmentVariable("EXAMGUARDIAN_TEST_STUDENT_LOGIN");
    const int examId = qEnvironmentVariableIntValue("EXAMGUARDIAN_TEST_EXAM_ID");
    const auto answers = QJsonDocument::fromJson(qgetenv("EXAMGUARDIAN_TEST_ANSWERS")).object().toVariantMap();
    auto ca = QSslCertificate::fromPath(qEnvironmentVariable("EXAMGUARDIAN_TEST_CA"));
    if (port < 1024 || port > 65535 || ca.size() != 1 || !login.startsWith("test_") || answers.isEmpty() ||
        clientServerUrl() != QString("https://127.0.0.1:%1").arg(port)) return 2;
    auto tls = QSslConfiguration::defaultConfiguration();
    tls.setCaCertificates(ca);
    QSslConfiguration::setDefaultConfiguration(tls);
    QStandardPaths::setTestModeEnabled(true);
    QCoreApplication::setOrganizationName("ExamGuardianTests");
    QCoreApplication::setApplicationName("Rehearsal-" + QUuid::createUuid().toString(QUuid::WithoutBraces));
    ExamViewModel vm;
    CoreApiClient media;
    const bool outage = qEnvironmentVariableIsSet("EXAMGUARDIAN_TEST_OFFLINE");
    const bool expiredTimerMode = qEnvironmentVariable("EXAMGUARDIAN_TEST_MODE") == "expired_timer";
    const auto postResumeAnswers = QJsonDocument::fromJson(qgetenv("EXAMGUARDIAN_TEST_POST_RESUME_ANSWERS")).object().toVariantMap();
    bool submitted = false, edited = false, saved = false, failed = false, encoded = false;
    bool localExpiredSent = false, submitInFlight = false, resumed = false, postResumeSaved = false;
    QTimer heartbeat;
    const bool longOutage = expiredTimerMode && qEnvironmentVariableIntValue("EXAMGUARDIAN_TEST_LONG_OUTAGE") == 1;
    const int clipSeconds = longOutage ? 10 : 3;
    int pauseAfter = 0, recordedUntil = 0;
    bool paused = false;
    int clips = 0;
    bool recording = false;
    std::function<void()> recordPair;
    recordPair = [&] {
        if (submitted || recording) return;
        recording = true;
        const int id = vm.sessionId();
        const int index = ++clips;
        const int offset = recordedUntil;
        recordedUntil += clipSeconds;
        auto record = [&, index, id, offset](QString stream, int seed, std::function<void()> done) {
            auto path = QUrl(media.beginRecording(id, stream, index, offset));
            if (path.isEmpty()) { app.exit(3); return; }
            encodeClip(path, seed, clipSeconds, [&, path, stream, id, index, offset, done] {
                media.uploadVideoChunk(QString::number(id), index, path.toLocalFile(), stream, offset, clipSeconds);
                done();
            });
        };
        record("camera", id + index, [&, record, id, index] {
            record("screen", id + index + 120, [&] {
                recording = false;
                if (!encoded) event("encoded");
                encoded = true;
                QTimer::singleShot(qMax(0, int((recordedUntil - vm.elapsedSeconds()) * 1000)), &app, [&] {
                    if (longOutage && !resumed && pauseAfter && recordedUntil >= pauseAfter) {
                        paused = true;
                        event("paused");
                        return;
                    }
                    recordPair();
                });
            });
        });
    };
    auto fail = [&](const QString &why) { qWarning() << why; app.exit(1); };
    auto finish = [&] {
        if (expiredTimerMode) {
            if (!submitted && resumed && postResumeSaved && !recording && clips >= 2 && recordedUntil >= vm.elapsedSeconds() && encoded) {
                submitted = true;
                vm.submitAnswers(postResumeAnswers);
            }
            return;
        }
        if (!submitted && !recording && clips >= 2 && recordedUntil >= vm.elapsedSeconds() && saved && encoded && (!outage || failed) && vm.durationSeconds() > 3850) {
            submitted = true;
            vm.submitAnswers(answers);
        }
    };
    QObject::connect(&vm, &ExamViewModel::loginFailed, &app, fail);
    QObject::connect(&vm, &ExamViewModel::examLoadFailed, &app, fail);
    QObject::connect(&vm, &ExamViewModel::authTokenChanged, &media, &CoreApiClient::setAuthToken);
    QObject::connect(&vm, &ExamViewModel::attemptReady, &media, &CoreApiClient::setAttemptTokens);
    QObject::connect(&vm, &ExamViewModel::loginSucceeded, &app, [&] {
        vm.selectExam(examId);
        vm.acceptConsent("2026-12-v2");
        vm.setAdmissionToken(qEnvironmentVariable("EXAMGUARDIAN_TEST_ADMISSION"));
        vm.runConnectionPreflight();
    });
    QObject::connect(&vm, &ExamViewModel::preflightFinished, &app, [&](bool ok, int, const QString &message) {
        if (!ok) return fail(message);
        vm.loadExam();
    });
    QObject::connect(&vm, &ExamViewModel::examLoaded, &app, [&] {
        auto initial = answers;
        initial[initial.firstKey()] = expiredTimerMode ? 2 : 1 - initial.first().toInt();
        vm.saveAnswers(initial);
    });
    QObject::connect(&heartbeat, &QTimer::timeout, &app, [&] {
        if (expiredTimerMode) {
            if (!resumed) {
                if (!localExpiredSent && vm.durationSeconds() <= 0) {
                    localExpiredSent = true;
                    pauseAfter = int(vm.elapsedSeconds()) + 300;
                    event("local_expired");
                }
                if (localExpiredSent && !submitInFlight) {
                    submitInFlight = true;
                    vm.submitAnswers(answers);
                }
                return;
            }
            vm.heartbeat();
            finish();
            return;
        }
        vm.heartbeat();
        finish();
    });
    auto onResumed = [&] {
        if (!expiredTimerMode || resumed) return;
        if (vm.durationSeconds() <= 200) return fail("Server did not extend deadline after localTimerElapsed");
        submitInFlight = false;
        resumed = true;
        if (longOutage) {
            if (!paused) return fail("Expected a recording pause");
            recordedUntil = int(vm.elapsedSeconds());
            recordPair();
        }
        event("resumed");
        vm.saveAnswers(postResumeAnswers);
    };
    QObject::connect(&vm, &ExamViewModel::timerResumed, &app, onResumed);
    QObject::connect(&vm, &ExamViewModel::extensionGranted, &app, onResumed);
    QObject::connect(&vm, &ExamViewModel::answersSaved, &app, [&](bool ok) {
        if (edited) {
            if (!ok && !failed) { failed = true; event("offline"); }
            if (expiredTimerMode && resumed) {
                if (ok && !postResumeSaved) {
                    event("saved");
                    // Allow the driver to check the persisted revision before final submission.
                    if (QTextStream(stdin).readLine() != "submit") return fail("Expected submission approval");
                    postResumeSaved = true;
                }
                finish();
                return;
            }
            saved = ok;
            if (ok && !expiredTimerMode) event("saved");
            finish();
            return;
        }
        if (!ok) return fail("Initial save failed");
        event("ready");
        if (QTextStream(stdin).readLine() != "edit") return fail("Expected edit");
        edited = true;
        vm.saveAnswers(answers);
        heartbeat.start(1000);
        recordPair();
    });
    QObject::connect(&vm, &ExamViewModel::submitFinished, &app, [&](bool ok, const QString &why) {
        if (expiredTimerMode && !resumed) {
            if (ok) return fail("Attempt should not finish before server extension is honored");
            submitInFlight = false;
            return;
        }
        if (!ok) return fail(why);
        heartbeat.stop();
        media.finalizeEvidence(vm.sessionId(), clips, clips);
    });
    QObject::connect(&media, &CoreApiClient::evidenceFinalized, &app, [&](const QString &status) {
        event(status);
        app.exit(status == (longOutage ? "Partial" : "Delivered") ? 0 : 1);
    });
    QTimer::singleShot(longOutage ? 450000 : 90000, &app, [&] { fail("Rehearsal timeout"); });
    vm.login(login, qEnvironmentVariable("EXAMGUARDIAN_TEST_STUDENT_PASSWORD"));
    return app.exec();
}
