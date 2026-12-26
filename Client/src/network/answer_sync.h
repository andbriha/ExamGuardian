#pragma once

#include <QJsonObject>
#include <QNetworkAccessManager>
#include <QObject>
#include <QTimer>
#include <optional>

// One active attempt. The UI supplies fresh credentials on every save or retry.
class AnswerSync : public QObject {
    Q_OBJECT
public:
    AnswerSync();
    QVariantMap begin(int sessionId, const QString &path, const QJsonObject &serverAnswers,
                      qint64 serverRevision = -1);
    qint64 prepareSubmission(const QJsonObject &answers);
    void stop();
    QVariantMap conflicts() const { return m_conflicts; }
    void resolve(const QString &question);
    void save(const QVariantMap &answers, QNetworkAccessManager &network, const QNetworkRequest &request);
    void finish(const QJsonObject &acceptedAnswers);

signals:
    void saving();
    void saved(bool success);

private:
    qint64 revisionFor(const QJsonObject &answers);
    void restoreDraft(const QJsonObject &draft);
    bool writeDraft();
    void sendLatest();
    void handleReply(QNetworkReply *reply, const QJsonObject &sent, qint64 revision);

    QTimer m_retry;
    int m_failures = 0;
    qint64 m_revision = -1;
    std::optional<QJsonObject> m_revisionAnswers;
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
