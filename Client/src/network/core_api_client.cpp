#include <QUrl>
#include <QFileInfo>
#include <QDir>
#include <QStorageInfo>
#include <utility>
#include <QUuid>
#include <QCryptographicHash>
#include "client_config.h"
#include "core_api_client.h"
#include <QHttpMultiPart>
#include <QFile>
#include <QNetworkReply>
#include <QJsonObject>
#include <QJsonDocument>
#include <QRandomGenerator>
#include <QDebug>

namespace {
int jitteredDelayMs(int baseMs, int maxJitterMs) {
    return baseMs + (maxJitterMs > 0 ? QRandomGenerator::global()->bounded(maxJitterMs + 1) : 0);
}

int retryAfterSeconds(const QNetworkReply *reply) {
    bool ok = false;
    const int value = QString::fromLatin1(reply->rawHeader("Retry-After")).trimmed().toInt(&ok);
    return ok ? qBound(0, value, 60) : 0;
}
}

CoreApiClient::CoreApiClient(QObject *parent) : QObject(parent) {
    m_manager = new QNetworkAccessManager(this);
    m_manager->setRedirectPolicy(QNetworkRequest::SameOriginRedirectPolicy);
    m_manager->setTransferTimeout(120000);
    connect(&m_recovery, &RecordingRecovery::inspected, this, [this](const QJsonObject &entry, qint64 duration) {
        const auto path = entry["path"].toString();
        if (duration > 0) {
            uploadVideoChunk(entry["sessionId"].toString(), entry["chunkIndex"].toInt(), path,
                             entry["stream"].toString(), entry["startOffsetSeconds"].toDouble(),
                             duration / 1000.0);
        } else {
            markUnrecoverable(path,
                              tr("An unfinished clip could not be read. The recording gap requires review."));
        }
    });
    m_eventRetry.setSingleShot(true);
    connect(&m_eventRetry, &QTimer::timeout, this, &CoreApiClient::pumpUploads);
    m_timelineRetry.setSingleShot(true);
    connect(&m_timelineRetry, &QTimer::timeout, this, &CoreApiClient::pumpUploads);
    m_retryTimer.setSingleShot(true);
    connect(&m_retryTimer, &QTimer::timeout, this, [this] { pumpUploads(); });
}

void CoreApiClient::queueTimeline(int sessionId, const QJsonArray &rows) {
    if (sessionId <= 0 || rows.isEmpty() || m_store.path().isEmpty()) return;
    const QJsonObject payload{{"eventId", QUuid::createUuid().toString(QUuid::WithoutBraces)}, {"rows", rows}};
    m_store.entries.append(QJsonObject{{"kind", "timeline"}, {"sessionId", QString::number(sessionId)}, {"payload", payload}});
    if (persistQueue()) pumpUploads();
}

void CoreApiClient::reportViolation(int sessionId, const QString &violationType, double confidence,
                                    int relativeTimestampSeconds, const QString &metadata) {
    if (m_store.path().isEmpty())
        return;
    QJsonObject json;
    json["examSessionId"] = sessionId;
    json["violationType"] = violationType;
    json["confidence"] = confidence;
    json["relativeTimestampSeconds"] = relativeTimestampSeconds;
    json["metadata"] = metadata;

    json["eventId"] = QUuid::createUuid().toString(QUuid::WithoutBraces);
    m_store.entries.append(
        QJsonObject{{"kind", "event"}, {"sessionId", QString::number(sessionId)}, {"payload", json}});
    if (persistQueue())
        pumpUploads();
}

void CoreApiClient::setAuthToken(const QString &token) {
    const auto queuePath = UploadStore::pathFor(token, clientServerUrl());
    m_authToken = queuePath.isEmpty() ? QString{} : token;
    if (queuePath == m_store.path()) {
        pumpUploads();
        return;
    }

    // A reply belongs to the queue that created it. Disconnect before abort(),
    // which may synchronously emit finished with an index from the old queue.
    m_retryTimer.stop();
    m_eventRetry.stop();
    m_deferredManifests.clear();
    m_timelineRetry.stop();
    m_timelineRetrySeconds = 1;
    for (auto *reply : m_manager->findChildren<QNetworkReply *>()) {
        reply->disconnect(this);
        if (reply->isRunning())
            reply->abort();
        reply->deleteLater();
    }
    m_recovery.cancel();
    m_uploadInFlight = false;
    m_retrySeconds = 1;
    m_attemptToken.clear();
    m_store.open(queuePath);
    emit pendingUploadsChanged(m_store.entries.size());
    if (!queuePath.isEmpty())
        m_recovery.start(m_store.entries);
    pumpUploads();
}

