#include "answer_sync.h"

#include <QFile>
#include <QJsonDocument>
#include <QJsonArray>
#include <QNetworkReply>
#include <QSaveFile>
#include <QRandomGenerator>

AnswerSync::AnswerSync() {
    m_retry.setSingleShot(true);
    connect(&m_retry, &QTimer::timeout, this, [this] {
        if (m_sessionId > 0 && !m_inFlight) sendLatest();
    });
}

qint64 AnswerSync::prepareSubmission(const QJsonObject &answers) {
    // A submit can beat the written-answer debounce. Never retry an older draft after it.
    m_latest = answers;
    if (m_sessionId > 0 && m_latest != m_serverAnswers && m_onDisk != m_latest && !writeDraft())
        emit saved(false);
    return revisionFor(answers);
}

qint64 AnswerSync::revisionFor(const QJsonObject &answers) {
    if (m_revision < 0) return -1; // Older server.
    if (m_revisionAnswers != answers) {
        m_revisionAnswers = answers;
        ++m_revision;
    }
    return m_revision;
}

QVariantMap AnswerSync::begin(int sessionId, const QString &path, const QJsonObject &serverAnswers,
                              qint64 serverRevision) {
    m_retry.stop();
    m_failures = 0;
    m_revision = serverRevision;
    m_revisionAnswers.reset();
    m_sessionId = sessionId;
    m_request = QNetworkRequest();
    m_path = path;
    m_inFlight = nullptr;
    m_latest = serverAnswers;
    m_serverAnswers = serverAnswers;
    m_serverKnown = true;
    m_conflicts.clear();
    m_onDisk.reset();

    QFile draft(path);
    if (sessionId > 0 && draft.open(QIODevice::ReadOnly)) {
        const auto document = QJsonDocument::fromJson(draft.readAll());
        draft.close();
        if (document.isObject()) {
            restoreDraft(document.object());
            if (m_latest == serverAnswers && m_conflicts.isEmpty() && m_onDisk == serverAnswers)
                QFile::remove(path);
        }
    }
    return m_latest.toVariantMap();
}

static bool isDraftAnswer(const QJsonValue &value) {
    if (value.isArray()) {
        const auto fields = value.toArray();
        if (fields.isEmpty() || fields.size() > 10) return false;
        for (const auto &field : fields)
            if (!field.isString() || field.toString().size() > 160) return false;
        return true;
    }
    return value.isString() ? value.toString().size() <= 4000 : value.toInt(-1) >= 0;
}

void AnswerSync::restoreDraft(const QJsonObject &draft) {
    // Older clients stored a plain answer map without a server snapshot.
    const bool legacy = !draft.contains("version");
    if (!legacy && (draft["version"].toInt() != 1 || draft["session"].toInt() != m_sessionId
                    || !draft["base"].isObject() || !draft["answers"].isObject())) return;

    const auto base = draft["base"].toObject();
    const auto local = legacy ? draft : draft["answers"].toObject();
    m_onDisk = local;
    const auto unresolved = draft["conflicts"].toObject();
    for (auto it = unresolved.begin(); it != unresolved.end(); ++it) {
        if (it.key().toInt() > 0 && isDraftAnswer(it.value()) && it.value() != m_serverAnswers.value(it.key()))
            m_conflicts.insert(it.key(), it.value().toVariant());
    }
    for (auto it = local.begin(); it != local.end(); ++it) {
        const auto question = it.key();
        const auto choice = it.value();
        if (question.toInt() <= 0 || !isDraftAnswer(choice)) continue;
        const auto current = m_serverAnswers.value(question);
        if (choice == current || choice == base.value(question)) continue;
        if (current == base.value(question)) {
            m_latest.insert(question, choice);
        } else {
            m_conflicts.insert(question, choice.toVariant());
        }
    }
}

