#ifdef EXAMGUARDIAN_DEVELOPMENT
#include "development_viewmodel.h"
#endif
#include "client_config.h"
#include <QUrl>
#include <QImageReader>
#include <QBuffer>
#include <QSettings>
#include <QStandardPaths>
#include <QDir>
#include <QCryptographicHash>
#include "exam_viewmodel.h"
#include <QNetworkRequest>
#include <QNetworkReply>
#include <QJsonDocument>
#include <QJsonArray>
#include <QJsonObject>
#include <QDebug>

ExamViewModel::ExamViewModel(QObject *parent) : QObject(parent) {
    connect(&m_answerSync, &AnswerSync::saving, this, &ExamViewModel::answersSaving);
    connect(&m_answerSync, &AnswerSync::saved, this, &ExamViewModel::answersSaved);
    m_net.setTransferTimeout(15000);
    m_net.setRedirectPolicy(QNetworkRequest::SameOriginRedirectPolicy);
    m_refreshTimer.setSingleShot(true);
    connect(&m_refreshTimer, &QTimer::timeout, this, &ExamViewModel::refreshAuthorization);
    connect(&m_auth, &AuthService::refreshDeferred, this, [this] {
        if (!m_token.isEmpty()) m_refreshTimer.start(10000);
    });
    connect(&m_auth, &AuthService::loginSucceeded,
            this, [this](const UserCredentials &creds) {
                if (creds.role != "Student") { emit loginFailed("Для складання іспиту використайте обліковий запис студента."); return; }
                const bool initialLogin = m_token.isEmpty();
                m_login = creds.login;
                m_role  = creds.role;
                m_token = creds.accessToken;
                emit userChanged();
                emit authTokenChanged(m_token);
                if (initialLogin) emit loginSucceeded(m_token);
                if (creds.expiresAt.isValid()) m_refreshTimer.start(qMax(1000,int(QDateTime::currentDateTimeUtc().msecsTo(creds.expiresAt)-60000)));
            });

    connect(&m_auth, &AuthService::loginFailed,
            this, &ExamViewModel::loginFailed);
}

void ExamViewModel::refreshAuthorization() {
    m_refreshTimer.stop();
    m_auth.refresh(clientServerUrl());
}

bool ExamViewModel::setKeyBlock(bool enable) {
#ifdef EXAMGUARDIAN_DEVELOPMENT
    if(enable && DevelopmentViewModel::current && DevelopmentViewModel::current->bypass("keyboardHooks")) enable=false;
#endif
    const bool installed = m_inputBlocker.setKeyBlock(enable);
    if (!installed) emit examLoadFailed("Не вдалося встановити блокування середовища. Linux потребує X11.");
    return installed;
}

void ExamViewModel::login(const QString &login, const QString &password) {
    m_auth.login(login, password, clientServerUrl());
}


QString ExamViewModel::serverUrl() const { return clientServerUrl(); }
bool ExamViewModel::configureServer(const QString &value) {
    QUrl url(value.trimmed());
    if (!allowedClientOrigin(url) || !m_token.isEmpty()) return false;
    QSettings().setValue("serverUrl", url.toString());
    emit userChanged(); return true;
}
void ExamViewModel::loadAvailableExams() {
    if (m_catalogLoading || m_token.isEmpty()) return;
    m_catalogLoading = true;
    emit catalogLoadingChanged();
    QNetworkRequest req(QUrl(clientServerUrl() + "/api/Exams"));
    req.setRawHeader("Authorization", ("Bearer " + m_token).toUtf8());
    auto *reply = m_net.get(req);
    connect(reply, &QNetworkReply::finished, this, [this,reply]() {
        m_catalogLoading = false;
        emit catalogLoadingChanged();
        QJsonParseError error;
        const auto document = QJsonDocument::fromJson(reply->readAll(), &error);
        if (reply->error() == QNetworkReply::NoError && error.error == QJsonParseError::NoError && document.isArray()) {
            auto exams = document.array().toVariantList();
            if (!exams.isEmpty()) {
                const auto serverTime = QDateTime::fromString(exams.first().toMap()["serverTimeUtc"].toString(), Qt::ISODateWithMs);
                if (serverTime.isValid()) { m_catalogServerTime = serverTime.toMSecsSinceEpoch(); m_catalogClock.start(); }
            }
            // Server time changes on every poll; do not rebuild unchanged cards or lose keyboard focus.
            for (auto &value : exams) {
                auto exam = value.toMap();
                exam.remove("serverTimeUtc");
                value = exam;
            }
            if (m_availableExams != exams) {
                m_availableExams = exams;
                emit availableExamsChanged();
                emit selectedExamChanged();
            }
            emit catalogLoaded();
        } else {
            emit catalogLoadFailed(QStringLiteral("Не вдалося оновити список. Перевірте з’єднання із сервером; повторна спроба відбудеться автоматично."));
        }
        reply->deleteLater();
    });
}
void ExamViewModel::requestResume(int sessionId, const QString &reason, const QUrl &photo) {
    if (sessionId <= 0 || reason.trimmed().isEmpty() || m_token.isEmpty()) return;
    QJsonObject body{{"reason", reason.trimmed()}};
    if (!photo.isEmpty()) {
        QImageReader reader(photo.toLocalFile());
        reader.setAutoTransform(true);
        reader.setScaledSize(reader.size().scaled(1280, 1280, Qt::KeepAspectRatio));
        QBuffer jpeg;
        jpeg.open(QIODevice::WriteOnly);
        if (!photo.isLocalFile() || !reader.read().save(&jpeg, "JPEG", 80)) {
            emit resumeMessage(tr("Cannot read the selected photo."));
            return;
        }
        body["photo"] = QString::fromLatin1(jpeg.data().toBase64());
    }
    QNetworkRequest request(QUrl(clientServerUrl() + QString("/api/ExamSessions/%1/interruption").arg(sessionId)));
    request.setRawHeader("Authorization", ("Bearer " + m_token).toUtf8());
    request.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");
    auto *reply = m_net.post(request, QJsonDocument(body).toJson(QJsonDocument::Compact));
    connect(reply, &QNetworkReply::finished, this, [this, reply] {
        emit resumeMessage(reply->error() == QNetworkReply::NoError
            ? tr("Request sent. After approval, repeat verification to continue.")
            : tr("Request not confirmed. Check the connection or contact your teacher."));
        reply->deleteLater();
    });
}

