#pragma once

#include <QJsonObject>
#include <QNetworkAccessManager>
#include <QObject>
#include <optional>

// One active attempt. The UI supplies fresh credentials on every save or retry.
class AnswerSync : public QObject {
    Q_OBJECT
public:
    QVariantMap begin(int sessionId, const QString &path, const QJsonObject &serverAnswers);
    QVariantMap conflicts() const { return m_conflicts; }
    void resolve(const QString &question);
    void save(const QVariantMap &answers, QNetworkAccessManager &network, const QNetworkRequest &request);
    void finish(const QJsonObject &acceptedAnswers);

signals:
    void saving();
    void saved(bool success);

private:
    void restoreDraft(const QJsonObject &draft);
    bool writeDraft();
    void sendLatest();
    void handleReply(QNetworkReply *reply, const QJsonObject &sent);

    int m_sessionId = 0;
    QString m_path;
    QJsonObject m_latest;
    QJsonObject m_serverAnswers;
    QVariantMap m_conflicts;
    bool m_serverKnown = true;
    std::optional<QJsonObject> m_onDisk;
    QNetworkAccessManager *m_network = nullptr;
    QNetworkRequest m_request;
    QNetworkReply *m_inFlight = nullptr;
};
