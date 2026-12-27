#pragma once
#include <QVariantList>

#include "inference_transport.h"
#include <QPointer>
#include <QQueue>
#include <QVideoFrame>

class ContinuousAnalysisClient final : public QObject {
    Q_OBJECT
public:
    explicit ContinuousAnalysisClient(InferenceTransport &transport, QObject *parent)
        : QObject(parent), m_transport(transport) {}

    bool gazeEnabled = false;
    void calibrationFrame(const QImage &image, int examId, int ticket);
    void setSessionId(int sessionId);
    void setInitialCameraDelay(int seconds) { m_deferFirstFrame = seconds == 1; }
    void startContinuousAnalysis();
    void stopContinuousAnalysis();
    void sendAudioForAnalysis(const QByteArray &pcm, int relativeSeconds);
    void sendFrameForContinuousAnalysis(const QVideoFrame &frame, int relativeSec);

signals:
    void calibrationSample(int ticket, const QVariantList &features, const QString &quality);
    void gazeReference(int seconds, const QImage &image);
    void gazeSample(int seconds, const QVariantList &features);
    void continuousAnalysisFinished(bool success, const QString &message);
    void violationDetected(const QString &violationType);

private:
    QPointer<QNetworkReply> m_calibration;
    InferenceTransport &m_transport;
    void flushContinuousAudio();
    QQueue<QPair<QByteArray, int>> m_audioQueue;
    quint64 m_analysisEpoch = 0;
    bool m_analysisActive = false;
    bool m_deferFirstFrame = false;
    int m_sessionId = 0;
    void postFrame(const QByteArray &imageBytes, int relativeSec, quint64 tick);
    bool m_encodingFrame = false;
    quint64 m_cameraTick = 0;
    quint64 m_nextCameraTick = 0;
    QPointer<QNetworkReply> m_frameReply;
    bool m_audioPending = false;
};
