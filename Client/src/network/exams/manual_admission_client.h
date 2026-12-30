#pragma once

#include <QImage>
#include <QNetworkAccessManager>
#include <QObject>
#include <QString>
#include <QTimer>

class ManualAdmissionClient final : public QObject {
    Q_OBJECT
  public:
    explicit ManualAdmissionClient(QObject *parent = nullptr);

    void setAuthToken(const QString &token) { m_token = token; }
    void prepare(int examId, int version, const QImage &face);
    void confirm(const QString &challenge, const QImage &frame);
    void submit(int examId, int requestId, const QImage &frame, const QString &failureReason, const QString &studentNote);
    void cancel();

  signals:
    void presenceRequested(const QString &challenge);
    void examUpdated();
    void prepared(int requestId, const QString &promptText, const QString &code);
    void pending(int requestId);
    void approvedWaitingRoom(const QString &reviewerNotes);
    void approved(const QString &admissionToken, const QString &reviewerNotes);
    void denied(const QString &message);
    void failed(const QString &message);

  private:
    void poll();
    void handleStatus(QNetworkReply *reply, int generation);
    int m_generation = 0;
    int m_failures = 0;
    QString m_face;
    QString parseError(const QByteArray &body, const QString &fallback) const;

    QNetworkAccessManager m_network;
    QTimer m_pollTimer;
    QString m_token;
    int m_activeExamId = 0;
    int m_activeRequestId = 0;
    bool m_polling = false;
    bool m_notifiedWaitingRoom = false;
};
