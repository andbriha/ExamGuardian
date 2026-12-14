#include "recording_recovery.h"
#include <QTimer>
#include <QUrl>

void RecordingRecovery::cancel() {
    ++m_generation;
    m_pending = {};
    if (m_player) {
        m_player->disconnect(this);
        m_player->deleteLater();
        m_player.clear();
    }
}

void RecordingRecovery::start(const QJsonArray &entries) {
    cancel();
    for (const auto &value : entries) {
        const auto entry = value.toObject();
        if (entry.contains("ready") && !entry["ready"].toBool() && !entry["unrecoverable"].toBool())
            m_pending.append(entry);
    }
    inspectNext();
}

void RecordingRecovery::inspectNext() {
    if (m_pending.isEmpty())
        return;
    const auto entry = m_pending.takeAt(0).toObject();
    auto *player = new QMediaPlayer(this);
    m_player = player;
    auto *timeout = new QTimer(player);
    const auto generation = m_generation;
    auto finish = [this, generation, player, timeout, entry](qint64 duration) {
        if (generation != m_generation || m_player != player)
            return;
        timeout->stop();
        m_player.clear();
        player->disconnect(this);
        player->deleteLater();
        emit inspected(entry, duration);
        QTimer::singleShot(0, this, [this, generation] {
            if (generation == m_generation)
                inspectNext();
        });
    };
    connect(player, &QMediaPlayer::durationChanged, this, [finish](qint64 ms) {
        if (ms > 0)
            finish(ms);
    });
    connect(player, &QMediaPlayer::errorOccurred, this, [finish] { finish(0); });
    connect(timeout, &QTimer::timeout, this, [finish] { finish(0); });
    timeout->start(15000);
    player->setSource(QUrl::fromLocalFile(entry["path"].toString()));
}
