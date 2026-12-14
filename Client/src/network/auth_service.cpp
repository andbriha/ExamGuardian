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
    if (!allowedClientOrigin(QUrl(baseUrl))) { emit loginFailed("Потрібна HTTPS-адреса сервера з дійсним сертифікатом."); return; }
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
            emit loginFailed("Невірний логін або пароль");
            reply->deleteLater();
            return;
        }

        QJsonObject resp = root["response"].toObject();
        if (resp["protocolVersion"].toInt() < 4) { emit loginFailed("Версія сервера несумісна. Оновіть API та AI разом із клієнтом."); reply->deleteLater(); return; }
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
    if (!allowedClientOrigin(QUrl(baseUrl))) { emit loginFailed("Адреса сервера не відповідає політиці HTTPS."); return; }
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
            emit loginFailed("Сесія закінчилась, увійдіть знову");
            reply->deleteLater();
            return;
        }

        QJsonDocument doc  = QJsonDocument::fromJson(reply->readAll());
        QJsonObject   root = doc.object();

        if (!root["succeeded"].toBool()) {
            emit loginFailed("Токен недійсний");
            reply->deleteLater();
            return;
        }

        QJsonObject resp = root["response"].toObject();
        if (resp["protocolVersion"].toInt() < 4) { emit loginFailed("Версія сервера несумісна. Оновіть API та AI разом із клієнтом."); reply->deleteLater(); return; }
        UserCredentials creds;
        creds.accessToken = resp["accessToken"].toString();
        creds.login       = resp["login"].toString();
        creds.role        = resp["role"].toString();
        creds.expiresAt = QDateTime::fromString(resp["expiresAt"].toString(),Qt::ISODateWithMs);

        emit loginSucceeded(creds);
        reply->deleteLater();
    });
}
