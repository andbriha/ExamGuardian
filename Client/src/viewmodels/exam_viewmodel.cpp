#ifdef EXAMGUARDIAN_DEVELOPMENT
#include "development_viewmodel.h"
#endif
#include "client_config.h"
#include <QUrl>
#include <QSettings>
#include <QStandardPaths>
#include <QDir>
#include <QCryptographicHash>
#include "exam_viewmodel.h"
#include <QNetworkRequest>
#include <QRandomGenerator>
#include <QNetworkReply>
#include <QJsonDocument>
#include <QJsonArray>
#include <QJsonObject>
#include <QDebug>

ExamViewModel::ExamViewModel(QObject *parent)
    : QObject(parent), m_catalog(m_net, this), m_interruptions(m_net, this) {
    connect(&m_catalog, &ExamCatalog::loadingChanged, this, &ExamViewModel::catalogLoadingChanged);
    connect(&m_catalog, &ExamCatalog::loaded, this, &ExamViewModel::catalogLoaded);
    connect(&m_catalog, &ExamCatalog::loadFailed, this, &ExamViewModel::catalogLoadFailed);
    connect(&m_catalog, &ExamCatalog::examsChanged, this, &ExamViewModel::availableExamsChanged);
    // Keep the rules shown for consent stable across automatic catalog refreshes.
    connect(&m_catalog, &ExamCatalog::examsChanged, this, [this] {
        if (m_examId > 0 && m_sessionId == 0)
            updateEnvironmentOverrides(m_catalog.find(m_examId).value("environmentOverrides").toStringList());
    });
    connect(&m_interruptions, &InterruptionClient::finished, this, &ExamViewModel::resumeMessage);
    connect(&m_answerSync, &AnswerSync::saving, this, &ExamViewModel::answersSaving);
    connect(&m_answerSync, &AnswerSync::saved, this, &ExamViewModel::answersSaved);
    m_net.setTransferTimeout(15000);
    m_net.setRedirectPolicy(QNetworkRequest::SameOriginRedirectPolicy);
    m_refreshTimer.setSingleShot(true);
    connect(&m_refreshTimer, &QTimer::timeout, this, &ExamViewModel::refreshAuthorization);
    connect(&m_auth, &AuthService::refreshDeferred, this, [this] {
        if (!m_token.isEmpty()) m_refreshTimer.start(8000 + QRandomGenerator::global()->bounded(4001));
    });
    connect(&m_auth, &AuthService::loginSucceeded,
            this, [this](const UserCredentials &creds) {
                if (creds.role != "Student") { emit loginFailed("Use a student account to take the exam."); return; }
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
    if (!installed) emit examLoadFailed("Could not lock the environment. Linux requires X11.");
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
    m_catalog.refresh(m_token);
}

void ExamViewModel::selectExam(int id) {
    if (id != m_examId) {
        m_listening.stop();
        m_answerSync.stop();
        m_attemptToken.clear();
        m_evidenceToken.clear();
        m_questions.clear();
        m_savedAnswers.clear();
        m_sessionId = 0;
        emit sessionIdChanged(0);
    }
    m_retryQuestions = false;
    m_examId = id;
    m_selectedExam = m_catalog.find(id);
    m_capturePlan.clear();
    m_deskCameraReady = false;
    m_admissionToken.clear();
    m_consentAccepted = false;
    m_consentPolicyVersion.clear();
    updateEnvironmentOverrides(selectedExam().value("environmentOverrides").toStringList());
    emit selectedExamChanged();
}

void ExamViewModel::acceptConsent(const QString &policyVersion) {
    m_policyVersion = selectedExam().value("policyVersion", 1).toInt();
    m_consentAccepted = true;
    const auto trimmed = policyVersion.trimmed();
    m_consentPolicyVersion = trimmed.isEmpty() ? QStringLiteral("2026-12-v1") : trimmed;
}

void ExamViewModel::updateEnvironmentOverrides(const QStringList &overrides) {
    QStringList normalized;
    for (const auto &raw : overrides) {
        const auto value = raw.trimmed().toLower();
        if (value == "vm" || value == "displays" || value == "camera" || value == "programs")
            normalized.append(value);
    }
    normalized.sort();
    normalized.removeDuplicates();
    if (m_environmentOverrides == normalized)
        return;
    m_environmentOverrides = normalized;
    emit environmentOverridesChanged(m_environmentOverrides);
}

void ExamViewModel::requestResume(int sessionId, const QString &reason, const QUrl &photo) {
    m_interruptions.requestResume(m_token, sessionId, reason, photo);
}

void ExamViewModel::playQuestionAudio(int questionId) {
    if (questionId <= 0 || m_sessionId <= 0 || m_submitted || durationSeconds() <= 0) return;
    const auto path = QString("/api/Exams/%1/questions/%2/audio").arg(m_examId).arg(questionId);
    QNetworkRequest request(QUrl(clientServerUrl() + path));
    request.setRawHeader("X-Session-Token", m_attemptToken.toUtf8());
    request.setRawHeader("Authorization", ("Bearer " + m_token).toUtf8());
    request.setPriority(QNetworkRequest::HighPriority);
    m_listening.play(m_net, request, questionId);
}

void ExamViewModel::loadExam() {
    m_listening.stop();
    // Admission has already succeeded if only the question request failed.
    if (retryingQuestions()) {
        loadQuestions();
        return;
    }
    const bool accountOnly = selectedExam().value("proctoring").toMap().value("checkIn").toString() == "AccountOnly";
    if (m_token.isEmpty() || (!accountOnly && m_admissionToken.isEmpty()) || m_examId <= 0) { emit examLoadFailed("Select an exam and complete identity verification first."); return; }
    QNetworkRequest req(QUrl(clientServerUrl() + "/api/ExamSessions/start"));
    req.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");
    req.setRawHeader("X-Session-Token", m_attemptToken.toUtf8());
    req.setRawHeader("Authorization", ("Bearer " + m_token).toUtf8());
    QJsonObject body{{"examId", m_examId}, {"admissionToken", m_admissionToken}, {"proctoringVersion", 1}, {"supportsRecordingOptions", true}, {"supportsAnswerRevisions", true}, {"questionFormatVersion", 1}, {"deskCameraReady", m_deskCameraReady}};
    if (m_consentAccepted) {
        body["expectedPolicyVersion"] = m_policyVersion;
        body["consentAccepted"] = true;
        body["consentPolicyVersion"] = m_consentPolicyVersion;
    }
    auto *reply = m_net.post(req, QJsonDocument(body).toJson());
    connect(reply, &QNetworkReply::finished, this, [this,reply]() {
        if (reply->error() != QNetworkReply::NoError) {
            const auto response = QJsonDocument::fromJson(reply->readAll()).object();
            if (response["code"].toString() == "exam_updated") {
                reply->deleteLater();
                emit examUpdated();
                return;
            }
            if (response["code"].toString() == "resume_required")
                emit resumeRequired(response["sessionId"].toInt());
            const auto error = response["message"].toString(tr("Could not start the exam. Check your connection and try again."));
            emit examLoadFailed(error); reply->deleteLater(); return;
        }
        auto session = QJsonDocument::fromJson(reply->readAll()).object();
        m_sessionId = session["id"].toInt();
        m_lastObservation.clear();
#ifdef EXAMGUARDIAN_DEVELOPMENT
        if(DevelopmentViewModel::current) DevelopmentViewModel::current->started(m_sessionId);
#endif
        m_attemptToken = session["attemptToken"].toString();
        m_evidenceToken = session["evidenceToken"].toString();
        updateEnvironmentOverrides(session["environmentOverrides"].toVariant().toStringList());
        if (m_sessionId <= 0 || m_attemptToken.isEmpty() || m_evidenceToken.isEmpty()) { emit examLoadFailed("The server did not confirm the attempt."); reply->deleteLater(); return; }
        m_examStartTime = QDateTime::fromString(session["startTime"].toString(), Qt::ISODateWithMs);
        const auto serverTime = QDateTime::fromString(session["serverTimeUtc"].toString(), Qt::ISODateWithMs);
        const auto deadline = QDateTime::fromString(session["deadlineUtc"].toString(), Qt::ISODateWithMs);
        m_serverElapsed = m_examStartTime.msecsTo(serverTime)/1000.0;
        m_sessionClock.start();
        m_durationSeconds = qMax(0, int(serverTime.secsTo(deadline)));
        m_editTimes.clear();
        m_submitted = false;
        m_extended = (session["status"].toString() == "Extended");
        const auto directory = QStandardPaths::writableLocation(QStandardPaths::AppLocalDataLocation)+"/"+QString::fromLatin1(QCryptographicHash::hash(clientServerUrl().toUtf8(),QCryptographicHash::Sha256).toHex().left(16))+"/"+session["studentId"].toString();
        QDir().mkpath(directory);
        const auto path = directory + QString("/answers_%1.json").arg(m_sessionId);
        const auto answers = session["savedAnswers"].toObject();
        const int activeSession = m_durationSeconds > 0 ? m_sessionId : 0;
        m_savedAnswers = m_answerSync.begin(activeSession, path, answers, session["answerRevision"].toInteger(-1));
        emit sessionIdChanged(m_sessionId);
        emit attemptReady(m_sessionId, m_attemptToken, m_evidenceToken,
                          session["initialCameraDelaySeconds"].toInt());
        loadQuestions();
        reply->deleteLater();
    });
}

void ExamViewModel::loadQuestions() {
    m_retryQuestions = false;
    QNetworkRequest detail(QUrl(clientServerUrl() + QString("/api/Exams/%1").arg(m_examId)));
    detail.setRawHeader("X-Session-Token", m_attemptToken.toUtf8());
    detail.setRawHeader("Authorization", ("Bearer " + m_token).toUtf8());
    auto *detailReply = m_net.get(detail);
    connect(detailReply, &QNetworkReply::finished, this, [this, detailReply, sessionId = m_sessionId]() {
        if (sessionId != m_sessionId) { detailReply->deleteLater(); return; }
        if (detailReply->error() != QNetworkReply::NoError) { m_retryQuestions = true; emit examLoadFailed(tr("Could not load the exam questions. Check your connection and try again.")); detailReply->deleteLater(); return; }
        auto exam = QJsonDocument::fromJson(detailReply->readAll()).object();
        const auto plan = exam["proctoring"].toObject().toVariantMap();
        const auto accepted = selectedExam().value("proctoring").toMap();
        if (!accepted.isEmpty() && plan != accepted) {
            detailReply->deleteLater();
            emit examUpdated();
            return;
        }
        m_capturePlan = plan;
        m_recordScreen = exam["recordScreen"].toBool(true);
        m_disconnectPolicy = exam["disconnectPolicy"].toString("Balanced");
        m_recordQuestionActivity = exam["recordQuestionActivity"].toBool();
        m_estimateGaze = exam["estimateGaze"].toBool();
        m_requireDeskCamera = exam["requireDeskCamera"].toBool();
        m_allowDigitalScratchpad = exam["allowDigitalScratchpad"].toBool(false);
        m_examTitle = exam["title"].toString();
        m_questions = exam["questions"].toArray().toVariantList();
        if (m_questions.isEmpty()) {
            m_retryQuestions = true;
            emit examLoadFailed("There are no available questions in this exam.");
        }
        else emit examLoaded();
        detailReply->deleteLater();
    });
}
void ExamViewModel::saveAnswers(const QVariantMap &answers) {
    if (m_sessionId <= 0 || m_submitted || m_durationSeconds <= 0) return;
    QNetworkRequest req(QUrl(clientServerUrl() + QString("/api/ExamSessions/%1/answers").arg(m_sessionId)));
    req.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");
    req.setRawHeader("X-Session-Token", m_attemptToken.toUtf8());
    req.setRawHeader("Authorization", ("Bearer " + m_token).toUtf8());
    req.setPriority(QNetworkRequest::HighPriority);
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
        const auto body = status == 200 ? QJsonDocument::fromJson(reply->readAll()).object() : QJsonObject{};
        if (status == 200 && attempt == m_attemptToken && body.contains("environmentOverrides"))
            updateEnvironmentOverrides(body["environmentOverrides"].toVariant().toStringList());
        const bool finished = status == 200 && body["isFinished"].toBool();
        if (status == 200 && attempt == m_attemptToken && !finished && !m_submitted) {
            const auto parseIso = [](const QString &value) {
                auto dt = QDateTime::fromString(value, Qt::ISODateWithMs);
                return dt.isValid() ? dt : QDateTime::fromString(value, Qt::ISODate);
            };
            const auto serverTime = parseIso(body["serverTimeUtc"].toString());
            const auto deadline = parseIso(body["deadlineUtc"].toString());
            if (serverTime.isValid() && deadline.isValid()) {
                const int clockElapsed = m_sessionClock.isValid() ? int(m_sessionClock.elapsed() / 1000) : 0;
                const int updatedBase = qMax(0, clockElapsed + int(serverTime.secsTo(deadline)));
                if (qAbs(updatedBase - m_durationSeconds) >= 3) {
                    m_durationSeconds = updatedBase;
                    emit durationUpdated();
                }
            }
        }
        if (!m_submitted && attempt == m_attemptToken && (finished || status == 403 || status == 409)) {
            m_submitted = true;
            m_answerSync.stop();
            emit sessionTerminated();
        }
        reply->deleteLater();
    });
}

