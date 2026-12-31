#pragma once
#include <QVariantList>
#include <QObject>
#include <QString>
#include <QVideoSink>
#include "media_validator.h"
#include "setup_hardware_probe.h"
#include "ml_api_client.h"
#include "core_api_client.h"
#include "exams/manual_admission_client.h"
#include "exam_audio_session.h"
#include "gaze_worker.h"

class MediaViewModel : public QObject {
    Q_OBJECT
    Q_PROPERTY(QObject* setupProbe READ setupProbe CONSTANT)
public:
    QObject *setupProbe() { return &m_probe; }
    explicit MediaViewModel(QObject *parent = nullptr);

    Q_INVOKABLE bool isVirtualCamera(const QString &cameraName);
    Q_INVOKABLE void calibrate(int ticket);
    Q_INVOKABLE void enableGaze(bool enabled, bool local = false);
    Q_INVOKABLE QString lightingStatus() const;
    Q_INVOKABLE QString frameLighting(QVideoSink *sink) const;
    Q_INVOKABLE void sampleDesk(QVideoSink *sink, bool setup);
    Q_INVOKABLE void resetDeskSample();
    Q_INVOKABLE void checkFaceLighting();
    Q_INVOKABLE void allowLocalGaze(bool allowed) { m_gaze.allow(allowed); }
    Q_INVOKABLE void queueTimeline(const QVariantList &rows) {
        m_coreApi.queueTimeline(m_sessionId, QJsonArray::fromVariantList(rows));
    }
    Q_INVOKABLE void startVerificationSession(bool verifySpeech = true);
    Q_INVOKABLE void stopVerificationSession();
    Q_INVOKABLE void prepareManualCheckIn(int version);
    Q_INVOKABLE void submitManualCheckIn(int requestId, const QString &failureReason, const QString &studentNote);
    Q_INVOKABLE void cancelManualCheckIn();
    Q_INVOKABLE void setVideoSink(QVideoSink *sink);
    Q_INVOKABLE void playPronunciation() { m_audio.playPronunciation(); }

    Q_INVOKABLE void startContinuousProctoring(int elapsedSeconds, bool video = true, bool audio = true);
    Q_INVOKABLE void stopContinuousProctoring();

    Q_INVOKABLE void prepareRecording(bool includeDesk, bool camera, bool screen) { m_coreApi.fetchNextChunkIndex(m_sessionId, includeDesk, camera, screen); }
    Q_INVOKABLE void uploadExamVideoChunk(const QString &filePath, int chunkIndex, const QString &stream, double startOffsetSeconds, double durationSeconds);
    Q_INVOKABLE QString beginVideoChunk(const QString &stream, int chunkIndex, double offsetSeconds);
    Q_INVOKABLE void finalizeEvidence(int cameraLast, int screenLast, int deskLast) { m_coreApi.finalizeEvidence(m_sessionId, cameraLast, screenLast, deskLast); }

    Q_INVOKABLE void setAuthToken(const QString &token);
    Q_INVOKABLE void setSessionId(int sessionId);
    void setAttemptTokens(int sessionId, const QString &attempt, const QString &evidence, int initialCameraDelay) {
        m_mlApi.setAttemptToken(attempt);
        m_mlApi.setInitialCameraDelay(initialCameraDelay);
        m_coreApi.setAttemptTokens(sessionId, attempt, evidence);
    }
    Q_INVOKABLE void setExamId(int examId) { m_examId=examId; m_mlApi.setExamId(examId); }

    void queueObservation(int sessionId, const QString &type, int seconds, const QString &metadata) { m_coreApi.reportViolation(sessionId,type,1.0,seconds,metadata); }
signals:
    void deskAnalyzed(QVariantMap result);
    void lightingChecked(const QString &quality);
    void localGazeFrame(int key);
    void gazeComparison(int second, const QVariantList &angles);
    void localGazeSample(int key, const QVariantList &angles);
    void gazeFrame(int seconds);
    void calibrationSample(int ticket, const QVariantList &features);
    void gazeSample(int seconds, const QVariantList &features);
    void syllablesChanged(const QString &syllables);
    void pronunciationPlayingChanged(bool playing);
    void verificationProgress(int step, int total);
    void instructionReceived(QString instruction);
    void verificationPhaseChanged(QString phase);
    void checkResult(bool passed, QString message);
    void progressUpdated(const QString &message);
    void videoUploadFinished();
    void pendingUploadsChanged(int count);
    void videoUploadFailed(const QString &message);
    void recordingReady(int cameraIndex, int screenIndex, int deskIndex);
    void evidenceFinalized(const QString &status);
    void analysisStatusChanged(const QString &message);
    void cameraAvailabilityChanged(bool available);
    void microphoneAvailabilityChanged(bool available);
    void verificationError(const QString &message);
    void admissionReceived(const QString &token);
    void verificationAudioStatus(const QString &message);
    void examUpdated();
    void manualCheckInPrepared(int requestId, const QString &promptText, const QString &code);
    void manualCheckInPending(int requestId);
    void manualCheckInWaitingRoom(const QString &reviewerNotes);
    void manualCheckInApproved(const QString &reviewerNotes);
    void manualCheckInDenied(const QString &message);
    void manualCheckInError(const QString &message);

private:
    bool m_deskBusy = false;
    quint64 m_deskFaceFrame = 0;
    int m_deskEpoch = 0;
    int m_deskCostMs = 0;
    QElapsedTimer m_lastDeskFrame;
    ExamAudioSession m_audio;
    SetupHardwareProbe m_probe;
    MediaValidator m_media;
    MlApiClient    m_mlApi;
    CoreApiClient  m_coreApi;
    ManualAdmissionClient m_manualAdmission;
    GazeWorker m_gaze;
    int            m_sessionId = 0;
    int m_examId=0;
};
