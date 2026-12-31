#include "desk_analysis.h"
#include <QFutureWatcher>
#include <QtConcurrent/QtConcurrentRun>
#include <QUrl>
#include "media_viewmodel.h"
#include "mobile_gaze.h"
#include <QStandardPaths>
#include <QDir>
#include <QUuid>

MediaViewModel::MediaViewModel(QObject *parent) : QObject(parent) {
    connect(&m_audio, &ExamAudioSession::verificationSample, &m_mlApi, &MlApiClient::sendVerificationAudio);
    connect(&m_audio, &ExamAudioSession::monitoringSample, &m_mlApi, &MlApiClient::sendAudioForAnalysis);
    connect(&m_audio, &ExamAudioSession::pronunciationPlayingChanged, &m_mlApi, &MlApiClient::suspendVerificationAudio);
    connect(&m_audio, &ExamAudioSession::pronunciationPlayingChanged, this, &MediaViewModel::pronunciationPlayingChanged);
    connect(&m_audio, &ExamAudioSession::syllablesChanged, this, &MediaViewModel::syllablesChanged);
    connect(&m_audio, &ExamAudioSession::verificationAudioStatus, this, &MediaViewModel::verificationAudioStatus);
    connect(&m_audio, &ExamAudioSession::analysisStatusChanged, this, &MediaViewModel::analysisStatusChanged);
    connect(&m_audio, &ExamAudioSession::microphoneAvailabilityChanged, this, &MediaViewModel::microphoneAvailabilityChanged);
    connect(&m_mlApi, &MlApiClient::verificationAudioStatus, this, &MediaViewModel::verificationAudioStatus);
    connect(&m_mlApi, &MlApiClient::verificationProgress, this, &MediaViewModel::verificationProgress);
    connect(&m_mlApi, &MlApiClient::calibrationSample, this,
            [this](int ticket, const QVariantList &features, const QString &quality) {
                if (ticket == 0) emit lightingChecked(quality);
                else m_gaze.finishCalibration(ticket, features);
            });
    connect(&m_gaze, &GazeWorker::calibrated, this, &MediaViewModel::calibrationSample);
    connect(&m_gaze, &GazeWorker::captured, this, &MediaViewModel::localGazeFrame);
    connect(&m_gaze, &GazeWorker::compared, this, &MediaViewModel::gazeComparison);
    connect(&m_gaze, &GazeWorker::estimated, this, &MediaViewModel::localGazeSample);
    connect(&m_mlApi, &MlApiClient::gazeSample, this, [this](int second, const QVariantList &features) {
        m_gaze.updateRegion(second, features);
        emit gazeSample(second, features.mid(0, 9));
        // The QML handler accepts or declines the matching frame synchronously.
        m_gaze.releaseReference(second);
    });
    connect(&m_mlApi, &MlApiClient::continuousAnalysisFinished, this, [this](bool, const QString &message) { emit analysisStatusChanged(message); });
    connect(&m_media, &MediaValidator::analysisUnavailable, this, &MediaViewModel::analysisStatusChanged);
    connect(&m_media, &MediaValidator::cameraAvailabilityChanged, this, &MediaViewModel::cameraAvailabilityChanged);
    // 1. Validator -> QML UI
    connect(&m_media, &MediaValidator::instructionReceived, this, &MediaViewModel::instructionReceived);
    connect(&m_media, &MediaValidator::verificationPhaseChanged, this, &MediaViewModel::verificationPhaseChanged);
    connect(&m_media,&MediaValidator::checkResult,this,[this](bool passed,const QString &message){
        if (passed) stopVerificationSession();
        emit checkResult(passed,message);
    });
    connect(&m_media, &MediaValidator::progressUpdated, this, &MediaViewModel::progressUpdated);

    // 2. Validator -> ML API
    connect(&m_media, &MediaValidator::requestChallenge, &m_mlApi, &MlApiClient::fetchChallenge);
    connect(&m_media, &MediaValidator::verifyIdentityAndLiveness, &m_mlApi, &MlApiClient::sendVerificationFrame);
    connect(&m_mlApi, &MlApiClient::gazeReference, this, [this](int seconds, const QImage &frame) {
        m_gaze.markCapture(seconds,frame);
        emit gazeFrame(seconds);
    });
    connect(&m_media, &MediaValidator::frameCaptured, &m_mlApi, &MlApiClient::sendFrameForContinuousAnalysis);

    // 3. ML API -> Validator
    connect(&m_mlApi, &MlApiClient::challengeReceived, &m_media, &MediaValidator::onChallengeReceived);
    connect(&m_mlApi, &MlApiClient::challengeReceived, &m_audio, &ExamAudioSession::setChallenge);
    connect(&m_mlApi, &MlApiClient::verificationFinished, &m_media, &MediaValidator::onVerificationFinished);

    connect(&m_mlApi, &MlApiClient::verificationError, this, [this](const QString &message) {
        stopVerificationSession();
        emit verificationError(message);
    });
    connect(&m_mlApi,&MlApiClient::admissionReceived,this,[this](const QString &token){
        emit admissionReceived(token);
    });
    connect(&m_manualAdmission, &ManualAdmissionClient::examUpdated, this, &MediaViewModel::examUpdated);
    connect(&m_manualAdmission, &ManualAdmissionClient::presenceRequested, this, [this](const QString &challenge) {
        // calibrationImage rejects frames older than 450 ms. Allow the camera to deliver a new one.
        QTimer::singleShot(500, this, [this, challenge] {
            m_manualAdmission.confirm(challenge, m_media.calibrationImage());
        });
    });
    connect(&m_manualAdmission, &ManualAdmissionClient::prepared, this, &MediaViewModel::manualCheckInPrepared);
    connect(&m_manualAdmission, &ManualAdmissionClient::pending, this, &MediaViewModel::manualCheckInPending);
    connect(&m_manualAdmission, &ManualAdmissionClient::approvedWaitingRoom, this, &MediaViewModel::manualCheckInWaitingRoom);
    connect(&m_manualAdmission, &ManualAdmissionClient::approved, this, [this](const QString &token, const QString &notes) {
        stopVerificationSession();
        emit admissionReceived(token);
        emit manualCheckInApproved(notes);
    });
    connect(&m_manualAdmission, &ManualAdmissionClient::denied, this, &MediaViewModel::manualCheckInDenied);
    connect(&m_manualAdmission, &ManualAdmissionClient::failed, this, &MediaViewModel::manualCheckInError);
    connect(&m_coreApi, &CoreApiClient::pendingUploadsChanged, this, &MediaViewModel::pendingUploadsChanged);
    connect(&m_coreApi, &CoreApiClient::videoUploadFailed, this, &MediaViewModel::videoUploadFailed);
    connect(&m_coreApi, &CoreApiClient::evidenceFinalized, this, &MediaViewModel::evidenceFinalized);
    connect(&m_coreApi, &CoreApiClient::recordingReady, this, &MediaViewModel::recordingReady);
    // 4. Core API -> Video uploads
    connect(&m_coreApi, &CoreApiClient::videoUploadedSuccessfully, this, &MediaViewModel::videoUploadFinished);
}

