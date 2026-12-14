#pragma once
#include <QNetworkAccessManager>
#include <QNetworkReply>

class InferenceTransport final : public QNetworkAccessManager {
public:
    explicit InferenceTransport(QObject *parent) : QNetworkAccessManager(parent) {
        setRedirectPolicy(QNetworkRequest::SameOriginRedirectPolicy);
        setTransferTimeout(15000);
    }

    void authorize(QNetworkRequest &request) const {
        request.setRawHeader("Authorization", ("Bearer " + authToken).toUtf8());
    }

    void authorizeAttempt(QNetworkRequest &request) const {
        authorize(request);
        request.setRawHeader("X-Session-Token", attemptToken.toUtf8());
    }

    QString authToken;
    QString attemptToken;
};