void ExamViewModel::runConnectionPreflight() {
    if (m_token.isEmpty()) {
        emit preflightFinished(false, 0, tr("Sign in first to test the server connection."));
        return;
    }
    QElapsedTimer timer;
    timer.start();
    probeUpload(++m_probeGeneration, 3, timer);
}

void ExamViewModel::probeUpload(int generation, int remaining, QElapsedTimer timer) {
    QNetworkRequest req(QUrl(clientServerUrl() + "/api/system/preflight"));
    req.setTransferTimeout(12000);
    req.setHeader(QNetworkRequest::ContentTypeHeader, "application/octet-stream");
    req.setRawHeader("Authorization", ("Bearer " + m_token).toUtf8());
    auto *reply = m_net.post(req, QByteArray(128 * 1024, 'E'));
    connect(reply, &QNetworkReply::finished, this, [this, reply, timer, generation, remaining]() {
        if (generation != m_probeGeneration) { reply->deleteLater(); return; }
        const int ms = qMax(1, int(timer.elapsed()));
        const int status = reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();
        const auto body = status == 200 ? QJsonDocument::fromJson(reply->readAll()).object() : QJsonObject{};
        if (reply->error() == QNetworkReply::NoError && status == 200 && body["ok"].toBool()) {
            const int proto = body["protocolVersion"].toInt(4);
            if (proto != 4) {
                emit preflightFinished(false, ms, tr("Client protocol mismatch (server requires protocol %1). Download the latest installer from the student portal.").arg(proto));
            } else if (body["receivedBytes"].toInt() != 128 * 1024) {
                emit preflightFinished(false, ms, tr("Incomplete upload test. Retry the connection check."));
            } else if (remaining > 1) {
                probeUpload(generation, remaining - 1, timer);
            } else {
                const double mbps = 3.0 * 128 * 1024 * 8 / (ms * 1000.0);
                emit preflightFinished(true, ms / 3, tr("3 uploads verified. Estimated %1 Mbps including network delays.").arg(mbps, 0, 'f', 2));
            }
        } else if (status == 401 || status == 403) {
            emit preflightFinished(false, ms, tr("Session expired. Sign out and sign back in."));
        } else {
            emit preflightFinished(false, ms, tr("Could not reach the exam server. Check your internet connection or VPN."));
        }
        reply->deleteLater();
    });
}

