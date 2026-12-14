#pragma once

#include <QJsonArray>
#include <QJsonObject>
#include <QObject>
#include <QPointer>
#include <QMediaPlayer>

class RecordingRecovery final : public QObject {
    Q_OBJECT
  public:
    void start(const QJsonArray &entries);
    void cancel();

  signals:
    void inspected(const QJsonObject &entry, qint64 durationMs);

  private:
    void inspectNext();
    QJsonArray m_pending;
    QPointer<QMediaPlayer> m_player;
    quint64 m_generation = 0;
};
