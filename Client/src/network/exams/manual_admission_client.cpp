#include "manual_admission_client.h"
#include "client_config.h"
#include <QBuffer>
#include <QJsonDocument>
#include <QJsonObject>
#include <QNetworkReply>

ManualAdmissionClient::ManualAdmissionClient(QObject *parent) : QObject(parent) {
    m_pollTimer.setInterval(3000);
    connect(&m_pollTimer, &QTimer::timeout, this, &ManualAdmissionClient::poll);
}

QString ManualAdmissionClient::parseError(const QByteArray &body, const QString &fallback) const {
    const auto doc = QJsonDocument::fromJson(body);
    if (doc.isObject()) {
        const auto msg = doc.object().value("message").toString().trimmed();
        if (!msg.isEmpty())
            return msg;
    }
    return fallback;
}

void ManualAdmissionClient::prepare(int examId) {
    cancel();
    if (examId <= 0 || m_token.isEmpty()) {
        emit failed(tr("Sign in and select an exam before requesting manual check-in."));
        return;
    }
    QNetworkRequest request(QUrl(clientServerUrl() + QString("/api/Exams/%1/admission-requests/prepare").arg(examId)));
    request.setRawHeader("Authorization", ("Bearer " + m_token).toUtf8());
    request.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");
    auto *reply = m_network.post(request, QByteArray("{}"));
    connect(reply, &QNetworkReply::finished, this, [this, reply, examId] {
        const auto body = reply->readAll();
        const bool ok = reply->error() == QNetworkReply::NoError;
        reply->deleteLater();
        if (!ok) {
            emit failed(parseError(body, tr("Could not start manual check-in. Check your connection or ask your examiner.")));
            return;
        }
        const auto obj = QJsonDocument::fromJson(body).object();
        const int id = obj.value("id").toInt();
        const QString promptText = obj.value("promptText").toString();
        const QString code = obj.value("verificationCode").toString();
        if (id <= 0 || promptText.isEmpty()) {
            emit failed(tr("Unexpected response from server while preparing manual check-in."));
            return;
        }
        m_activeExamId = examId;
        m_activeRequestId = id;
        m_notifiedWaitingRoom = false;
        emit prepared(id, promptText, code);
    });
}

void ManualAdmissionClient::submit(int examId, int requestId, const QImage &frame,
                                   const QString &failureReason, const QString &studentNote) {
    if (examId <= 0 || requestId <= 0 || m_token.isEmpty()) {
        emit failed(tr("Manual check-in session is no longer active. Request a new prompt."));
        return;
    }
    if (frame.isNull()) {
        emit failed(tr("No live camera frame available. Keep your face visible in the preview and try again."));
        return;
    }
    QImage scaled = (frame.width() > 960 || frame.height() > 960)
                        ? frame.scaled(960, 960, Qt::KeepAspectRatio, Qt::SmoothTransformation)
                        : frame;
    QBuffer jpeg;
    jpeg.open(QIODevice::WriteOnly);
    if (!scaled.save(&jpeg, "JPEG", 82) || jpeg.data().size() < 4) {
        emit failed(tr("Could not encode the camera frame. Check your camera and retry."));
        return;
    }
    QJsonObject body{
        {"photo", QString::fromLatin1(jpeg.data().toBase64())},
        {"failureReason", failureReason.trimmed().left(500)},
        {"studentNote", studentNote.trimmed().left(500)},
    };
    QNetworkRequest request(QUrl(clientServerUrl() +
                                 QString("/api/Exams/%1/admission-requests/%2/submit").arg(examId).arg(requestId)));
    request.setRawHeader("Authorization", ("Bearer " + m_token).toUtf8());
    request.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");
    auto *reply = m_network.post(request, QJsonDocument(body).toJson(QJsonDocument::Compact));
    connect(reply, &QNetworkReply::finished, this, [this, reply, examId, requestId] {
        const auto raw = reply->readAll();
        const bool ok = reply->error() == QNetworkReply::NoError;
        reply->deleteLater();
        if (!ok) {
            emit failed(parseError(raw, tr("Could not send your check-in photo. Retry or contact your examiner.")));
            return;
        }
        m_activeExamId = examId;
        m_activeRequestId = requestId;
        m_notifiedWaitingRoom = false;
        emit pending(requestId);
        m_pollTimer.start();
        poll();
    });
}

void ManualAdmissionClient::poll() {
    if (m_polling || m_activeExamId <= 0 || m_activeRequestId <= 0 || m_token.isEmpty())
        return;
    m_polling = true;
    const int examId = m_activeExamId;
    const int requestId = m_activeRequestId;
    QNetworkRequest request(QUrl(clientServerUrl() +
                                 QString("/api/Exams/%1/admission-requests/%2").arg(examId).arg(requestId)));
    request.setRawHeader("Authorization", ("Bearer " + m_token).toUtf8());
    auto *reply = m_network.get(request);
    connect(reply, &QNetworkReply::finished, this, [this, reply, examId, requestId] {
        m_polling = false;
        const auto raw = reply->readAll();
        const bool ok = reply->error() == QNetworkReply::NoError;
        reply->deleteLater();
        if (examId != m_activeExamId || requestId != m_activeRequestId)
            return;
        if (!ok)
            return;
        const auto obj = QJsonDocument::fromJson(raw).object();
        const QString status = obj.value("status").toString();
        const QString notes = obj.value("reviewerNotes").toString().trimmed();
        if (status == "Approved") {
            const bool open = obj.value("open").toBool();
            const QString token = obj.value("admissionToken").toString();
            if (open && !token.isEmpty()) {
                m_pollTimer.stop();
                m_activeExamId = 0;
                m_activeRequestId = 0;
                emit approved(token, notes);
            } else if (!m_notifiedWaitingRoom) {
                m_notifiedWaitingRoom = true;
                emit approvedWaitingRoom(notes);
            }
        } else if (status == "Denied" || status == "Expired" || status == "Cancelled") {
            m_pollTimer.stop();
            m_activeExamId = 0;
            m_activeRequestId = 0;
            const QString fallback = status == "Expired"
                                         ? tr("The manual check-in request expired. Request a new check-in prompt.")
                                         : tr("Examiner denied manual check-in.");
            emit denied(notes.isEmpty() ? fallback : notes);
        }
    });
}

void ManualAdmissionClient::cancel() {
    m_pollTimer.stop();
    m_polling = false;
    m_notifiedWaitingRoom = false;
    const int examId = m_activeExamId;
    const int requestId = m_activeRequestId;
    m_activeExamId = 0;
    m_activeRequestId = 0;
    if (examId <= 0 || requestId <= 0 || m_token.isEmpty())
        return;
    QNetworkRequest request(QUrl(clientServerUrl() +
                                 QString("/api/Exams/%1/admission-requests/%2/cancel").arg(examId).arg(requestId)));
    request.setRawHeader("Authorization", ("Bearer " + m_token).toUtf8());
    auto *reply = m_network.post(request, QByteArray());
    connect(reply, &QNetworkReply::finished, reply, &QObject::deleteLater);
}
