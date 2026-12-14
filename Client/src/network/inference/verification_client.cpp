#include "verification_client.h"
#include "client_config.h"
#include "frame_encoder.h"
#include <QHttpMultiPart>
#include <QJsonDocument>
#include <QJsonObject>
#include <QUrlQuery>
#include <QDebug>
#include <QStringList>
#include <QElapsedTimer>
#include <QJsonArray>
#ifdef EXAMGUARDIAN_DEVELOPMENT
#include "development_viewmodel.h"
#endif


void VerificationClient::cancelVerification() {
    ++m_verificationEpoch;
    m_challengeId.clear();
    m_verificationPending = false;
    m_verificationAudioPending = false;
    m_verificationFailures = 0;
    m_verificationAudioBuffer.clear();
    ++m_verificationAudioStep;
}

void VerificationClient::suspendVerificationAudio(bool suspended) {
    m_verificationAudioSuspended = suspended;
    m_verificationAudioBuffer.clear();
    ++m_verificationAudioStep;
}

void VerificationClient::setVerificationTask(const QString &task) {
    m_verificationAudioBuffer.clear();
    ++m_verificationAudioStep;
    emit verificationAudioStatus("Мікрофон готовий. Спочатку дочекайтеся підказки до завдання.");
    emit challengeReceived(task);
}

void VerificationClient::fetchChallenge() {
    cancelVerification();
    const auto epoch = m_verificationEpoch;
#ifdef EXAMGUARDIAN_DEVELOPMENT
    if (DevelopmentViewModel::current && DevelopmentViewModel::current->bypass("biometricAdmission")) {
        fetchDevelopmentAdmission(epoch);
        return;
    }
#endif
    QNetworkRequest request(QUrl(clientServerUrl() + QString("/verify/challenge?client_protocol=4&exam_id=%1").arg(m_examId)));

    if (!m_transport.authToken.isEmpty()) {
        m_transport.authorizeAttempt(request);
    }

    QNetworkReply *reply = m_transport.get(request);

    connect(reply, &QNetworkReply::finished, this, [this, reply, epoch]() {
        if (epoch != m_verificationEpoch) { reply->deleteLater(); return; }
        if (reply->error() == QNetworkReply::NoError) {
            QJsonDocument doc = QJsonDocument::fromJson(reply->readAll());
            m_challengeId = doc.object()["challenge_id"].toString();
            QString task = doc.object()["task"].toString();
            if (doc.object()["protocol_version"].toInt() != 4 || m_challengeId.isEmpty() || (!QStringList{"turn_left", "turn_right", "nod", "look_up", "smile", "open_mouth", "close_eyes"}.contains(task))) emit verificationError(QString("Версії перевірки не збігаються: клієнт 4, сервер %1 (%2). Перезапустіть AI-сервіс та оновіть клієнт.").arg(doc.object()["protocol_version"].toInt()).arg(clientServerUrl()));
            else {
                emit verificationProgress(doc.object()["step"].toInt(1), doc.object()["total_steps"].toInt(3));
                setVerificationTask(task);
            }
        } else {
            emit verificationError("Не вдалося отримати завдання. Перевірте з’єднання та спробуйте повторно.");
        }
        reply->deleteLater();
    });
}

#ifdef EXAMGUARDIAN_DEVELOPMENT
void VerificationClient::fetchDevelopmentAdmission(quint64 epoch) {
    QNetworkRequest request(QUrl(clientServerUrl() + "/api/development/admissions"));
    m_transport.authorize(request);
    request.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");
    auto *reply = m_transport.post(request, QJsonDocument(QJsonObject{
        {"examId", m_examId}, {"overrides", QJsonArray{"biometricAdmission"}}
    }).toJson());
    connect(reply, &QNetworkReply::finished, this, [this, reply, epoch]() {
        if (epoch != m_verificationEpoch) { reply->deleteLater(); return; }
        const auto body = QJsonDocument::fromJson(reply->readAll()).object();
        const auto token = body["admissionToken"].toString();
        if (reply->error() != QNetworkReply::NoError || token.isEmpty() || !body["identityVerificationSkipped"].toBool()) {
            emit verificationError("DEV-пропуск не дозволений сервером. Увімкніть його на DEV-сервері або вимкніть перемикач і пройдіть звичайну перевірку.");
        } else {
            emit admissionReceived(token);
            emit verificationFinished(true, "development", "identity_skipped", 0);
        }
        reply->deleteLater();
    });
}
#endif

