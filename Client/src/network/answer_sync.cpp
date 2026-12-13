#include "answer_sync.h"

#include <QFile>
#include <QJsonDocument>
#include <QNetworkReply>
#include <QSaveFile>

QVariantMap AnswerSync::begin(int sessionId, const QString &path, const QJsonObject &serverAnswers) {
    m_sessionId = sessionId;
    m_request = QNetworkRequest();
    m_path = path;
    m_inFlight = nullptr;
    m_latest = serverAnswers;
    m_confirmed = serverAnswers;
    m_onDisk.reset();

    QFile draft(path);
    if (sessionId > 0 && draft.open(QIODevice::ReadOnly)) {
        const auto document = QJsonDocument::fromJson(draft.readAll());
        if (document.isObject()) {
            m_latest = document.object();
            m_onDisk = m_latest;
            m_confirmed.reset();
        }
    }
    return m_latest.toVariantMap();
}

void AnswerSync::save(const QVariantMap &answers, QNetworkAccessManager &network,
                      const QNetworkRequest &request) {
    if (m_sessionId <= 0) return;
    m_latest = QJsonObject::fromVariantMap(answers);
    if (!m_inFlight && m_confirmed == m_latest) return;

    if (m_onDisk != m_latest) {
        emit saving();
        QSaveFile draft(m_path);
        const auto data = QJsonDocument(m_latest).toJson(QJsonDocument::Compact);
        if (draft.open(QIODevice::WriteOnly) && draft.write(data) == data.size() && draft.commit()) {
            m_onDisk = m_latest;
        } else {
            // A full disk must not prevent the server from saving answers.
            emit saved(false);
        }
    }
    m_network = &network;
    m_request = request;
    if (!m_inFlight) sendLatest();
}

void AnswerSync::sendLatest() {
    // A lost response can mean the server committed the request. Even an
    // edit back to the previous value must then be explicitly confirmed.
    m_confirmed.reset();
    auto *reply = m_network->put(m_request, QJsonDocument(m_latest).toJson(QJsonDocument::Compact));
    m_inFlight = reply;
    connect(reply, &QNetworkReply::finished, this, [this, reply, sent = m_latest] {
        reply->deleteLater();
        if (reply == m_inFlight) handleReply(reply, sent);
    });
}

void AnswerSync::handleReply(QNetworkReply *reply, const QJsonObject &sent) {
    m_inFlight = nullptr;
    const auto receipt = QJsonDocument::fromJson(reply->readAll()).object();
    if (reply->error() != QNetworkReply::NoError || receipt["id"].toInt() != m_sessionId ||
        !receipt["savedAnswers"].isObject() || receipt["savedAnswers"].toObject() != sent) {
        emit saved(false);
        return; // The existing five-second timer retries the latest draft.
    }
    if (sent != m_latest) {
        sendLatest();
        return;
    }
    m_confirmed = sent;
    QFile::remove(m_path);
    m_onDisk.reset();
    emit saved(true);
}

void AnswerSync::finish(const QJsonObject &acceptedAnswers) {
    m_sessionId = 0;
    m_inFlight = nullptr;
    // After the deadline Core may grade an earlier snapshot.
    if (m_onDisk == acceptedAnswers) QFile::remove(m_path);
    m_request = QNetworkRequest();
}
