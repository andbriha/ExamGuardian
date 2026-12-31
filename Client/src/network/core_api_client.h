#pragma once
#include <QObject>
#include <QNetworkAccessManager>
#include <QNetworkReply>
#include <QString>
#include <QJsonArray>
#include <QJsonObject>
#include <QTimer>
#include <QHash>
#include <QSet>
#include "recordings/recording_recovery.h"
#include "recordings/upload_store.h"

class CoreApiClient : public QObject {
    Q_OBJECT
  public:
    explicit CoreApiClient(QObject *parent = nullptr);
    void setAuthToken(const QString &token);
    void setAttemptTokens(int sessionId, const QString &attempt, const QString &evidence);
    void uploadVideoChunk(const QString &sessionId, int chunkIndex, const QString &filePath, const QString &stream,
                          double startOffsetSeconds, double durationSeconds);
    QString beginRecording(int sessionId, const QString &stream, int index, double offset);
    void finalizeEvidence(int sessionId, int cameraLast, int screenLast, int deskLast = -1);
    void fetchNextChunkIndex(int sessionId, bool includeDesk = false, bool camera = true, bool screen = true);
    int pendingUploads() const { return m_store.entries.size(); }
    void queueTimeline(int sessionId, const QJsonArray &rows);
    void reportViolation(int sessionId, const QString &violationType, double confidence,
                         int relativeTimestampSeconds, const QString &metadata = "{}");

  signals:
    void videoUploadedSuccessfully(const QString &filePath);
    void videoUploadFailed(const QString &error);
    void pendingUploadsChanged(int count);
    void recordingReady(int cameraIndex, int screenIndex, int deskIndex);
    void evidenceFinalized(const QString &status);

  protected:
    virtual qint64 availableRecordingBytes() const;

  private:
    UploadStore m_store;
    RecordingRecovery m_recovery;
    QHash<QString, int> m_startingIndices;
    QSet<QString> m_deferredManifests;
    QTimer m_eventRetry;
    QTimer m_timelineRetry;
    int m_timelineRetrySeconds = 1;
    void retryUpload(int httpStatus, int retryAfterSec = 0);
    void fetchStreamIndex(int sessionId, const QStringList &streams, int position);
    QNetworkAccessManager *m_manager;
    QString m_authToken;
    QString m_attemptToken;
    QTimer m_retryTimer;
    bool m_uploadInFlight = false;
    int m_retrySeconds = 1;
    bool persistQueue();
    void pumpUploads();
    void scheduleNextUpload(bool pace = false);
    bool commitReceipt(int queueIndex);
    void blockUpload(int queueIndex);
    void sendObservation(int queueIndex, const QJsonObject &entry, const QByteArray &evidenceToken);
    void sendManifest(int queueIndex, const QJsonObject &entry, const QByteArray &evidenceToken);
    void sendClip(int queueIndex, const QJsonObject &entry, const QByteArray &evidenceToken);
    void markUnrecoverable(const QString &path, const QString &message);
};
