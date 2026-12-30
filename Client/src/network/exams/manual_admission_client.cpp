#include "manual_admission_client.h"
#include "client_config.h"
#include <QBuffer>
#include <QJsonDocument>
#include <QJsonObject>
#include <QNetworkReply>

ManualAdmissionClient::ManualAdmissionClient(QObject *parent) : QObject(parent) {
    m_network.setTransferTimeout(12000);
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

static QString encodeFrame(const QImage &frame) {
    if (frame.isNull()) return {};
    QBuffer buffer;
    buffer.open(QIODevice::WriteOnly);
    const auto image = frame.width() > 960 || frame.height() > 960
        ? frame.scaled(960, 960, Qt::KeepAspectRatio, Qt::SmoothTransformation) : frame;
    if (!image.save(&buffer, "JPEG", 82)) return {};
    return QString::fromLatin1(buffer.data().toBase64());
}

void ManualAdmissionClient::prepare(int examId, int version, const QImage &face) {
    cancel();
    m_face = encodeFrame(face);
    if (m_face.isEmpty()) {
        emit failed(tr("Face the camera and wait for a live frame before retrying."));
        return;
    }
    if (examId <= 0 || m_token.isEmpty()) {
        emit failed(tr("Sign in and select an exam before requesting manual check-in."));
        return;
    }
    QNetworkRequest request(QUrl(clientServerUrl() + QString("/api/Exams/%1/admission-requests/prepare").arg(examId)));
    request.setRawHeader("Authorization", ("Bearer " + m_token).toUtf8());
    request.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");
    auto *reply = m_network.post(request, QJsonDocument(QJsonObject{{"expectedPolicyVersion", version}}).toJson());
    connect(reply, &QNetworkReply::finished, this, [this, reply, examId, generation=m_generation] {
        const auto body = reply->readAll();
        const bool ok = reply->error() == QNetworkReply::NoError;
        reply->deleteLater();
        if (generation != m_generation) return;
        if (!ok) {
            if (QJsonDocument::fromJson(body).object()["code"] == "exam_updated") { emit examUpdated(); return; }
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
    const auto prompt = encodeFrame(frame);
    if (examId != m_activeExamId || requestId != m_activeRequestId || prompt.isEmpty() || m_face.isEmpty()) {
        emit failed(tr("Restart check-in to capture both photos."));
        return;
    }
    QJsonObject body{
        {"verificationPhoto", prompt}, {"cleanFacePhoto", m_face},
        {"failureReason", failureReason.trimmed().left(500)},
        {"studentNote", studentNote.trimmed().left(500)},
    };
    QNetworkRequest request(QUrl(clientServerUrl() +
                                 QString("/api/Exams/%1/admission-requests/%2/submit").arg(examId).arg(requestId)));
    request.setRawHeader("Authorization", ("Bearer " + m_token).toUtf8());
    request.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");
    auto *reply = m_network.post(request, QJsonDocument(body).toJson(QJsonDocument::Compact));
    connect(reply, &QNetworkReply::finished, this, [this, reply, examId, requestId, generation=m_generation] {
        const auto raw = reply->readAll();
        const bool ok = reply->error() == QNetworkReply::NoError;
        reply->deleteLater();
        if (m_generation != generation) return;
        if (!ok) {
            if (QJsonDocument::fromJson(raw).object()["code"] == "exam_updated") { emit examUpdated(); return; }
            emit failed(parseError(raw, tr("Could not send your check-in photo. Retry or contact your examiner.")));
            return;
        }
        m_activeExamId = examId;
        m_activeRequestId = requestId;
        m_notifiedWaitingRoom = false;
        m_face.clear();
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
    connect(reply, &QNetworkReply::finished, this, [this, reply, generation=m_generation] {
        handleStatus(reply, generation);
    });
}

void ManualAdmissionClient::confirm(const QString &challenge, const QImage &frame) {
    if (!m_polling || m_activeRequestId <= 0) return;
    const auto photo = encodeFrame(frame);
    if (photo.isEmpty()) {
        m_polling = false;
        emit failed(tr("Waiting for a fresh camera frame. Keep your face visible."));
        return;
    }
    QNetworkRequest request(QUrl(clientServerUrl() +
        QString("/api/Exams/%1/admission-requests/%2/confirm-open").arg(m_activeExamId).arg(m_activeRequestId)));
    request.setRawHeader("Authorization", ("Bearer " + m_token).toUtf8());
    request.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");
    auto *reply = m_network.post(request, QJsonDocument(QJsonObject{{"challenge", challenge}, {"photo", photo}}).toJson());
    connect(reply, &QNetworkReply::finished, this, [this, reply, generation=m_generation] {
        handleStatus(reply, generation);
    });
}

void ManualAdmissionClient::handleStatus(QNetworkReply *reply, int generation) {
    reply->deleteLater();
    if (generation != m_generation) return;
    m_polling = false;
    const auto raw = reply->readAll();
    const auto obj = QJsonDocument::fromJson(raw).object();
    const int http = reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();
    if (reply->error() != QNetworkReply::NoError || obj.isEmpty()) {
        if (obj["code"] == "exam_updated") { cancel(); emit examUpdated(); return; }
        if (http == 401 || http == 403 || http == 404 || ++m_failures >= 4) {
            cancel();
            emit denied(parseError(raw, tr("Check-in unavailable. Sign in again and retry.")));
        } else emit failed(tr("Check-in interrupted. Retrying..."));
        return;
    }
    m_failures = 0;
    const auto status = obj["status"].toString();
    const auto notes = obj["reviewerNotes"].toString().trimmed();
    if (obj["confirmOpenRequired"].toBool()) {
        m_polling = true;
        emit presenceRequested(obj["challenge"].toString());
    } else if (status == "ApprovedReady" && !obj["admissionToken"].toString().isEmpty()) {
        m_pollTimer.stop();
        m_activeExamId = m_activeRequestId = 0;
        emit approved(obj["admissionToken"].toString(), notes);
    } else if (status == "Pending" && obj["openingReview"].toBool()) {
        m_notifiedWaitingRoom = false;
        emit failed(tr("Your examiner will compare your new photo before you enter. Keep your face visible and this window open."));
    } else if (status.startsWith("Approved") && !m_notifiedWaitingRoom) {
        m_notifiedWaitingRoom = true;
        emit approvedWaitingRoom(notes);
    } else if (status != "Pending" && !status.startsWith("Approved")) {
        m_pollTimer.stop();
        m_activeExamId = m_activeRequestId = 0;
        emit denied(notes.isEmpty() ? tr("Check-in closed. Request a new prompt.") : notes);
    }
}

void ManualAdmissionClient::cancel() {
    ++m_generation;
    m_failures = 0;
    m_face.clear();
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