void ExamViewModel::loadExam() {
    if (m_token.isEmpty() || m_admissionToken.isEmpty() || m_examId <= 0) { emit examLoadFailed("Спочатку оберіть іспит та пройдіть перевірку особи."); return; }
    QNetworkRequest req(QUrl(clientServerUrl() + "/api/ExamSessions/start"));
    req.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");
    req.setRawHeader("X-Session-Token", m_attemptToken.toUtf8());
    req.setRawHeader("Authorization", ("Bearer " + m_token).toUtf8());
    QJsonObject body{{"examId", m_examId}, {"admissionToken", m_admissionToken}};
    auto *reply = m_net.post(req, QJsonDocument(body).toJson());
    connect(reply, &QNetworkReply::finished, this, [this,reply]() {
        if (reply->error() != QNetworkReply::NoError) {
            const auto response = QJsonDocument::fromJson(reply->readAll()).object();
            if (response["code"].toString() == "resume_required")
                emit resumeRequired(response["sessionId"].toInt());
            const auto error = response["message"].toString(reply->errorString());
            emit examLoadFailed(error); reply->deleteLater(); return;
        }
        auto session = QJsonDocument::fromJson(reply->readAll()).object();
        m_sessionId = session["id"].toInt();
#ifdef EXAMGUARDIAN_DEVELOPMENT
        if(DevelopmentViewModel::current) DevelopmentViewModel::current->started(m_sessionId);
#endif
        m_attemptToken = session["attemptToken"].toString();
        m_evidenceToken = session["evidenceToken"].toString();
        if (m_sessionId <= 0 || m_attemptToken.isEmpty() || m_evidenceToken.isEmpty()) { emit examLoadFailed("Сервер не підтвердив спробу."); reply->deleteLater(); return; }
        m_examStartTime = QDateTime::fromString(session["startTime"].toString(), Qt::ISODateWithMs);
        const auto serverTime = QDateTime::fromString(session["serverTimeUtc"].toString(), Qt::ISODateWithMs);
        const auto deadline = QDateTime::fromString(session["deadlineUtc"].toString(), Qt::ISODateWithMs);
        m_serverElapsed = m_examStartTime.msecsTo(serverTime)/1000.0;
        m_sessionClock.start();
        m_durationSeconds = qMax(0, int(serverTime.secsTo(deadline)));
        m_submitted = false;
        const auto directory = QStandardPaths::writableLocation(QStandardPaths::AppLocalDataLocation)+"/"+QString::fromLatin1(QCryptographicHash::hash(clientServerUrl().toUtf8(),QCryptographicHash::Sha256).toHex().left(16))+"/"+session["studentId"].toString();
        QDir().mkpath(directory);
        const auto path = directory + QString("/answers_%1.json").arg(m_sessionId);
        const auto answers = session["savedAnswers"].toObject();
        const int activeSession = m_durationSeconds > 0 ? m_sessionId : 0;
        m_savedAnswers = m_answerSync.begin(activeSession, path, answers);
        emit sessionIdChanged(m_sessionId);
        emit attemptReady(m_sessionId,m_attemptToken,m_evidenceToken);
        QNetworkRequest detail(QUrl(clientServerUrl() + QString("/api/Exams/%1").arg(m_examId)));
        detail.setRawHeader("X-Session-Token", m_attemptToken.toUtf8());
        detail.setRawHeader("Authorization", ("Bearer " + m_token).toUtf8());
        auto *detailReply = m_net.get(detail);
        connect(detailReply, &QNetworkReply::finished, this, [this,detailReply]() {
            if (detailReply->error() != QNetworkReply::NoError) { emit examLoadFailed(detailReply->errorString()); detailReply->deleteLater(); return; }
            auto exam = QJsonDocument::fromJson(detailReply->readAll()).object();
            m_examTitle = exam["title"].toString();
            m_questions = exam["questions"].toArray().toVariantList();
            if (m_questions.isEmpty()) emit examLoadFailed("В іспиті немає доступних запитань.");
            else emit examLoaded();
            detailReply->deleteLater();
        });
        reply->deleteLater();
    });
}
void ExamViewModel::saveAnswers(const QVariantMap &answers) {
    if (m_sessionId <= 0 || m_submitted || m_durationSeconds <= 0) return;
    QNetworkRequest req(QUrl(clientServerUrl() + QString("/api/ExamSessions/%1/answers").arg(m_sessionId)));
    req.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");
    req.setRawHeader("X-Session-Token", m_attemptToken.toUtf8());
    req.setRawHeader("Authorization", ("Bearer " + m_token).toUtf8());
    m_answerSync.save(answers, m_net, req);
}

