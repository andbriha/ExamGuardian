#pragma once

#include <QSet>
#include <QJsonArray>
#include <QJsonObject>

class UploadStore {
  public:
    static QString pathFor(const QString &token, const QString &server);
    void open(const QString &path);
    QString path() const { return m_path; }
    QString directory() const;
    bool saveQueue() const;
    bool saveTokens() const;
    int nextUpload(const QSet<QString> &deferredManifests, bool deferEvents = false) const;

    QJsonArray entries;
    QJsonObject evidenceTokens;

  private:
    QString m_path;
};
