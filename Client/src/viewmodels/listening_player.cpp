#include "listening_player.h"
#include <QNetworkReply>

ListeningPlayer::ListeningPlayer() {
    m_player.setAudioOutput(&m_output);
    connect(&m_player, &QMediaPlayer::mediaStatusChanged, this, [this](QMediaPlayer::MediaStatus status) {
        if (status == QMediaPlayer::EndOfMedia) setState("idle");
    });
    connect(&m_player, &QMediaPlayer::errorOccurred, this, [this] { setState("error"); });
}

ListeningPlayer::~ListeningPlayer() { stop(); }

void ListeningPlayer::setState(const QString &state) {
    if (m_state == state) return;
    m_state = state;
    emit stateChanged();
}

void ListeningPlayer::stop() {
    if (m_pending) {
        auto *reply = m_pending.data();
        m_pending.clear();
        reply->abort();
    }
    m_player.stop();
    m_player.setSource(QUrl());
    m_audio.close();
    m_audio.setData(QByteArray());
    m_questionId = 0;
    setState("idle");
}

void ListeningPlayer::play(QNetworkAccessManager &network, const QNetworkRequest &request, int questionId) {
    if (m_questionId == questionId && m_audio.isOpen() && m_state != "error") {
        m_player.setPosition(0);
        setState("playing");
        m_player.play();
        return;
    }
    stop();
    setState("loading");
    auto *reply = network.get(request);
    m_pending = reply;
    connect(reply, &QNetworkReply::finished, this, [this, reply, questionId] {
        reply->deleteLater();
        if (m_pending != reply) return;
        m_pending.clear();
        if (reply->error() != QNetworkReply::NoError || reply->bytesAvailable() > 5760044 ||
            reply->header(QNetworkRequest::ContentTypeHeader).toString() != "audio/wav") {
            setState("error");
            return;
        }
        m_audio.setData(reply->readAll());
        if (!m_audio.open(QIODevice::ReadOnly)) {
            setState("error");
            return;
        }
        m_questionId = questionId;
        setState("playing");
        m_player.setSourceDevice(&m_audio, QUrl("listening.wav"));
        m_player.play();
    });
}