void ExamViewModel::submitAnswers(const QVariantMap &answers) {
    if (m_token.isEmpty()) {
        emit submitFinished(false, "Not authenticated. Answers were not submitted.");
        return;
    }

    QUrl url(clientServerUrl() + QString("/api/Exams/%1/submit").arg(m_examId));
    QNetworkRequest request(url);
    request.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");
    request.setRawHeader("X-Session-Token", m_attemptToken.toUtf8());
    request.setRawHeader("Authorization", ("Bearer " + m_token).toUtf8());
    request.setPriority(QNetworkRequest::HighPriority);

    const auto answersJson = QJsonObject::fromVariantMap(answers);

    QJsonObject body;
    body["sessionId"] = m_sessionId;
    body["answers"] = answersJson;
    body["localTimerElapsed"] = durationSeconds() <= 0;
    const auto revision = m_answerSync.prepareSubmission(answersJson);
    if (revision >= 0) body["answerRevision"] = revision;
    if (m_disconnectPolicy == "Lenient" && !m_extended && durationSeconds() <= 0)
        body["requestExtraTime"] = true;
    if (m_disconnectPolicy == "Balanced" && m_recordQuestionActivity && !m_editTimes.isEmpty())
        body["editTimes"] = QJsonObject::fromVariantMap(m_editTimes);

    QNetworkReply *reply = m_net.post(request, QJsonDocument(body).toJson());
    connect(reply, &QNetworkReply::finished, this, [this, reply, attempt = m_attemptToken]() {
        if (attempt != m_attemptToken || m_submitted) {
            reply->deleteLater();
            return;
        }
        if (reply->error() == QNetworkReply::NoError) {
            QJsonDocument doc = QJsonDocument::fromJson(reply->readAll());
            const auto session = doc.object()["session"].toObject();
            if (session["id"].toInt() == m_sessionId && !session["isFinished"].toBool(true)) {
                const auto status = session["status"].toString();
                if (status == "ExtraTimeRequested") {
                    emit extensionPending();
                    reply->deleteLater();
                    return;
                }
                if (status == "Extended" || status == "InProgress") {
                    const auto now = QDateTime::fromString(session["serverTimeUtc"].toString(), Qt::ISODateWithMs);
                    const auto deadline = QDateTime::fromString(session["deadlineUtc"].toString(), Qt::ISODateWithMs);
                    if (now.isValid() && deadline > now) {
                        m_durationSeconds = int(m_sessionClock.elapsed()/1000 + qMax<qint64>(1, now.secsTo(deadline)));
                        if (status == "Extended" && !m_extended) {
                            m_extended = true;
                            emit extensionGranted();
                        } else {
                            emit timerResumed();
                        }
                        reply->deleteLater();
                        return;
                    }
                }
            }
            if (session["id"].toInt() != m_sessionId || !session["isFinished"].toBool()
                || !session["savedAnswers"].isObject() || !session["scoreCalculated"].isBool()) {
                emit submitFinished(false, tr("The server did not confirm this submission."));
                reply->deleteLater();
                return;
            }
            m_submitted = true;
            m_answerSync.finish(session["savedAnswers"].toObject());
            const bool timedOut = session["status"].toString().startsWith("TimedOut");
            const QString confirmation = timedOut
                ? (m_disconnectPolicy == "Balanced" && m_recordQuestionActivity
                    ? tr("Time expired. Ask your teacher to check for any late changes.")
                    : tr("Time expired. Only answers saved before the deadline count."))
                : tr("Answers accepted.");
            if (session["status"].toString().endsWith("PendingGrading")) {
                emit submitFinished(true, confirmation + tr(" Your instructor will grade the written answers."));
                reply->deleteLater();
                return;
            }
            if (!session["scoreCalculated"].toBool()) {
                emit submitFinished(true,"The attempt ended without a calculated score. The result requires teacher review.");
                reply->deleteLater(); return;
            }
            int score = doc.object()["score"].toInt();
            int total = m_questions.size();
            emit examScoreReceived(score, total);
            emit submitFinished(true, confirmation + tr(" Result: %1 / 100. The teacher will provide the proctoring verdict.").arg(score));
        } else {
            if (reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt() == 403) {
                m_submitted = true;
                m_answerSync.stop();
                emit sessionTerminated();
            } else {
                const int status = reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();
                emit submitFinished(false, status > 0
                    ? tr("Submission was not confirmed (HTTP %1). Try again or contact your teacher.").arg(status)
                    : tr("Submission was not confirmed. Check your connection and try again."));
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
