#include "continuous_analysis_client.h"
#include "client_config.h"
#include "frame_encoder.h"
#include <QHttpMultiPart>
#include <QJsonDocument>
#include <QJsonArray>
#include <QJsonObject>
#include <QUrlQuery>
#include <QFutureWatcher>
#include <QtConcurrentRun>

void ContinuousAnalysisClient::calibrationFrame(const QImage &image, int examId, int ticket) {
    if (m_calibration || image.isNull() || examId <= 0 || m_transport.authToken.isEmpty()) {
        emit calibrationSample(ticket, {}, "waiting");
        return;
    }
    QNetworkRequest request(QUrl(clientServerUrl() + QString("/analyze/calibration?exam_id=%1").arg(examId)));
    request.setHeader(QNetworkRequest::ContentTypeHeader, "image/jpeg");
    request.setTransferTimeout(2500);
    m_transport.authorize(request);
    auto *reply = m_transport.post(request, FrameEncoder::verification(image));
    m_calibration = reply;
    connect(reply, &QNetworkReply::finished, this, [this, reply, ticket] {
        reply->deleteLater();
        m_calibration.clear();
        const auto result = QJsonDocument::fromJson(reply->readAll()).object();
        emit calibrationSample(ticket, result["eyes"].toArray().toVariantList(),
                               result["quality"].toString("waiting"));
    });
}

void ContinuousAnalysisClient::setSessionId(int sessionId) {
    stopContinuousAnalysis();
    m_sessionId = sessionId;
    m_deferFirstFrame = false;
}

void ContinuousAnalysisClient::startContinuousAnalysis() {
    stopContinuousAnalysis();
    // Only the first live upload may move by one tick. A reconnect must
    // start immediately. Local capture and evidence recording are separate.
    m_nextCameraTick = m_deferFirstFrame ? 2 : 1;
    m_deferFirstFrame = false;
    m_analysisActive = true;
}

void ContinuousAnalysisClient::stopContinuousAnalysis() {
    ++m_analysisEpoch;
    m_analysisActive = false;
    m_cameraTick = m_nextCameraTick = 0;
    m_audioQueue.clear();
    m_audioPending = false;
    if (m_frameReply) {
        auto *reply = m_frameReply.data();
        m_frameReply.clear();
        reply->abort();
    }
    // An encoder already running owns its image until completion, even across restarts.
}

void ContinuousAnalysisClient::sendFrameForContinuousAnalysis(const QVideoFrame &frame, int relativeSec) {
    // Count one-second capture ticks even while busy. A slow reply must not
    // add another pause if we already missed the intervening tick.
    if (!m_analysisActive) return;
    const auto tick = ++m_cameraTick;
    if (tick < m_nextCameraTick || m_sessionId <= 0 || m_transport.authToken.isEmpty() || m_transport.attemptToken.isEmpty()
        || m_encodingFrame || m_frameReply || !frame.isValid()) return;

    // Map camera resources on the capture thread, only when ready to send.
    const QImage image = frame.toImage();
    if (gazeEnabled) emit gazeReference(relativeSec,image);
    const auto epoch = m_analysisEpoch;
    m_encodingFrame = true;
    auto *worker = new QFutureWatcher<QByteArray>(this);
    connect(worker, &QFutureWatcher<QByteArray>::finished, this, [this, worker, epoch, relativeSec, tick] {
        worker->deleteLater();
        m_encodingFrame = false;
        if (epoch != m_analysisEpoch) return;
        const auto bytes = worker->result();
        if (bytes.isEmpty()) {
            emit continuousAnalysisFinished(false, tr("Camera frame encoding failed."));
            return;
        }
        postFrame(bytes, relativeSec, tick);
    });
    worker->setFuture(QtConcurrent::run(FrameEncoder::continuous, image));
}

