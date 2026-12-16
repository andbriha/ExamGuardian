#include "auth_service.h"
#include <QNetworkRequest>
#include <QJsonDocument>
#include <QJsonObject>
#include <QDebug>
#include "server_connection_policy.h"

AuthService::AuthService(QObject *parent) : QObject(parent) {
    m_manager = new QNetworkAccessManager(this);
    m_manager->setRedirectPolicy(QNetworkRequest::SameOriginRedirectPolicy);
    m_manager->setTransferTimeout(15000);
}

void AuthService::login(const QString &login, const QString &password, const QString &baseUrl) {
    if (!allowedClientOrigin(QUrl(baseUrl))) { emit loginFailed("Required HTTPS server address with a valid certificate."); return; }
    QNetworkRequest request(QUrl(baseUrl + "/api/Auth/login"));
    request.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");

    QJsonObject body;
    body["login"]    = login;
    body["password"] = password;

    QNetworkReply *reply = m_manager->post(request, QJsonDocument(body).toJson());

    connect(reply, &QNetworkReply::finished, this, [this, reply]() {
        if (reply->error() != QNetworkReply::NoError) {
            emit loginFailed(reply->errorString());
            reply->deleteLater();
            return;
        }

        QJsonDocument doc  = QJsonDocument::fromJson(reply->readAll());
        QJsonObject   root = doc.object();

        if (!root["succeeded"].toBool()) {
            emit loginFailed("Invalid username or password");
            reply->deleteLater();
            return;
        }

        QJsonObject resp = root["response"].toObject();
        if (resp["protocolVersion"].toInt() < 4) { emit loginFailed("Incompatible server version. Update API and AI together with the client."); reply->deleteLater(); return; }
        UserCredentials creds;
        creds.accessToken = resp["accessToken"].toString();
        creds.login       = resp["login"].toString();
        creds.role        = resp["role"].toString();
        creds.expiresAt = QDateTime::fromString(resp["expiresAt"].toString(),Qt::ISODateWithMs);

        emit loginSucceeded(creds);
        reply->deleteLater();
    });
}

void AuthService::refresh(const QString &baseUrl) {
    if (!allowedClientOrigin(QUrl(baseUrl))) { emit loginFailed("The server address does not comply with the policy HTTPS."); return; }
    QNetworkRequest request(QUrl(baseUrl + "/api/Auth/refresh"));
    request.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");

    // The same QNetworkAccessManager retains the HttpOnly refresh cookie.
    QNetworkReply *reply = m_manager->post(request, QByteArray());

    connect(reply, &QNetworkReply::finished, this, [this, reply]() {
        if (reply->error() != QNetworkReply::NoError) {
            const int status = reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();
            if (!status || status == 408 || status == 429 || status >= 500) {
                emit refreshDeferred();
                reply->deleteLater();
                return;
            }
            emit loginFailed("Session expired; sign in again");
            reply->deleteLater();
            return;
        }

        QJsonDocument doc  = QJsonDocument::fromJson(reply->readAll());
        QJsonObject   root = doc.object();

        if (!root["succeeded"].toBool()) {
            emit loginFailed("Invalid token");
            reply->deleteLater();
            return;
        }

        QJsonObject resp = root["response"].toObject();
        if (resp["protocolVersion"].toInt() < 4) { emit loginFailed("Incompatible server version. Update API and AI together with the client."); reply->deleteLater(); return; }
        UserCredentials creds;
        creds.accessToken = resp["accessToken"].toString();
        creds.login       = resp["login"].toString();
        creds.role        = resp["role"].toString();
        creds.expiresAt = QDateTime::fromString(resp["expiresAt"].toString(),Qt::ISODateWithMs);

        emit loginSucceeded(creds);
        reply->deleteLater();
    });
}
