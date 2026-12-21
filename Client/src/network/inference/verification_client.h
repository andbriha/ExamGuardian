#pragma once

#include "inference_transport.h"
#include "verification_audio_buffer.h"
#include <QImage>
#include <QDeadlineTimer>

class VerificationClient final : public QObject {
    Q_OBJECT
public:
    explicit VerificationClient(InferenceTransport &transport, QObject *parent)
        : QObject(parent), m_transport(transport) {}

    void setExamId(int id) { m_examId = id; }
    void fetchChallenge();
    void cancelVerification();
    void suspendVerificationAudio(bool suspended);
    void sendVerificationAudio(const QByteArray &pcm);
    void sendVerificationFrame(const QImage &currentFrame, const QString &task);

signals:
    void verificationProgress(int step, int total);
    void verificationAudioStatus(const QString &message);
    void challengeReceived(const QString &task);
    void verificationError(const QString &message);
    void admissionReceived(const QString &token);
    void verificationFinished(bool verified, const QString &stage, const QString &reason, double distance);

private:
    InferenceTransport &m_transport;
    void requestChallenge(quint64 epoch);
    QDeadlineTimer m_frameRetry{0};
    QDeadlineTimer m_audioRetry{0};
    int m_audioFailures = 0;
    void flushVerificationAudio();
    void setVerificationTask(const QString &task);
    VerificationAudioBuffer m_verificationAudioBuffer;
    quint64 m_verificationAudioStep = 0;
#ifdef EXAMGUARDIAN_DEVELOPMENT
    void fetchDevelopmentAdmission(quint64 epoch);
#endif
    int m_examId = 0;
    QString m_challengeId;
    quint64 m_verificationEpoch = 0;
    bool m_verificationAudioPending = false;
    bool m_verificationAudioSuspended = false;
    int m_verificationFailures = 0;
    bool m_verificationPending = false;
};