void MediaViewModel::calibrate(int ticket) {
    const auto image = m_media.calibrationImage();
    m_gaze.beginCalibration(ticket, image);
    m_mlApi.calibrationFrame(image, m_examId, ticket);
}

QString MediaViewModel::lightingStatus() const {
    return MobileGaze::lighting(m_media.calibrationImage());
}

QString MediaViewModel::frameLighting(QVideoSink *sink) const {
    if (!sink) return QStringLiteral("waiting");
    const auto frame = sink->videoFrame();
    return frame.isValid() ? MobileGaze::lighting(frame.toImage()) : QStringLiteral("waiting");
}

void MediaViewModel::resetDeskSample() {
    ++m_deskEpoch;
    m_deskFaceFrame = m_media.frameNumber();
    m_lastDeskFrame.invalidate();
    m_deskCostMs = 0;
}

void MediaViewModel::sampleDesk(QVideoSink *sink, bool setup) {
    if (!sink || m_deskBusy) return;
    // Budget roughly 5% of one core during setup and 1% during the exam.
    const int gap = setup ? qMax(450, m_deskCostMs*20) : qMax(3000, m_deskCostMs*100);
    if (m_lastDeskFrame.isValid() && m_lastDeskFrame.elapsed() < gap) return;
    const auto frame = sink->videoFrame();
    if (!frame.isValid()) return;
    m_lastDeskFrame.start();
    m_deskBusy = true;
    auto *watcher = new QFutureWatcher<QVariantMap>(this);
    connect(watcher, &QFutureWatcher<QVariantMap>::finished, this,
            [this, watcher, epoch=m_deskEpoch] {
        watcher->deleteLater();
        m_deskBusy = false;
        if (epoch != m_deskEpoch) return;
        const int elapsed = qMin<qint64>(250, m_lastDeskFrame.elapsed());
        m_deskCostMs = (3*m_deskCostMs + elapsed)/4;
        emit deskAnalyzed(watcher->result());
    });
    const bool checkHands = setup || m_deskCostMs < 30;
    const auto face = setup && m_deskFaceFrame != m_media.frameNumber() ? m_media.calibrationImage() : QImage();
    m_deskFaceFrame = m_media.frameNumber();
    watcher->setFuture(QtConcurrent::run([frame, checkHands, face] {
        const auto image = frame.toImage();
        auto result = DeskAnalysis::analyze(image, checkHands);
        if (!face.isNull() && !result.isEmpty()) {
            result.insert("sameView", DeskAnalysis::sameView(face, image));
            if (!result.value("blocked").toBool() && result.value("hands").toInt() >= 0)
                result.insert("frontHands", DeskAnalysis::countPalms(face));
        }
        return result;
    }));
}