void ExamViewModel::heartbeat() {
    if (m_sessionId <= 0) return;
    QNetworkRequest req(QUrl(clientServerUrl() + QString("/api/ExamSessions/%1/heartbeat").arg(m_sessionId)));
    req.setRawHeader("X-Session-Token", m_attemptToken.toUtf8());
    req.setRawHeader("Authorization", ("Bearer " + m_token).toUtf8());
    auto *reply = m_net.post(req, QByteArray());
    connect(reply, &QNetworkReply::finished, this, [this,reply,attempt=m_attemptToken]() {
        const int status = reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();
        const bool finished = status == 200 && QJsonDocument::fromJson(reply->readAll()).object()["isFinished"].toBool();
        if (!m_submitted && attempt == m_attemptToken && (finished || status == 403 || status == 409)) {
            m_submitted = true;
            emit sessionTerminated();
        }
        reply->deleteLater();
    });
}

void ExamViewModel::submitAnswers(const QVariantMap &answers) {
    if (m_token.isEmpty()) {
        emit submitFinished(false, "Немає авторизації. Відповіді не передано.");
        return;
    }

    QUrl url(clientServerUrl() + QString("/api/Exams/%1/submit").arg(m_examId));
    QNetworkRequest request(url);
    request.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");
    request.setRawHeader("X-Session-Token", m_attemptToken.toUtf8());
    request.setRawHeader("Authorization", ("Bearer " + m_token).toUtf8());

    QJsonObject answersJson;
    for (auto it = answers.begin(); it != answers.end(); ++it) {
        answersJson.insert(it.key(), it.value().toInt());
    }

    QJsonObject body;
    body["sessionId"] = m_sessionId;
    body["answers"] = answersJson;

    QNetworkReply *reply = m_net.post(request, QJsonDocument(body).toJson());
    connect(reply, &QNetworkReply::finished, this, [this, reply, attempt = m_attemptToken]() {
        if (attempt != m_attemptToken || m_submitted) {
            reply->deleteLater();
            return;
        }
        if (reply->error() == QNetworkReply::NoError) {
            QJsonDocument doc = QJsonDocument::fromJson(reply->readAll());
            const auto session = doc.object()["session"].toObject();
            if (session["id"].toInt() != m_sessionId || !session["isFinished"].toBool()
                || !session["savedAnswers"].isObject() || !session["scoreCalculated"].isBool()) {
                emit submitFinished(false, tr("The server did not confirm this submission."));
                reply->deleteLater();
                return;
            }
            m_submitted = true;
            m_answerSync.finish(session["savedAnswers"].toObject());
            if (!session["scoreCalculated"].toBool()) {
                emit submitFinished(true,"Спробу завершено без розрахованого бала. Результат потребує розбору викладача.");
                reply->deleteLater(); return;
            }
            int score = doc.object()["score"].toInt();
            int total = m_questions.size();
            emit examScoreReceived(score, total);
            emit submitFinished(true, QString("Відповіді прийнято. Результат: %1 / 100. Висновок прокторингу надасть викладач.").arg(score));
        } else {
            if (reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt() == 403) {
                m_submitted = true;
                emit sessionTerminated();
            } else {
                emit submitFinished(false, reply->errorString());
            }
        }
        reply->deleteLater();
    });
}

void ExamViewModel::reportEnvironmentObservation(const QString &type, const QString &details) {
    if (m_sessionId <= 0 || m_submitted) return;
    const double seconds=elapsedSeconds(); const auto key=type+":"+details;
    if (m_lastObservation.contains(key) && seconds-m_lastObservation[key]<15) return;
    m_lastObservation[key]=seconds;
    emit observationCaptured(m_sessionId,type,int(seconds),QString::fromUtf8(QJsonDocument(QJsonObject{{"details",details},{"source","client"}}).toJson(QJsonDocument::Compact)));
}
void ExamViewModel::reportProhibitedProcess(const QString &processName) {
    reportEnvironmentObservation("prohibited_app",processName);
    emit prohibitedProcessAlert(processName);
}
void ExamViewModel::reportFocusLoss() { reportEnvironmentObservation("app_switched","Application lost focus"); }
