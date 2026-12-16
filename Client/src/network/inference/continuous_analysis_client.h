#pragma once

#include "inference_transport.h"
#include <QPointer>
#include <QQueue>
#include <QVideoFrame>

class ContinuousAnalysisClient final : public QObject {
    Q_OBJECT
public:
    explicit ContinuousAnalysisClient(InferenceTransport &transport, QObject *parent)
        : QObject(parent), m_transport(transport) {}

    void setSessionId(int sessionId);
    void startContinuousAnalysis();
    void stopContinuousAnalysis();
    void sendAudioForAnalysis(const QByteArray &pcm, int relativeSeconds);
    void sendFrameForContinuousAnalysis(const QVideoFrame &frame, int relativeSec);

signals:
    void continuousAnalysisFinished(bool success, const QString &message);
    void violationDetected(const QString &violationType);

private:
    InferenceTransport &m_transport;
    void flushContinuousAudio();
    QQueue<QPair<QByteArray, int>> m_audioQueue;
    quint64 m_analysisEpoch = 0;
    bool m_analysisActive = false;
    int m_sessionId = 0;
    void postFrame(const QByteArray &imageBytes, int relativeSec, quint64 tick);
    bool m_encodingFrame = false;
    quint64 m_cameraTick = 0;
    quint64 m_nextCameraTick = 0;
    QPointer<QNetworkReply> m_frameReply;
    bool m_audioPending = false;
};
