#pragma once
#include <QVariantList>

#include "inference/continuous_analysis_client.h"
#include "inference/verification_client.h"

// Stable entry point for MediaViewModel. Each workflow owns its pending work.
class MlApiClient : public QObject {
    Q_OBJECT
public:
    explicit MlApiClient(QObject *parent = nullptr);

    void setAuthToken(const QString &token) { m_transport.authToken = token; }
    void setAttemptToken(const QString &token) { m_transport.attemptToken = token; }

    void setExamId(int id) { m_verification.setExamId(id); }
    void fetchChallenge() { m_verification.fetchChallenge(); }
    void cancelVerification() { m_verification.cancelVerification(); }
    void suspendVerificationAudio(bool suspended) { m_verification.suspendVerificationAudio(suspended); }
    void sendVerificationAudio(const QByteArray &pcm) { m_verification.sendVerificationAudio(pcm); }
    void sendVerificationFrame(const QImage &currentFrame, const QString &task) { m_verification.sendVerificationFrame(currentFrame, task); }

    void enableGaze(bool enabled) { m_continuous.gazeEnabled = enabled; }
    void calibrationFrame(const QImage &frame, int examId, int ticket) {
        m_continuous.calibrationFrame(frame, examId, ticket);
    }
    void setSessionId(int sessionId) { m_continuous.setSessionId(sessionId); }
    void setInitialCameraDelay(int seconds) { m_continuous.setInitialCameraDelay(seconds); }
    void startContinuousAnalysis() { m_continuous.startContinuousAnalysis(); }
    void stopContinuousAnalysis() { m_continuous.stopContinuousAnalysis(); }
    void sendAudioForAnalysis(const QByteArray &pcm, int relativeSeconds) { m_continuous.sendAudioForAnalysis(pcm, relativeSeconds); }
    void sendFrameForContinuousAnalysis(const QVideoFrame &frame, int relativeSec) { m_continuous.sendFrameForContinuousAnalysis(frame, relativeSec); }

signals:
    void calibrationSample(int ticket, const QVariantList &features, const QString &quality);
    void gazeReference(int seconds, const QImage &image);
    void gazeSample(int seconds, const QVariantList &features);
    void verificationProgress(int step, int total);
    void verificationAudioStatus(const QString &message);
    void challengeReceived(const QString &task);
    void verificationError(const QString &message);
    void admissionReceived(const QString &token);
    void verificationFinished(bool verified, const QString &stage, const QString &reason, double distance);
    void continuousAnalysisFinished(bool success, const QString &message);
    void violationDetected(const QString &violationType);

private:
    InferenceTransport m_transport;
    VerificationClient m_verification;
    ContinuousAnalysisClient m_continuous;
};