void VerificationClient::sendVerificationFrame(const QImage &currentFrame, const QString &task) {
    if (currentFrame.isNull() || m_verificationPending || m_challengeId.isEmpty()) return;
    m_verificationPending = true;
    const auto epoch = m_verificationEpoch;
    QElapsedTimer requestClock;
    requestClock.start();

    const auto frameBytes = FrameEncoder::verification(currentFrame);

    QHttpMultiPart *multiPart = new QHttpMultiPart(QHttpMultiPart::FormDataType);

    QHttpPart curPart;
    curPart.setHeader(QNetworkRequest::ContentTypeHeader, QVariant("image/jpeg"));
    curPart.setHeader(QNetworkRequest::ContentDispositionHeader, QVariant("form-data; name=\"current\"; filename=\"frame.jpg\""));
    curPart.setBody(frameBytes);
    multiPart->append(curPart);

    QUrl url(clientServerUrl() + "/verify/identity-and-liveness");
    QUrlQuery query;
    query.addQueryItem("task", task.startsWith("say_phrase:") ? "say_phrase" : task);
    query.addQueryItem("challenge_id", m_challengeId);
    url.setQuery(query);

    QNetworkRequest request(url);

    if (!m_transport.authToken.isEmpty()) {
        m_transport.authorizeAttempt(request);
    }

    QNetworkReply *reply = m_transport.post(request, multiPart);
    multiPart->setParent(reply);

    connect(reply, &QNetworkReply::finished, this, [this, reply, epoch, requestClock]() {
        if (epoch != m_verificationEpoch) { reply->deleteLater(); return; }
        m_verificationPending = false;
        if (reply->error() == QNetworkReply::NoError) {
            m_verificationFailures = 0;
            QJsonDocument doc = QJsonDocument::fromJson(reply->readAll());
            QJsonObject obj = doc.object();
            qInfo() << "[VERIFICATION] roundtrip_ms=" << requestClock.elapsed()
                    << "processing_ms=" << obj["processing_ms"].toDouble()
                    << "checkpoint=" << obj["identity_checkpoint"].toBool()
                    << "reason=" << obj["reason"].toString();
            if (obj["verified"].toBool()) emit admissionReceived(obj["admission_token"].toString());
            const QString nextTask = obj["next_task"].toString();
            if (obj.contains("step")) emit verificationProgress(obj["step"].toInt(), obj["total_steps"].toInt(3));
            emit verificationFinished(
                obj["verified"].toBool(),
                obj["stage"].toString(),
                obj["reason"].toString(),
                obj["id_distance"].toDouble()
                );
            if (!nextTask.isEmpty()) setVerificationTask(nextTask == "say_phrase" ? "say_phrase:" + obj["phrase"].toString() : nextTask);
        } else if ((reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt() == 429 || reply->error() == QNetworkReply::TimeoutError || reply->error() == QNetworkReply::TemporaryNetworkFailureError) && ++m_verificationFailures <= 3) {
            emit verificationFinished(false, "liveness", "server_busy", 0);
        } else {
            emit verificationError("Перевірку не підтверджено або завдання закінчилося. Запросіть нове завдання.");
        }
        reply->deleteLater();
    });
}

void VerificationClient::sendVerificationAudio(const QByteArray &pcm) {
    if (m_verificationAudioSuspended || m_challengeId.isEmpty() || pcm.isEmpty()) return;
    if (!m_verificationAudioBuffer.append(pcm)) emit verificationAudioStatus("Звук надходить швидше, ніж обробляється. Зробіть паузу й повторіть фразу.");
    flushVerificationAudio();
}

void VerificationClient::flushVerificationAudio() {
    if (m_verificationAudioSuspended || m_challengeId.isEmpty() || m_verificationAudioPending || m_verificationAudioBuffer.empty()) return;
    const QByteArray pcm = m_verificationAudioBuffer.take();
    const bool reset = m_verificationAudioBuffer.takeReset();
    const auto epoch = m_verificationEpoch;
    const auto audioStep = m_verificationAudioStep;
    auto *parts = new QHttpMultiPart(QHttpMultiPart::FormDataType);
    QHttpPart audio;
    audio.setHeader(QNetworkRequest::ContentTypeHeader, "application/octet-stream");
    audio.setHeader(QNetworkRequest::ContentDispositionHeader, "form-data; name=\"file\"; filename=\"audio.pcm\"");
    audio.setBody(pcm); parts->append(audio);
    QUrl url(clientServerUrl() + "/verify/audio");
    QUrlQuery query; query.addQueryItem("challenge_id", m_challengeId);
    if (reset) query.addQueryItem("reset_audio", "true");
    url.setQuery(query);
    QNetworkRequest request(url);
    m_transport.authorize(request);
    request.setTransferTimeout(15000);
    m_verificationAudioPending = true;
    auto *reply = m_transport.post(request, parts); parts->setParent(reply);
    connect(reply, &QNetworkReply::finished, this, [this, reply, epoch, audioStep] {
        if (epoch != m_verificationEpoch) { reply->deleteLater(); return; }
        m_verificationAudioPending = false;
        if (audioStep != m_verificationAudioStep) { reply->deleteLater(); flushVerificationAudio(); return; }
        if (reply->error() == QNetworkReply::NoError) {
            const auto result = QJsonDocument::fromJson(reply->readAll()).object();
            if (result.contains("speech_ready")) {
                if (!result["speech_ready"].toBool()) emit verificationAudioStatus("Спочатку дивіться прямо. Фразу скажіть після підказки.");
                else if (result["phrase_matched"].toBool()) emit verificationAudioStatus("Фразу підтверджено. Дивіться прямо в камеру.");
                else if (result["transcript"].toString().isEmpty()) emit verificationAudioStatus(
                    result["speech_detected"].toBool() ? "Слухаємо… Договоріть усі склади та зробіть коротку паузу."
                    : "Мовлення ще не чути. Скажіть показані склади звичайним голосом, близько до мікрофона.");
                else emit verificationAudioStatus("Почули: «" + result["transcript"].toString() + "». Договоріть фразу. Якщо звуки розпізнано неправильно — повторіть після паузи.");
                reply->deleteLater();
                flushVerificationAudio();
                return;
            }
            emit verificationAudioStatus(result["speech_detected"].toBool()
                ? "Мікрофон: мовлення виявлено (зміст фрази не перевіряється)"
                : "Мікрофон працює. Мовлення не виявлено.");
        } else {
            m_verificationAudioBuffer.clear();
            emit verificationAudioStatus("Звук не доставлено. Дочекайтеся з’єднання та повторіть фразу; перевірку не зараховано.");
        }
        reply->deleteLater();
        flushVerificationAudio();
    });
}
