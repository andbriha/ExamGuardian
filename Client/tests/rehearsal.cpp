// Compiled only in explicitly opted-in development test builds.
#include "client_config.h"
#include "exam_viewmodel.h"
#include "core_api_client.h"
#include "ml_api_client.h"
#include <QDir>
#include <QFile>
#include <QFileInfoList>
#include <QGuiApplication>
#include <QJsonDocument>
#include <QMediaCaptureSession>
#include <QMediaRecorder>
#include <QMediaFormat>
#include <QPainter>
#include <QVideoFrameInput>
#include <QVideoFrame>
#include <QStandardPaths>
#include <QSslConfiguration>
#include <QSslCertificate>
#include <QTextStream>
#include <QUuid>
#include <QtEndian>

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

static QVector<QImage> loadFrameDirectory(const QString &dirPath) {
    QVector<QImage> out;
    if (dirPath.isEmpty()) return out;
    const QFileInfoList files = QDir(dirPath).entryInfoList({"*.jpg", "*.jpeg", "*.png"}, QDir::Files, QDir::Name);
    out.reserve(files.size());
    for (const auto &fi : files) {
        QImage img(fi.absoluteFilePath());
        if (!img.isNull()) out.append(img.convertToFormat(QImage::Format_RGB32));
    }
    return out;
}

static QByteArray loadWavPcm16kMono(const QString &wavPath) {
    if (wavPath.isEmpty()) return {};
    QFile file(wavPath);
    if (!file.open(QIODevice::ReadOnly)) return {};
    const QByteArray raw = file.readAll();
    if (raw.size() < 44 || raw.mid(0, 4) != "RIFF" || raw.mid(8, 4) != "WAVE") return {};
    int pos = 12;
    while (pos + 8 <= raw.size()) {
        const QByteArray tag = raw.mid(pos, 4);
        const quint32 chunkSize = qFromLittleEndian<quint32>(reinterpret_cast<const uchar *>(raw.constData() + pos + 4));
        pos += 8;
        if (tag == "data") return raw.mid(pos, qMin<int>(int(chunkSize), raw.size() - pos));
        pos += int(chunkSize) + (chunkSize & 1);
    }
    return {};
}

static void encodeRealFramesClip(const QUrl &target, const QVector<QImage> &sourceFrames, int startFrame, int seconds, std::function<void()> done) {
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
    QObject::connect(input, &QVideoFrameInput::readyToSendVideoFrame, capture, [input, sourceFrames, startFrame, frames, i=0]() mutable {
        if (i == frames) {
            if (input->sendVideoFrame({})) ++i;
            return;
        }
        if (i > frames) return;
        const QImage &image = sourceFrames[(startFrame + i) % sourceFrames.size()];
        QVideoFrame frame(image);
        frame.setStartTime(i * 1000000LL / 15);
        frame.setEndTime((i + 1) * 1000000LL / 15);
        if (input->sendVideoFrame(frame)) ++i;
    }, Qt::QueuedConnection);
    recorder->record();
}

