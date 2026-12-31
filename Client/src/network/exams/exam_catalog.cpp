#include "exam_catalog.h"
#include "client_config.h"
#include <QDateTime>
#include <QJsonArray>
#include <QJsonDocument>
#include <QNetworkReply>

QVariantMap ExamCatalog::find(int id) const {
    for (const auto &value : m_exams) {
        auto exam = value.toMap();
        if (exam.value("id").toInt() == id) {
            if (m_deskChecks.contains(id)) exam.insert("deskCheckHands", m_deskChecks.value(id));
            return exam;
        }
    }
    return {};
}

void ExamCatalog::refresh(const QString &token) {
    if (m_loading || token.isEmpty())
        return;
    m_loading = true;
    emit loadingChanged();
    QNetworkRequest req(QUrl(clientServerUrl() + "/api/Exams"));
    req.setRawHeader("X-Proctoring-Version", "1");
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
            // Keep per-refresh prompts out of the list model to preserve keyboard focus.
            m_deskChecks.clear();
            for (auto &value : exams) {
                auto exam = value.toMap();
                exam.remove("serverTimeUtc");
                const int hands = exam.take("deskCheckHands").toInt();
                if (hands == 1 || hands == 2) m_deskChecks.insert(exam.value("id").toInt(), hands);
                value = exam;
            }
            if (m_exams != exams) {
                m_exams = exams;
                emit examsChanged();
            }
            emit loaded();
        } else {
            emit loadFailed(QStringLiteral(
                "Could not refresh the list. Check your server connection; retry will happen automatically."));
        }
        reply->deleteLater();
    });
}
