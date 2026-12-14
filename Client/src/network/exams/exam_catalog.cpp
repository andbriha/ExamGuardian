#include "exam_catalog.h"
#include "client_config.h"
#include <QDateTime>
#include <QJsonArray>
#include <QJsonDocument>
#include <QNetworkReply>

QVariantMap ExamCatalog::find(int id) const {
    for (const auto &value : m_exams) {
        const auto exam = value.toMap();
        if (exam.value("id").toInt() == id)
            return exam;
    }
    return {};
}

void ExamCatalog::refresh(const QString &token) {
    if (m_loading || token.isEmpty())
        return;
    m_loading = true;
    emit loadingChanged();
    QNetworkRequest req(QUrl(clientServerUrl() + "/api/Exams"));
    req.setRawHeader("Authorization", ("Bearer " + token).toUtf8());
    auto *reply = m_network.get(req);
    connect(reply, &QNetworkReply::finished, this, [this, reply]() {
        m_loading = false;
        emit loadingChanged();
        QJsonParseError error;
        const auto document = QJsonDocument::fromJson(reply->readAll(), &error);
        if (reply->error() == QNetworkReply::NoError && error.error == QJsonParseError::NoError &&
            document.isArray()) {
            auto exams = document.array().toVariantList();
            if (!exams.isEmpty()) {
                const auto serverTime =
                    QDateTime::fromString(exams.first().toMap()["serverTimeUtc"].toString(), Qt::ISODateWithMs);
                if (serverTime.isValid()) {
                    m_serverTime = serverTime.toMSecsSinceEpoch();
                    m_clock.start();
                }
            }
            // Server time changes on every poll; do not rebuild unchanged cards or lose keyboard focus.
            for (auto &value : exams) {
                auto exam = value.toMap();
                exam.remove("serverTimeUtc");
                value = exam;
            }
            if (m_exams != exams) {
                m_exams = exams;
                emit examsChanged();
            }
            emit loaded();
        } else {
            emit loadFailed(QStringLiteral("Не вдалося оновити список. Перевірте з’єднання із сервером; повторна "
                                           "спроба відбудеться автоматично."));
        }
        reply->deleteLater();
    });
}