static int rehearseRealMedia(QGuiApplication &app, int examId, const QString &login, const QVariantMap &answers) {
    const auto cameraFrames = loadFrameDirectory(qEnvironmentVariable("EXAMGUARDIAN_TEST_CAMERA_FRAMES_DIR"));
    const auto deskFrames = loadFrameDirectory(qEnvironmentVariable("EXAMGUARDIAN_TEST_DESK_FRAMES_DIR"));
    const auto wavPcm = loadWavPcm16kMono(qEnvironmentVariable("EXAMGUARDIAN_TEST_WAV_PATH"));
    if (cameraFrames.isEmpty()) {
        qWarning() << "EXAMGUARDIAN_TEST_CAMERA_FRAMES_DIR contains no readable frames";
        return 2;
    }
    const bool hasDesk = !deskFrames.isEmpty();
    const int clipSeconds = 5;
    const int requestedSec = qEnvironmentVariableIntValue("EXAMGUARDIAN_TEST_DURATION_SEC");
    const int totalClips = qBound(2, (requestedSec > 0 ? requestedSec : 10) / clipSeconds, 12);
    const int totalSeconds = totalClips * clipSeconds;

    QImage screenCanvas(640, 360, QImage::Format_RGB32);
    screenCanvas.fill(QColor(246, 248, 252));
    {
        QPainter painter(&screenCanvas);
        painter.fillRect(0, 0, 640, 44, QColor(24, 36, 56));
        painter.fillRect(40, 76, 560, 240, QColor(255, 255, 255));
    }
    const QVector<QImage> screenFrames{screenCanvas};

    ExamViewModel vm;
    CoreApiClient media;
    MlApiClient ml;
    QTimer tickTimer;
    bool saved = false, submitted = false, recording = false, settleScheduled = false;
    int liveSec = 0, clipsDone = 0, recordedUntil = 0;

    auto fail = [&](const QString &why) { qWarning() << why; app.exit(1); };
    std::function<void()> maybeFinish;
    maybeFinish = [&] {
        if (submitted || settleScheduled || !saved || recording || clipsDone < totalClips || liveSec < totalSeconds)
            return;
        settleScheduled = true;
        // Allow in-flight /analyze/frame and /analyze/audio HTTP replies to complete before stopping.
        QTimer::singleShot(1800, &app, [&] {
            if (submitted) return;
            submitted = true;
            tickTimer.stop();
            ml.stopContinuousAnalysis();
            vm.submitAnswers(answers);
        });
    };

    std::function<void()> recordNextBatch;
    recordNextBatch = [&] {
        if (submitted || recording || clipsDone >= totalClips) {
            maybeFinish();
            return;
        }
        recording = true;
        const int sid = vm.sessionId();
        const int index = clipsDone + 1;
        const int offset = recordedUntil;
        const int startFrame = offset * 15;
        recordedUntil += clipSeconds;

        auto encodeStream = [&, sid, index, offset, startFrame](const QString &stream, const QVector<QImage> &src, std::function<void()> next) {
            auto path = QUrl(media.beginRecording(sid, stream, index, offset));
            if (path.isEmpty()) { fail("beginRecording returned empty path for " + stream); return; }
            encodeRealFramesClip(path, src, startFrame, clipSeconds, [&, path, stream, sid, index, offset, next] {
                media.uploadVideoChunk(QString::number(sid), index, path.toLocalFile(), stream, offset, clipSeconds);
                next();
            });
        };

        auto finishBatch = [&] {
            recording = false;
            ++clipsDone;
            event(QString("encoded_%1").arg(clipsDone));
            if (clipsDone >= totalClips) {
                maybeFinish();
                return;
            }
            const int waitMs = qMax(50, int((recordedUntil - vm.elapsedSeconds()) * 1000));
            QTimer::singleShot(waitMs, &app, recordNextBatch);
        };

        encodeStream("camera", cameraFrames, [&, encodeStream, finishBatch] {
            encodeStream("screen", screenFrames, [&, encodeStream, finishBatch] {
                if (hasDesk) encodeStream("desk", deskFrames, finishBatch);
                else finishBatch();
            });
        });
    };

    QObject::connect(&vm, &ExamViewModel::loginFailed, &app, fail);
    QObject::connect(&vm, &ExamViewModel::examLoadFailed, &app, fail);
    QObject::connect(&vm, &ExamViewModel::authTokenChanged, &app, [&](const QString &token) {
        media.setAuthToken(token);
        ml.setAuthToken(token);
    });
    QObject::connect(&vm, &ExamViewModel::attemptReady, &app, [&](int sid, const QString &attempt, const QString &evidence, int delay) {
        media.setAttemptTokens(sid, attempt, evidence);
        ml.setAttemptToken(attempt);
        ml.setSessionId(sid);
        ml.setInitialCameraDelay(delay);
        ml.startContinuousAnalysis();
    });
    QObject::connect(&vm, &ExamViewModel::loginSucceeded, &app, [&] {
        vm.selectExam(examId);
        vm.acceptConsent("2026-12-v2");
        if (hasDesk) vm.setDeskCameraReady(true);
        vm.setAdmissionToken(qEnvironmentVariable("EXAMGUARDIAN_TEST_ADMISSION"));
        vm.runConnectionPreflight();
    });
    QObject::connect(&vm, &ExamViewModel::preflightFinished, &app, [&](bool ok, int, const QString &message) {
        if (!ok) return fail(message);
        vm.loadExam();
    });
    QObject::connect(&vm, &ExamViewModel::examLoaded, &app, [&] {
        vm.saveAnswers(answers);
        recordNextBatch();
        tickTimer.start(1000);
    });
    QObject::connect(&vm, &ExamViewModel::answersSaved, &app, [&](bool ok) {
        if (!ok) return fail("Real-media answer save failed");
        saved = true;
        event("saved");
        maybeFinish();
    });
    QObject::connect(&tickTimer, &QTimer::timeout, &app, [&] {
        vm.heartbeat();
        if (liveSec < totalSeconds) {
            const QImage &camImg = cameraFrames[(liveSec * 15) % cameraFrames.size()];
            ml.sendFrameForContinuousAnalysis(QVideoFrame(camImg), liveSec);
            if ((liveSec % 5 == 0) && !wavPcm.isEmpty()) {
                const int windowBytes = 5 * 16000 * 2;
                QByteArray chunk;
                chunk.reserve(windowBytes);
                int cursor = int((qint64(liveSec) * 16000 * 2) % wavPcm.size());
                cursor -= (cursor % 2);
                while (chunk.size() < windowBytes) {
                    const int take = qMin(windowBytes - chunk.size(), wavPcm.size() - cursor);
                    chunk.append(wavPcm.constData() + cursor, take);
                    cursor = 0;
                }
                ml.sendAudioForAnalysis(chunk, liveSec);
            }
            ++liveSec;
        }
        maybeFinish();
    });
    QObject::connect(&vm, &ExamViewModel::submitFinished, &app, [&](bool ok, const QString &why) {
        if (!ok) return fail(why);
        media.finalizeEvidence(vm.sessionId(), totalClips, totalClips, hasDesk ? totalClips : -1);
    });
    QObject::connect(&media, &CoreApiClient::evidenceFinalized, &app, [&](const QString &status) {
        event(status);
        app.exit(status == "Delivered" ? 0 : 1);
    });
    QTimer::singleShot(150000, &app, [&] { fail("Real-media rehearsal timeout"); });
    vm.login(login, qEnvironmentVariable("EXAMGUARDIAN_TEST_STUDENT_PASSWORD"));
    return app.exec();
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
    if (qEnvironmentVariable("EXAMGUARDIAN_TEST_MODE") == "real_media")
        return rehearseRealMedia(app, examId, login, answers);
    const bool profiles = qEnvironmentVariable("EXAMGUARDIAN_TEST_MODE") == "profiles";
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
    bool camera = true, screen = true;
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
            auto afterClips = [&] {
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
            };
            if (screen) record("screen", id + index + 120, afterClips);
            else afterClips();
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
        if (!submitted && !recording && clips >= 2 && recordedUntil >= vm.elapsedSeconds() && saved && encoded && (!outage || failed) && (profiles || vm.durationSeconds() > 3850)) {
            submitted = true;
            vm.submitAnswers(answers);
        }
    };
    QObject::connect(&vm, &ExamViewModel::loginFailed, &app, fail);
    QObject::connect(&vm, &ExamViewModel::examLoadFailed, &app, fail);
    QObject::connect(&vm, &ExamViewModel::authTokenChanged, &media, &CoreApiClient::setAuthToken);
    QObject::connect(&vm, &ExamViewModel::attemptReady, &media, &CoreApiClient::setAttemptTokens);
    QObject::connect(&vm, &ExamViewModel::catalogLoadFailed, &app, fail);
    QObject::connect(&vm, &ExamViewModel::loginSucceeded, &vm, &ExamViewModel::loadAvailableExams);
    QObject::connect(&vm, &ExamViewModel::catalogLoaded, &app, [&] {
        vm.selectExam(examId);
        if (vm.selectedExam().isEmpty()) return fail("Missing exam in catalog");
        vm.acceptConsent("2026-12-v2");
        if (profiles && vm.selectedExam()["proctoring"].toMap()["checkIn"] == "VerifiedProfile") {
            const auto payload = QByteArray::fromBase64(vm.authToken().split('.').value(1).toUtf8(), QByteArray::Base64UrlEncoding);
            event("login " + QJsonDocument::fromJson(payload).object()["sid"].toString());
            vm.setAdmissionToken(QTextStream(stdin).readLine());
        } else if (!profiles) vm.setAdmissionToken(qEnvironmentVariable("EXAMGUARDIAN_TEST_ADMISSION"));
        vm.runConnectionPreflight();
    });
    QObject::connect(&vm, &ExamViewModel::preflightFinished, &app, [&](bool ok, int, const QString &message) {
        if (!ok) return fail(message);
        vm.loadExam();
    });
    QObject::connect(&vm, &ExamViewModel::examLoaded, &app, [&] {
        if (profiles) {
            if (vm.capturePlan() != vm.selectedExam()["proctoring"].toMap()) return fail("Capture plan changed");
            camera = vm.capturePlan()["faceCamera"] != "Off";
            screen = vm.capturePlan()["recordScreen"].toBool();
        }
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
        if (camera) recordPair();
        else {
            QTimer::singleShot(4000, &app, [&] {
                if (!saved || screen) return fail("Light did not save or required a screen");
                submitted = true;
                vm.submitAnswers(answers);
            });
        }
    });
    QObject::connect(&vm, &ExamViewModel::submitFinished, &app, [&](bool ok, const QString &why) {
        if (expiredTimerMode && !resumed) {
            if (ok) return fail("Attempt should not finish before server extension is honored");
            submitInFlight = false;
            return;
        }
        if (!ok) return fail(why);
        heartbeat.stop();
        if (!camera) { event("NotRequired"); app.exit(0); return; }
        media.finalizeEvidence(vm.sessionId(), clips, screen ? clips : 0);
    });
    QObject::connect(&media, &CoreApiClient::evidenceFinalized, &app, [&](const QString &status) {
        event(status);
        app.exit(status == (longOutage ? "Partial" : "Delivered") ? 0 : 1);
    });
    QTimer::singleShot(longOutage ? 450000 : 90000, &app, [&] { fail("Rehearsal timeout"); });
    vm.login(login, qEnvironmentVariable("EXAMGUARDIAN_TEST_STUDENT_PASSWORD"));
    return app.exec();
}
