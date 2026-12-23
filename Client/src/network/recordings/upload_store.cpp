#include "upload_store.h"
#include "local_token_protection.h"
#include <QCryptographicHash>
#include <QDir>
#include <QFileInfo>
#include <QJsonDocument>
#include <QSaveFile>
#include <QStandardPaths>
#include <QUuid>

QString UploadStore::pathFor(const QString &token, const QString &server) {
    const auto parts = token.split('.');
    const auto claims =
        parts.size() == 3
            ? QJsonDocument::fromJson(QByteArray::fromBase64(parts[1].toLatin1(), QByteArray::Base64UrlEncoding))
                  .object()
            : QJsonObject{};
    const auto userId = claims["sub"].toString();
    const auto directory =
        QStandardPaths::writableLocation(QStandardPaths::AppLocalDataLocation) + "/" +
        QString::fromLatin1(
            QCryptographicHash::hash(server.toUtf8(), QCryptographicHash::Sha256).toHex().left(16)) +
        "/" + userId;
    return QUuid(userId).isNull() ? QString{} : directory + "/uploads.json";
}

QString UploadStore::directory() const {
    return QFileInfo(m_path).absolutePath();
}

void UploadStore::open(const QString &path) {
    m_path = path;
    entries = {};
    evidenceTokens = {};
    if (path.isEmpty())
        return;

    QDir().mkpath(directory());
    QFile tokens(directory() + "/evidence-tokens.json");
    if (tokens.open(QIODevice::ReadOnly))
        evidenceTokens = QJsonDocument::fromJson(unprotectLocalTokens(tokens.readAll())).object();

    QFile manifest(path);
    if (manifest.open(QIODevice::ReadOnly))
        entries = QJsonDocument::fromJson(manifest.readAll()).array();
}

bool UploadStore::saveTokens() const {
    if (m_path.isEmpty())
        return false;
    QSaveFile file(directory() + "/evidence-tokens.json");
    if (!file.open(QIODevice::WriteOnly))
        return false;
    file.setPermissions(QFileDevice::ReadOwner | QFileDevice::WriteOwner);
    const auto data = protectLocalTokens(QJsonDocument(evidenceTokens).toJson());
    return !data.isEmpty() && file.write(data) == data.size() && file.commit();
}

bool UploadStore::saveQueue() const {
    if (m_path.isEmpty())
        return false;
    QSaveFile file(m_path);
    const auto data = QJsonDocument(entries).toJson(QJsonDocument::Compact);
    return file.open(QIODevice::WriteOnly) && file.write(data) == data.size() && file.commit();
}

int UploadStore::nextUpload(const QSet<QString> &deferredManifests, bool deferEvents) const {
    // Only unfinished work from the same attempt delays its final receipt.
    int optional = -1;
    QSet<QString> pending;
    for (int i = 0; i < entries.size(); ++i) {
        const auto item = entries[i].toObject();
        if (item["unrecoverable"].toBool() || item["blocked"].toBool())
            continue;
        const auto session = item["sessionId"].toString();
        if (evidenceTokens[session].toString().isEmpty())
            continue;
        if (deferEvents && item["kind"].toString() == "event") {
            pending.insert(session);
            continue;
        }
        if (item["kind"].toString() == "timeline") {
            if (optional < 0) optional = i;
            continue;
        }
        const bool finalizing = item["kind"].toString() == "finalize";
        const bool waiting = finalizing && (pending.contains(session) || deferredManifests.contains(session));
        if (!waiting && (!item.contains("ready") || item["ready"].toBool()))
            return i;
        pending.insert(session);
    }
    return optional;
}