void CoreApiClient::setAttemptTokens(int sessionId, const QString &attempt, const QString &evidence) {
    if (m_store.path().isEmpty())
        return;
    m_attemptToken = attempt;
    m_store.evidenceTokens[QString::number(sessionId)] = evidence;
    if (!m_store.saveTokens())
        emit videoUploadFailed("Could not save the recording delivery authorization.");
    pumpUploads();
}
bool CoreApiClient::persistQueue() {
    if (m_store.path().isEmpty())
        return false;
    if (!m_store.saveQueue()) {
        emit videoUploadFailed("Could not save the video queue to disk.");
        return false;
    }
    emit pendingUploadsChanged(m_store.entries.size());
    return true;
}
void CoreApiClient::uploadVideoChunk(const QString &sessionId, int chunkIndex, const QString &filePath,
                                     const QString &stream, double startOffsetSeconds, double durationSeconds) {
    if (sessionId.toInt() <= 0 || chunkIndex <= 0 || m_store.path().isEmpty() ||
        QFileInfo(filePath).absoluteDir() != QFileInfo(m_store.path()).absoluteDir()) {
        emit videoUploadFailed("No confirmed session for recording.");
        return;
    }
    if (durationSeconds <= 0) {
        markUnrecoverable(filePath, "The recording is empty or unfinished. Evidence review is required.");
        return;
    }
    for (int i = 0; i < m_store.entries.size(); ++i) {
        auto entry = m_store.entries[i].toObject();
        if (entry["path"].toString() != filePath)
            continue;
        entry["ready"] = true;
        entry["durationSeconds"] = durationSeconds;
        entry["startOffsetSeconds"] = startOffsetSeconds;
        m_store.entries[i] = entry;
        if (persistQueue())
            pumpUploads();
        return;
    }
    m_store.entries.append(QJsonObject{{"sessionId", sessionId},
                                       {"chunkIndex", chunkIndex},
                                       {"path", filePath},
                                       {"ready", true},
                                       {"stream", stream},
                                       {"startOffsetSeconds", startOffsetSeconds},
                                       {"durationSeconds", durationSeconds}});
    if (persistQueue())
        pumpUploads();
}
qint64 CoreApiClient::availableRecordingBytes() const {
    return QStorageInfo(m_store.directory()).bytesAvailable();
}

QString CoreApiClient::beginRecording(int sessionId, const QString &stream, int index, double offset) {
    if (m_store.path().isEmpty() || sessionId <= 0)
        return {};
    // Leave space for the queue, drafts and final recorder writes.
    if (availableRecordingBytes() < 256LL * 1024 * 1024) {
        emit videoUploadFailed(tr("Recording paused. Free at least 256 MiB of local storage."));
        return {};
    }
    const auto path = m_store.directory() + QString("/%1_%2_%3_%4.mp4")
                                                .arg(stream)
                                                .arg(sessionId)
                                                .arg(index)
                                                .arg(QUuid::createUuid().toString(QUuid::WithoutBraces));
    m_store.entries.append(QJsonObject{{"sessionId", QString::number(sessionId)},
                                       {"chunkIndex", index},
                                       {"path", path},
                                       {"ready", false},
                                       {"stream", stream},
                                       {"startOffsetSeconds", offset}});
    if (!persistQueue()) {
        m_store.entries.removeLast();
        return {};
    }
    return QUrl::fromLocalFile(path).toString();
}
void CoreApiClient::finalizeEvidence(int sessionId, int cameraLast, int screenLast, int deskLast) {
    if (m_store.path().isEmpty())
        return;
    QJsonObject entry{{"kind", "finalize"},
                                       {"sessionId", QString::number(sessionId)},
                                       {"camera", cameraLast},
                                       {"screen", screenLast}};
    if (deskLast >= 0) entry.insert("desk", deskLast);
    m_store.entries.append(entry);
    if (persistQueue())
        pumpUploads();
}
void CoreApiClient::fetchNextChunkIndex(int sessionId, bool includeDesk, bool camera, bool screen) {
    if (m_store.path().isEmpty())
        return;
    m_startingIndices.clear();
    // Upload receipts may remove local entries while the server requests are in flight.
    for (const auto &value : std::as_const(m_store.entries)) {
        const auto entry = value.toObject();
        if (entry["sessionId"].toString().toInt() != sessionId || !entry.contains("chunkIndex"))
            continue;
        const auto stream = entry["stream"].toString();
        m_startingIndices[stream] = qMax(m_startingIndices.value(stream), entry["chunkIndex"].toInt());
    }
    QStringList streams;
    if (camera) streams << "camera";
    if (screen) streams << "screen";
    if (includeDesk) streams << "desk";
    if (!streams.isEmpty()) fetchStreamIndex(sessionId, streams, 0);
}

