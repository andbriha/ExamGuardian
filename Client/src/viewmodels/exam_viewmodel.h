#include <QTimer>
#include <QElapsedTimer>
#pragma once
#include <QObject>
#include <QString>
#include <QVariantList>
#include <QVariantMap>
#include <QNetworkAccessManager>
#include <QDateTime>
#include "input_blocker.h"
#include "auth_service.h"
#include "answer_sync.h"
#include "listening_player.h"
#include "exams/exam_catalog.h"
#include "exams/interruption_client.h"

class ExamViewModel : public QObject {
    Q_OBJECT

    Q_PROPERTY(QString userLogin READ userLogin NOTIFY userChanged)
    Q_PROPERTY(QString userRole  READ userRole  NOTIFY userChanged)
    Q_PROPERTY(QString authToken READ authToken NOTIFY userChanged)
    Q_PROPERTY(ListeningPlayer* listening READ listening CONSTANT)
    Q_PROPERTY(QVariantList questions READ questions NOTIFY examLoaded)
    Q_PROPERTY(int durationSeconds READ durationSeconds NOTIFY examLoaded)
    Q_PROPERTY(bool recordScreen MEMBER m_recordScreen NOTIFY examLoaded)
    Q_PROPERTY(QString disconnectPolicy MEMBER m_disconnectPolicy NOTIFY examLoaded)
    Q_PROPERTY(bool recordQuestionActivity MEMBER m_recordQuestionActivity NOTIFY examLoaded)
    Q_PROPERTY(bool estimateGaze MEMBER m_estimateGaze NOTIFY examLoaded)
    Q_PROPERTY(bool requireDeskCamera READ requireDeskCamera NOTIFY examLoaded)
    Q_PROPERTY(bool allowDigitalScratchpad READ allowDigitalScratchpad NOTIFY examLoaded)
    Q_PROPERTY(QString examTitle READ examTitle NOTIFY examLoaded)
    Q_PROPERTY(bool catalogLoading READ catalogLoading NOTIFY catalogLoadingChanged)
    Q_PROPERTY(QVariantList availableExams READ availableExams NOTIFY availableExamsChanged)
    Q_PROPERTY(QVariantMap savedAnswers READ savedAnswers NOTIFY examLoaded)
    Q_PROPERTY(QVariantMap capturePlan READ capturePlan NOTIFY examLoaded)
    Q_PROPERTY(QVariantMap selectedExam READ selectedExam NOTIFY selectedExamChanged)
    Q_PROPERTY(QString serverUrl READ serverUrl NOTIFY userChanged)
    Q_PROPERTY(int sessionId READ sessionId NOTIFY sessionIdChanged)
    Q_PROPERTY(QStringList environmentOverrides READ environmentOverrides NOTIFY environmentOverridesChanged)

public:
    explicit ExamViewModel(QObject *parent = nullptr);

    Q_INVOKABLE bool setKeyBlock(bool enable);
    Q_INVOKABLE void reportFocusLoss();
    Q_INVOKABLE void reportEnvironmentObservation(const QString &type, const QString &details);
    Q_INVOKABLE void login(const QString &login, const QString &password);
    ListeningPlayer *listening() { return &m_listening; }
    Q_INVOKABLE void playQuestionAudio(int questionId);
    Q_INVOKABLE void loadExam();
    Q_INVOKABLE bool retryingQuestions() const { return m_retryQuestions && m_sessionId > 0 && !m_submitted; }
    Q_INVOKABLE void requestResume(int sessionId, const QString &reason, const QUrl &photo);
    Q_INVOKABLE void loadAvailableExams();
    Q_INVOKABLE double catalogTimeMs() const { return m_catalog.serverTimeMs(); }
    bool catalogLoading() const { return m_catalog.loading(); }
    Q_INVOKABLE void selectExam(int id);
    Q_INVOKABLE void acceptConsent(const QString &policyVersion);
    Q_INVOKABLE void setAdmissionToken(const QString &token) { m_admissionToken = token; }
    Q_INVOKABLE bool configureServer(const QString &url);
    Q_INVOKABLE void noteAnswerEdit(int id) { if (durationSeconds() > 0) m_editTimes[QString::number(id)] = elapsedSeconds(); }
    Q_INVOKABLE void saveAnswers(const QVariantMap &answers);
    Q_INVOKABLE void heartbeat();
    Q_INVOKABLE void runConnectionPreflight();
    Q_INVOKABLE double elapsedSeconds() const { return m_serverElapsed + (m_sessionClock.isValid() ? m_sessionClock.elapsed()/1000.0 : 0); }
    QVariantList availableExams() const { return m_catalog.exams(); }
    Q_INVOKABLE QVariantMap answerConflicts() const { return m_answerSync.conflicts(); }
    Q_INVOKABLE void resolveAnswer(const QString &question) { m_answerSync.resolve(question); }
    QVariantMap savedAnswers() const { return m_savedAnswers; }
    QString serverUrl() const;
    QVariantMap selectedExam() const { return m_selectedExam; }
    QVariantMap capturePlan() const { return m_capturePlan; }