bool AnswerSync::writeDraft() {
    const QJsonObject draft{{"version", 1}, {"session", m_sessionId},
                            {"conflicts", QJsonObject::fromVariantMap(m_conflicts)},
                            {"base", m_serverAnswers}, {"answers", m_latest}};
    QSaveFile file(m_path);
    const auto bytes = QJsonDocument(draft).toJson(QJsonDocument::Compact);
    if (!file.open(QIODevice::WriteOnly) || file.write(bytes) != bytes.size() || !file.commit())
        return false;
    m_onDisk = m_latest;
    return true;
}

void AnswerSync::resolve(const QString &question) {
    if (!m_conflicts.remove(question)) return;
    // The next save also records a decision to keep the server's answer.
    m_onDisk.reset();
    m_serverKnown = false;
}

void AnswerSync::save(const QVariantMap &answers, QNetworkAccessManager &network,
                      const QNetworkRequest &request) {
    if (m_sessionId <= 0) return;
    m_latest = QJsonObject::fromVariantMap(answers);
    if (m_serverKnown && m_serverAnswers == m_latest) return;

    if (m_onDisk != m_latest) {
        emit saving();
        if (!writeDraft()) {
            // A full disk must not prevent the server from saving answers.
            emit saved(false);
        }
    }
    m_network = &network;
    m_request = request;
    if (!m_inFlight && !m_retry.isActive()) sendLatest();
}

void AnswerSync::sendLatest() {
    // A lost response can mean the server committed the request. Even an
    // edit back to the previous value must then be explicitly confirmed.
    m_serverKnown = false;
    const auto revision = revisionFor(m_latest);
    if (revision >= 0) m_request.setRawHeader("X-Answer-Revision", QByteArray::number(revision));
    m_request.setTransferTimeout(10000);
    auto *reply = m_network->put(m_request, QJsonDocument(m_latest).toJson(QJsonDocument::Compact));
    m_inFlight = reply;
    connect(reply, &QNetworkReply::finished, this, [this, reply, revision, sent = m_latest] {
        reply->deleteLater();
        if (reply == m_inFlight) handleReply(reply, sent, revision);
    });
}

void AnswerSync::handleReply(QNetworkReply *reply, const QJsonObject &sent, qint64 revision) {
    m_inFlight = nullptr;
    const auto receipt = QJsonDocument::fromJson(reply->readAll()).object();
    const auto status = reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();
    if (status == 0 || status == 408 || status == 429 || status >= 500) {
        // Keep accepting local edits while offline. Send only the newest draft on retry.
        const int window = 1000 << qMin(m_failures, 3);
        ++m_failures;
        const int retryAfter = qBound(0, reply->rawHeader("Retry-After").toInt(), 30);
        m_retry.start(qMax(retryAfter * 1000, window / 2) + QRandomGenerator::global()->bounded(window));
    }
    if ((revision >= 0 && receipt["answerRevision"].toInteger(-1) != revision) ||
        reply->error() != QNetworkReply::NoError || receipt["id"].toInt() != m_sessionId ||
        !receipt["savedAnswers"].isObject() || receipt["savedAnswers"].toObject() != sent) {
        emit saved(false);
        return;
    }
    m_failures = 0;
    m_serverAnswers = sent;
    m_serverKnown = true;
    if (sent != m_latest) {
        if (!writeDraft()) emit saved(false);
        sendLatest();
        return;
    }
    if (m_conflicts.isEmpty()) {
        QFile::remove(m_path);
        m_onDisk.reset();
    } else if (!writeDraft()) {
        emit saved(false);
        return;
    }
    emit saved(true);
}

void AnswerSync::stop() {
    m_retry.stop();
    m_sessionId = 0;
    m_inFlight = nullptr;
    m_request = QNetworkRequest();
}

void AnswerSync::finish(const QJsonObject &acceptedAnswers) {
    stop();
    // After the deadline Core may grade an earlier snapshot.
    if (m_conflicts.isEmpty() && m_onDisk == acceptedAnswers) QFile::remove(m_path);
}