void CoreApiClient::fetchStreamIndex(int sessionId, const QStringList &streams, int position) {
    const auto stream = streams.at(position);
    QNetworkRequest req(
        QUrl(clientServerUrl() + QString("/api/video/%1/chunks?stream=%2").arg(sessionId).arg(stream)));
    req.setRawHeader("Authorization", ("Bearer " + m_authToken).toUtf8());
    req.setRawHeader("X-Evidence-Token", m_store.evidenceTokens[QString::number(sessionId)].toString().toUtf8());
    auto *reply = m_manager->get(req);
    connect(reply, &QNetworkReply::finished, this,
            [this, reply, sessionId, stream, streams, position, attempt = m_attemptToken]() {
                if (attempt != m_attemptToken) {
                    reply->deleteLater();
                    return;
                }
                const auto clips = QJsonDocument::fromJson(reply->readAll());
                if (reply->error() != QNetworkReply::NoError || !clips.isArray()) {
                    const int status = reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();
                    reply->deleteLater();
                    emit videoUploadFailed(tr("Could not verify the recording position. Check your connection."));
                    if (!status || status == 401 || status == 408 || status == 429 || status >= 500) {
                        QTimer::singleShot(jitteredDelayMs(3000, 2000), this, [this, sessionId, attempt, streams, position] {
                            if (attempt == m_attemptToken)
                                fetchStreamIndex(sessionId, streams, position);
                        });
                    }
                    return;
                }
                int last = m_startingIndices.value(stream);
                for (const auto &value : clips.array())
                    last = qMax(last, value.toObject()["chunkIndex"].toInt());
                m_startingIndices[stream] = last;
                if (position + 1 < streams.size())
                    fetchStreamIndex(sessionId, streams, position + 1);
                else
                    emit recordingReady(m_startingIndices.value("camera") + 1,
                                        m_startingIndices.value("screen") + 1,
                                        streams.contains("desk") ? m_startingIndices.value("desk") + 1 : 0);
                reply->deleteLater();
            });
}
void CoreApiClient::pumpUploads() {
    if (m_uploadInFlight || m_store.entries.isEmpty() || m_authToken.isEmpty())
        return;
    const int queueIndex = m_store.nextUpload(m_deferredManifests, m_eventRetry.isActive());
    if (queueIndex < 0)
        return;
    const auto entry = m_store.entries[queueIndex].toObject();
    if (m_timelineRetry.isActive() && entry["kind"].toString() == "timeline") return;
    const auto evidenceToken = m_store.evidenceTokens[entry["sessionId"].toString()].toString().toUtf8();
    if (evidenceToken.isEmpty())
        return;
    const auto kind = entry["kind"].toString();
    if (kind == "event" || kind == "timeline")
        sendObservation(queueIndex, entry, evidenceToken);
    else if (kind == "finalize")
        sendManifest(queueIndex, entry, evidenceToken);
    else
        sendClip(queueIndex, entry, evidenceToken);
}

void CoreApiClient::retryUpload(int httpStatus, int retryAfterSec) {
    if (httpStatus == 0) {
        m_retryTimer.start(jitteredDelayMs(m_retrySeconds * 1000, qMin(1000, m_retrySeconds * 500)));
    } else if (httpStatus == 429 || httpStatus >= 500) {
        const int baseSec = qMin(30, qMax(retryAfterSec, qMax(2, m_retrySeconds)));
        m_retryTimer.start(jitteredDelayMs(baseSec * 1000, 1500));
    } else {
        m_retryTimer.start(jitteredDelayMs(qMax(5, m_retrySeconds) * 1000, 1000));
    }
    m_retrySeconds = qMin(30, m_retrySeconds * 2);
}

void CoreApiClient::scheduleNextUpload(bool pace) {
    const int delay = (pace && m_store.entries.size() > 1) ? jitteredDelayMs(50, 200) : 0;
    QTimer::singleShot(delay, this, &CoreApiClient::pumpUploads);
}

// A receipt is durable only after the updated queue reaches disk.
// Leave the local clip in place when the write fails.
bool CoreApiClient::commitReceipt(int queueIndex) {
    m_retryTimer.stop();
    m_retrySeconds = 1;
    m_timelineRetry.stop();
    m_timelineRetrySeconds = 1;
    const auto entry = m_store.entries.takeAt(queueIndex);
    if (persistQueue())
        return true;
    m_store.entries.insert(queueIndex, entry);
    m_retryTimer.start(15000);
    return false;
}

