#pragma once

#include <QElapsedTimer>
#include <QHash>
#include <QNetworkAccessManager>
#include <QVariantList>

class ExamCatalog final : public QObject {
    Q_OBJECT
  public:
    explicit ExamCatalog(QNetworkAccessManager &network, QObject *parent) : QObject(parent), m_network(network) {}

    void refresh(const QString &token);
    bool loading() const { return m_loading; }
    QVariantList exams() const { return m_exams; }
    QVariantMap find(int id) const;
    double serverTimeMs() const { return m_serverTime + (m_clock.isValid() ? m_clock.elapsed() : 0); }

  signals:
    void examsChanged();
    void loadingChanged();
    void loaded();
    void loadFailed(const QString &message);

  private:
    QNetworkAccessManager &m_network;
    QVariantList m_exams;
    QHash<int, int> m_deskChecks;
    bool m_loading = false;
    qint64 m_serverTime = 0;
    QElapsedTimer m_clock;
};
