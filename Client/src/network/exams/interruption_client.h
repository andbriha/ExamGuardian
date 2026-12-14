#pragma once

#include <QNetworkAccessManager>

class InterruptionClient final : public QObject {
    Q_OBJECT
  public:
    explicit InterruptionClient(QNetworkAccessManager &network, QObject *parent)
        : QObject(parent), m_network(network) {}

    void requestResume(const QString &token, int sessionId, const QString &reason, const QUrl &photo);

  signals:
    void finished(const QString &message);

  private:
    QNetworkAccessManager &m_network;
};