void ContinuousAnalysisClient::postFrame(const QByteArray &imageBytes, int relativeSec, quint64 tick) {
    QHttpMultiPart *multiPart = new QHttpMultiPart(QHttpMultiPart::FormDataType);
    QHttpPart imagePart;
    imagePart.setHeader(QNetworkRequest::ContentTypeHeader, QVariant("image/jpeg"));
    imagePart.setHeader(QNetworkRequest::ContentDispositionHeader, QVariant("form-data; name=\"file\"; filename=\"frame.jpg\""));
    imagePart.setBody(imageBytes);
    multiPart->append(imagePart);

    QUrl url(clientServerUrl() + "/analyze/frame");
    QUrlQuery query;
    query.addQueryItem("session_id", QString::number(m_sessionId));
    if (gazeEnabled) query.addQueryItem("gaze", "true");
    query.addQueryItem("relative_ts", QString::number(relativeSec));
    url.setQuery(query);

    QNetworkRequest request(url);
    m_transport.authorizeAttempt(request);
    auto *reply = m_transport.post(request, multiPart);
    multiPart->setParent(reply);
    m_frameReply = reply;

    connect(reply, &QNetworkReply::finished, this, [this, reply, tick, relativeSec]() {
        reply->deleteLater();
        if (m_frameReply != reply) return;
        m_frameReply.clear();
        if (reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt() == 429)
            m_nextCameraTick = tick + 2;
        const auto result = QJsonDocument::fromJson(reply->readAll()).object();
        if (reply->error() == QNetworkReply::NoError && result["status"].toString() == "processed"
            && result["violation"].isBool()) {
            if (gazeEnabled) emit gazeSample(relativeSec, result["eyes"].toArray().toVariantList());
            const int spacing = result["next_frame_interval_seconds"].toInt();
            if (spacing >= 2 && spacing <= 6)
                m_nextCameraTick = tick + spacing;
            if (result["violation"].toBool()) {
                emit violationDetected("anomaly_detected");
                emit continuousAnalysisFinished(false, "Violation detected!");
            } else {
                emit continuousAnalysisFinished(true, "Frame analyzed. No automated signals.");
            }
        } else {
            emit continuousAnalysisFinished(false, "Analysis unavailable. Data awaits review.");
        }
    });
}

void ContinuousAnalysisClient::sendAudioForAnalysis(const QByteArray &pcm, int relativeSeconds) {
    if (!m_analysisActive || m_sessionId <= 0 || pcm.isEmpty() || m_transport.authToken.isEmpty()) return;
    // Retain at most ten seconds waiting for HTTP. Original timestamps expose
    // any overflow/failure as a gap to the server; never splice unrelated PCM.
    if (m_audioQueue.size() >= 2) m_audioQueue.dequeue();
    m_audioQueue.enqueue(qMakePair(pcm, relativeSeconds));
    flushContinuousAudio();
}

void ContinuousAnalysisClient::flushContinuousAudio() {
    if (!m_analysisActive || m_audioPending || m_audioQueue.isEmpty()) return;
    const auto chunk=m_audioQueue.dequeue();
    const auto &pcm=chunk.first;
    const int relativeSeconds=chunk.second;
    const auto epoch=m_analysisEpoch;
    auto *parts=new QHttpMultiPart(QHttpMultiPart::FormDataType);
    QHttpPart audio; audio.setHeader(QNetworkRequest::ContentTypeHeader,"application/octet-stream");
    audio.setHeader(QNetworkRequest::ContentDispositionHeader,"form-data; name=\"file\"; filename=\"audio.pcm\""); audio.setBody(pcm); parts->append(audio);
    QNetworkRequest req(QUrl(clientServerUrl()+QString("/analyze/audio?session_id=%1&relative_ts=%2&sample_rate=16000").arg(m_sessionId).arg(relativeSeconds)));
    m_transport.authorizeAttempt(req);
    m_audioPending=true;
    auto *reply=m_transport.post(req,parts); parts->setParent(reply);
    connect(reply,&QNetworkReply::finished,this,[this,reply,epoch] {
        if (epoch!=m_analysisEpoch) { reply->deleteLater(); return; }
        m_audioPending=false;
        if (reply->error()!=QNetworkReply::NoError) emit continuousAnalysisFinished(false,"Audio analysis unavailable. The recording remains available for review.");
        reply->deleteLater();
        flushContinuousAudio();
    });
}