void CoreApiClient::blockUpload(int queueIndex) {
    auto entry = m_store.entries[queueIndex].toObject();
    entry["blocked"] = true;
    m_store.entries[queueIndex] = entry;
    persistQueue();
    scheduleNextUpload();
}

void CoreApiClient::sendObservation(int queueIndex, const QJsonObject &entry, const QByteArray &evidenceToken) {
    const bool timeline = entry["kind"].toString() == "timeline";
    const QString path = timeline ? QString("/api/video/%1/timeline").arg(entry["sessionId"].toString())
                                  : QStringLiteral("/api/Violations/report");
    QNetworkRequest req(QUrl(clientServerUrl() + path));
    req.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");
    req.setRawHeader("Authorization", ("Bearer " + m_authToken).toUtf8());
    req.setRawHeader("X-Evidence-Token", evidenceToken);
    m_uploadInFlight = true;
    if (timeline) {
        req.setTransferTimeout(5000);
        req.setPriority(QNetworkRequest::LowPriority);
    }
    auto *reply = m_manager->post(req, QJsonDocument(entry["payload"].toObject()).toJson());
    connect(reply, &QNetworkReply::finished, this, [this, reply, entry, queueIndex] {
        m_uploadInFlight = false;
        const auto ack = QJsonDocument::fromJson(reply->readAll()).object();
        if (reply->error() == QNetworkReply::NoError &&
            ack["eventId"].toString() == entry["payload"].toObject()["eventId"].toString()) {
            if (commitReceipt(queueIndex))
                scheduleNextUpload();
        } else {
            const int status = reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();
            const int retryAfter = retryAfterSeconds(reply);
            if (entry["kind"].toString() == "timeline") {
                // Optional context must never block camera delivery or the manifest.
                if (status == 400 || status == 403 || status == 404 || status == 409 || status == 413) {
                    if (commitReceipt(queueIndex)) scheduleNextUpload();
                } else {
                    // Exponential backoff with jitter prevents synchronized retry storms.
                    if (status == 0)
                        m_timelineRetry.start(jitteredDelayMs(m_timelineRetrySeconds * 1000, qMin(1000, m_timelineRetrySeconds * 500)));
                    else
                        m_timelineRetry.start(jitteredDelayMs(qMax(retryAfter, 10) * 1000, 2000));
                    m_timelineRetrySeconds = qMin(30, m_timelineRetrySeconds * 2);
                    scheduleNextUpload();
                }
                reply->deleteLater();
                return;
            }
            if (status == 429) {
                m_eventRetry.start(jitteredDelayMs(qMax(retryAfter * 1000, 1500), 1500));
                scheduleNextUpload();
                reply->deleteLater();
                return;
            }
            emit videoUploadFailed("Observation saved locally; delivery not confirmed.");
            if (status == 400 || status == 403 || status == 404 || status == 409 || status == 413)
                blockUpload(queueIndex);
            else if (status != 401)
                retryUpload(status, retryAfter);
        }
        reply->deleteLater();
    });
}

void CoreApiClient::sendManifest(int queueIndex, const QJsonObject &entry, const QByteArray &evidenceToken) {
    QNetworkRequest req(
        QUrl(clientServerUrl() + QString("/api/video/%1/finalize").arg(entry["sessionId"].toString())));
    req.setRawHeader("Authorization", ("Bearer " + m_authToken).toUtf8());
    req.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");
    req.setRawHeader("X-Evidence-Token", evidenceToken);
    m_uploadInFlight = true;
    QJsonObject counts{{"camera", entry["camera"]}, {"screen", entry["screen"]}};
    if (entry["camera"].toInt() < 0) counts.remove("camera");
    if (entry.contains("desk")) counts.insert("desk", entry["desk"]);
    auto *reply = m_manager->post(req, QJsonDocument(counts).toJson());
    connect(reply, &QNetworkReply::finished, this, [this, reply, entry, queueIndex] {
        m_uploadInFlight = false;
        const auto receipt = QJsonDocument::fromJson(reply->readAll()).object();
        const auto delivery = receipt["status"].toString();
        const bool confirmed = reply->error() == QNetworkReply::NoError &&
                               receipt["sessionId"].toInt() == entry["sessionId"].toString().toInt() &&
                               (delivery == "Delivered" || delivery == "Partial");
        if (confirmed) {
            if (commitReceipt(queueIndex)) {
                emit evidenceFinalized(delivery);
                scheduleNextUpload();
            }
        } else {
            const int status = reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();
            emit videoUploadFailed("Evidence delivery status not confirmed (HTTP " + QString::number(status) +
                                   ").");
            // An earlier client may still be waiting for the attempt to finish.
            // Keep its manifest on disk without blocking subsequent media uploads.
            if (status == 409) {
                const auto id = entry["sessionId"].toString();
                m_deferredManifests.insert(id);
                QTimer::singleShot(jitteredDelayMs(12000, 5000), this, [this, id, owner = m_store.path()] {
                    if (owner == m_store.path() && m_deferredManifests.remove(id))
                        pumpUploads();
                });
                scheduleNextUpload();
            } else if (status == 400 || status == 403 || status == 404) {
                blockUpload(queueIndex);
            } else if (status != 401)
                retryUpload(status, retryAfterSeconds(reply));
        }
        reply->deleteLater();
    });
}

