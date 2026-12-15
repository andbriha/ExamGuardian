#pragma once

#include <QAudioOutput>
#include <QBuffer>
#include <QMediaPlayer>
#include <QNetworkAccessManager>
#include <QPointer>

// Holds only the current clip in memory. The media backend never receives credentials.
class ListeningPlayer final : public QObject {
    Q_OBJECT
    Q_PROPERTY(QString state READ state NOTIFY stateChanged)
public:
    QString state() const { return m_state; }
    void play(QNetworkAccessManager &network, const QNetworkRequest &request, int questionId);
    Q_INVOKABLE void stop();

signals:
    void stateChanged();

private:
    friend class ListeningPlayerTest;
    void setState(const QString &state);
    QPointer<QNetworkReply> m_pending;
    QAudioOutput m_output;
    QBuffer m_audio;
    QMediaPlayer m_player;
    QString m_state = "idle";
    int m_questionId = 0;

public:
    ListeningPlayer();
    ~ListeningPlayer() override;
};