void MediaViewModel::checkFaceLighting() {
    m_mlApi.calibrationFrame(m_media.calibrationImage(), m_examId, 0);
}

void MediaViewModel::enableGaze(bool enabled, bool local) {
    m_mlApi.enableGaze(enabled);
    m_gaze.monitor(enabled && local ? &m_media : nullptr);
}

void MediaViewModel::startVerificationSession(bool verifySpeech) {
    // The token must already be set in m_mlApi before this call (during login)
    stopVerificationSession();
    if (verifySpeech) m_audio.beginVerification();
    m_media.startVerificationSession();
}

void MediaViewModel::uploadExamVideoChunk(const QString &filePath, int chunkIndex, const QString &stream, double startOffsetSeconds, double durationSeconds) {
    m_coreApi.uploadVideoChunk(QString::number(m_sessionId), chunkIndex, QUrl(filePath).isLocalFile() ? QUrl(filePath).toLocalFile() : filePath, stream, startOffsetSeconds, durationSeconds);
}
QString MediaViewModel::beginVideoChunk(const QString &stream, int chunkIndex, double offsetSeconds) {
    return m_coreApi.beginRecording(m_sessionId,stream,chunkIndex,offsetSeconds);
}

bool MediaViewModel::isVirtualCamera(const QString &cameraName) {
    return m_media.isVirtualCamera(cameraName);
}

void MediaViewModel::stopVerificationSession() {
    m_audio.endVerification();
    m_media.stopVerificationSession();
    m_mlApi.cancelVerification();
}

void MediaViewModel::prepareManualCheckIn(int version) {
    stopVerificationSession();
    m_manualAdmission.prepare(m_examId, version, m_media.calibrationImage());
}

void MediaViewModel::submitManualCheckIn(int requestId, const QString &failureReason, const QString &studentNote) {
    m_manualAdmission.submit(m_examId, requestId, m_media.calibrationImage(), failureReason, studentNote);
}

void MediaViewModel::cancelManualCheckIn() {
    m_manualAdmission.cancel();
}

void MediaViewModel::setVideoSink(QVideoSink *sink) {
    m_media.setVideoSink(sink);
}

void MediaViewModel::startContinuousProctoring(int elapsedSeconds, bool video, bool audio) {
    stopVerificationSession();
    m_mlApi.startContinuousAnalysis();
    if (video) m_media.startContinuousProctoring(elapsedSeconds);
    if (audio) m_audio.startMonitoring(elapsedSeconds);
}

void MediaViewModel::stopContinuousProctoring() {
    enableGaze(false);
    m_mlApi.stopContinuousAnalysis();
    m_media.stopContinuousProctoring();
    m_audio.stopMonitoring();
}

void MediaViewModel::setAuthToken(const QString &token) {
    m_mlApi.setAuthToken(token);
    m_coreApi.setAuthToken(token);
    m_manualAdmission.setAuthToken(token);
}

void MediaViewModel::setSessionId(int sessionId) {
    m_sessionId = sessionId;
    m_mlApi.setSessionId(sessionId);
}
