#include "interruption_client.h"
#include "client_config.h"
#include <QBuffer>
#include <QImageReader>
#include <QJsonDocument>
#include <QJsonObject>
#include <QNetworkReply>

void InterruptionClient::requestResume(const QString &token, int sessionId, const QString &reason,
                                       const QUrl &photo) {
    if (sessionId <= 0 || reason.trimmed().isEmpty() || token.isEmpty())
        return;
    QJsonObject body{{"reason", reason.trimmed()}};
    if (!photo.isEmpty()) {
        QImageReader reader(photo.toLocalFile());
        reader.setAutoTransform(true);
        reader.setScaledSize(reader.size().scaled(1280, 1280, Qt::KeepAspectRatio));
        QBuffer jpeg;
        jpeg.open(QIODevice::WriteOnly);
        if (!photo.isLocalFile() || !reader.read().save(&jpeg, "JPEG", 80)) {
            emit finished(tr("Cannot read the selected photo."));
            return;
        }
        body["photo"] = QString::fromLatin1(jpeg.data().toBase64());
    }
    QNetworkRequest request(QUrl(clientServerUrl() + QString("/api/ExamSessions/%1/interruption").arg(sessionId)));
    request.setRawHeader("Authorization", ("Bearer " + token).toUtf8());
    request.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");
    auto *reply = m_network.post(request, QJsonDocument(body).toJson(QJsonDocument::Compact));
    connect(reply, &QNetworkReply::finished, this, [this, reply] {
        emit finished(reply->error() == QNetworkReply::NoError
                          ? tr("Request sent. After approval, repeat verification to continue.")
                          : tr("Request not confirmed. Check the connection or contact your teacher."));
        reply->deleteLater();
    });
}