void CoreApiClient::sendClip(int queueIndex, const QJsonObject &entry, const QByteArray &evidenceToken) {
    if (entry.contains("ready") && !entry["ready"].toBool())
        return;
    const auto filePath = entry["path"].toString();
    auto *file = new QFile(filePath);
    if (!file->open(QIODevice::ReadOnly)) {
        delete file;
        markUnrecoverable(filePath, "A queued recording is unavailable. Evidence review is required.");
        return;
    }
    QCryptographicHash digest(QCryptographicHash::Sha256);
    digest.addData(file);
    const auto expectedHash = digest.result().toHex().toUpper();
    file->seek(0);
    auto *multiPart = new QHttpMultiPart(QHttpMultiPart::FormDataType);
    for (const auto &name : {QString("sessionId"), QString("chunkIndex"), QString("stream"),
                             QString("startOffsetSeconds"), QString("durationSeconds")}) {
        QHttpPart part;
        part.setHeader(QNetworkRequest::ContentDispositionHeader, "form-data; name=\"" + name + "\"");
        part.setBody(entry[name].toVariant().toString().toUtf8());
        multiPart->append(part);
    }
    QHttpPart video;
    video.setHeader(QNetworkRequest::ContentTypeHeader, "video/mp4");
    video.setHeader(QNetworkRequest::ContentDispositionHeader, "form-data; name=\"file\"; filename=\"chunk.mp4\"");
    video.setBodyDevice(file);
    file->setParent(multiPart);
    multiPart->append(video);
    QNetworkRequest req(QUrl(clientServerUrl() + "/api/video/upload-chunk"));
    req.setRawHeader("Authorization", ("Bearer " + m_authToken).toUtf8());
    req.setRawHeader("X-Evidence-Token", evidenceToken);
    req.setPriority(QNetworkRequest::LowPriority);
    m_uploadInFlight = true;
    auto *reply = m_manager->post(req, multiPart);
    multiPart->setParent(reply);
    connect(reply, &QNetworkReply::finished, this,
            [this, reply, entry, filePath, expectedHash, file, queueIndex]() {
                m_uploadInFlight = false;
                const auto ack = QJsonDocument::fromJson(reply->readAll()).object();
                const bool confirmed = ack["stream"].toString() == entry["stream"].toString() &&
                                       reply->error() == QNetworkReply::NoError &&
                                       ack["sha256"].toString().toLatin1() == expectedHash &&
                                       ack["chunkIndex"].toInt() == entry["chunkIndex"].toInt() &&
                                       ack["sessionId"].toInt() == entry["sessionId"].toString().toInt();
                if (confirmed) {
                    if (!commitReceipt(queueIndex)) {
                        reply->deleteLater();
                        return;
                    }
                    file->close();
                    QFile::remove(filePath);
                    emit videoUploadedSuccessfully(filePath);
                    scheduleNextUpload(true);
                } else {
                    emit videoUploadFailed("Video delivery not confirmed. The file has been saved for retry.");
                    const int status = reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();
                    // Authentication and immutable-content conflicts need attention, not an endless retry loop.
                    if (status == 400 || status == 403 || status == 404 || status == 409) {
                        blockUpload(queueIndex);
                    } else if (status != 401) {
                        retryUpload(status, retryAfterSeconds(reply));
                    }
                }
                reply->deleteLater();
            });
}

void CoreApiClient::markUnrecoverable(const QString &path, const QString &message) {
    for (int i = 0; i < m_store.entries.size(); ++i) {
        auto entry = m_store.entries[i].toObject();
        if (entry["path"].toString() == path) {
            entry["unrecoverable"] = true;
            m_store.entries[i] = entry;
            break;
        }
    }
    persistQueue();
    emit videoUploadFailed(message);
    scheduleNextUpload();
}