    Q_INVOKABLE void submitAnswers(const QVariantMap &answers);
    Q_INVOKABLE void reportProhibitedProcess(const QString &processName);

    QString userLogin() const { return m_login; }
    QString userRole()  const { return m_role;  }
    QString authToken() const { return m_token; }

    QVariantList questions() const { return m_questions; }
    int durationSeconds() const { return qMax(0, m_durationSeconds - (m_sessionClock.isValid() ? int(m_sessionClock.elapsed()/1000) : 0)); }
    Q_INVOKABLE void setDeskCameraReady(bool ready) { m_deskCameraReady = ready; }
    bool requireDeskCamera() const { return m_requireDeskCamera; }
    bool allowDigitalScratchpad() const { return m_allowDigitalScratchpad; }
    QString examTitle() const { return m_examTitle; }
    int sessionId() const { return m_sessionId; }
    QStringList environmentOverrides() const { return m_environmentOverrides; }

signals:
    void loginFailed(const QString &error);
    void userChanged();
    void loginSucceeded(QString token);
    void authTokenChanged(QString token);
    void examLoaded();
    void availableExamsChanged();
    void catalogLoadingChanged();
    void catalogLoaded();
    void catalogLoadFailed(const QString &message);
    void selectedExamChanged();
    void examUpdated();
    void examLoadFailed(const QString &message);
    void resumeRequired(int sessionId);
    void resumeMessage(const QString &message);
    void sessionTerminated();
    void answersSaving();
    void answersSaved(bool success);
    void sessionIdChanged(int sessionId);
    void environmentOverridesChanged(const QStringList &overrides);
    void attemptReady(int sessionId, const QString &attemptToken, const QString &evidenceToken, int initialCameraDelay);
    void examScoreReceived(int score, int totalQuestions);
    void extensionPending();
    void extensionGranted();
    void durationUpdated();
    void timerResumed();
    void preflightFinished(bool ok, int latencyMs, const QString &message);
    void submitFinished(bool success, const QString &message);
    void prohibitedProcessAlert(const QString &processName);
    void observationCaptured(int sessionId, const QString &type, int relativeSeconds, const QString &metadata);

private:
    void loadQuestions();
    bool m_retryQuestions = false;
    Q_INVOKABLE void refreshAuthorization();
    void updateEnvironmentOverrides(const QStringList &overrides);
    InputBlocker m_inputBlocker;
    AuthService  m_auth;
    QTimer m_refreshTimer;
    QNetworkAccessManager m_net;
    ListeningPlayer m_listening;
    ExamCatalog m_catalog;
    InterruptionClient m_interruptions;

    QString m_login;
    QString m_role;
    QString m_token;

    QVariantList m_questions;
    int m_durationSeconds = 3600;
    QString m_examTitle = "Loading exam...";
    QVariantMap m_savedAnswers;
    QVariantMap m_editTimes;
    AnswerSync m_answerSync;
    bool m_submitted = false;
    QString m_admissionToken;
    void probeUpload(int generation, int remaining, QElapsedTimer timer);
    int m_probeGeneration = 0;
    int m_policyVersion = 1;
    bool m_consentAccepted = false;
    QString m_consentPolicyVersion;
    QStringList m_environmentOverrides;
    QHash<QString,double> m_lastObservation;
    QString m_attemptToken;
    QString m_evidenceToken;
    QVariantMap m_selectedExam, m_capturePlan;
    int m_examId = 0;
    bool m_deskCameraReady = false;
    bool m_recordScreen = true;
    QString m_disconnectPolicy;
    bool m_extended = false;
    bool m_recordQuestionActivity = false;
    bool m_estimateGaze = false;
    bool m_requireDeskCamera = false;
    bool m_allowDigitalScratchpad = false;
    int m_sessionId = 0;
    QDateTime m_examStartTime;
    QElapsedTimer m_sessionClock;
    double m_serverElapsed = 0;

};
