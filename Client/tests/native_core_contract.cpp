#include <QGuiApplication>
#include <QDebug>
#include <QSet>
#include <QSslConfiguration>
#include <QSslCertificate>
#include <QStandardPaths>
#include <QJsonDocument>
#include <QJsonObject>
#include <QTimer>
#include <QTextStream>
#include <QUrl>
#include <QUuid>
#include <cstdlib>
#include "exam_viewmodel.h"
#include "client_config.h"

// Real Qt -> Core wire contract, without creating QML/capture sessions or installing hooks.
int main(int argc, char **argv) {
    QGuiApplication app(argc,argv);
    QCoreApplication::setOrganizationName("ExamGuardianTests");
    const auto runId = qEnvironmentVariable("EXAMGUARDIAN_TEST_RUN_ID", QUuid::createUuid().toString());
    const QUuid run(runId);
    if (run.isNull()) return 2;
    QCoreApplication::setApplicationName("NativeContract-" + run.toString(QUuid::WithoutBraces));
    QStandardPaths::setTestModeEnabled(true);
    const auto url=qEnvironmentVariable("EXAMGUARDIAN_TEST_URL");
    if (clientServerUrl() != url) return 2;
    const QSet<int> protectedPorts{80, 443, 4200, 4321, 5000, 5432, 8000, 8080, 8081};
    const int tlsPort = qEnvironmentVariableIntValue("EXAMGUARDIAN_TEST_TLS_PORT");
    const QUrl parsed(url);
    if (tlsPort >= 1024 && tlsPort <= 65535 && !protectedPorts.contains(tlsPort)
        && url == QString("https://127.0.0.1:%1").arg(tlsPort)) {
        // Trust the disposable test CA only inside this harness process.
        const auto ca = QSslCertificate::fromPath(qEnvironmentVariable("EXAMGUARDIAN_TEST_CA"));
        if (ca.size() != 1) return 2;
        auto tls = QSslConfiguration::defaultConfiguration();
        tls.setCaCertificates(ca);
        QSslConfiguration::setDefaultConfiguration(tls);
    } else if (!(parsed.scheme() == "http"
                 && (parsed.host() == "127.0.0.1" || parsed.host() == "host.docker.internal")
                 && parsed.port() >= 1024 && parsed.port() <= 65535
                 && !protectedPorts.contains(parsed.port())
                 && parsed.path().isEmpty() && !parsed.hasQuery() && !parsed.hasFragment())) {
        return 2;
    }
    const auto login=qEnvironmentVariable("EXAMGUARDIAN_TEST_STUDENT_LOGIN");
    if (!login.startsWith("test_")) return 2;
    const auto answers=QJsonDocument::fromJson(qgetenv("EXAMGUARDIAN_TEST_ANSWERS")).object().toVariantMap();
    const int expectedDuration=qEnvironmentVariableIntValue("EXAMGUARDIAN_TEST_DURATION");
    const int expectedScore=qEnvironmentVariableIntValue("EXAMGUARDIAN_TEST_SCORE");
    if (answers.isEmpty() || expectedDuration<=0) return 2;
    ExamViewModel vm;
    int score=-1;
    QObject::connect(&vm,&ExamViewModel::loginFailed,&app,[&](const QString &message) { QTextStream(stderr) << message << Qt::endl; app.exit(1); });
    QObject::connect(&vm,&ExamViewModel::examLoadFailed,&app,[&](const QString &message) { QTextStream(stderr) << message << Qt::endl; app.exit(1); });
    QObject::connect(&vm,&ExamViewModel::loginSucceeded,&app,[&] {
        vm.selectExam(qEnvironmentVariableIntValue("EXAMGUARDIAN_TEST_EXAM_ID"));
        vm.acceptConsent(QStringLiteral("2026-12-v2"));
        vm.setAdmissionToken(qEnvironmentVariable("EXAMGUARDIAN_TEST_ADMISSION"));
        if (qEnvironmentVariable("EXAMGUARDIAN_TEST_PHASE") == "resume") {
            vm.requestResume(qEnvironmentVariableIntValue("EXAMGUARDIAN_TEST_SESSION"), "Power outage", QUrl());
            return;
        }
        vm.loadExam();
    });
    QObject::connect(&vm,&ExamViewModel::resumeMessage,&app,[&](const QString &) {
        // The test examiner authorizes this login from the Python runner.
        QTextStream(stdout) << "appeal" << Qt::endl;
        if (QTextStream(stdin).readLine() != "approved") { app.exit(1); return; }
        vm.loadExam();
    });
    QObject::connect(&vm,&ExamViewModel::examLoaded,&app,[&] {
        const auto phase = qEnvironmentVariable("EXAMGUARDIAN_TEST_PHASE");
        if (phase == "refresh") {
            const auto original = vm.authToken();
            QObject::connect(&vm, &ExamViewModel::authTokenChanged, &app, [&, original](const QString &token) {
                if (token == original || token.isEmpty()) { app.exit(1); return; }
                vm.saveAnswers(answers);
            });
            qputenv("EXAMGUARDIAN_URL", "http://127.0.0.1:0");
            if (!QMetaObject::invokeMethod(&vm, "refreshAuthorization")) { app.exit(1); return; }
            QTimer::singleShot(4000, &app, [&] { qputenv("EXAMGUARDIAN_URL", url.toUtf8()); });
            return;
        }
        if (phase == "interrupt") {
            // Leave the application before the event loop can process a save receipt.
            qputenv("EXAMGUARDIAN_URL", "http://127.0.0.1:0");
            vm.saveAnswers(answers);
            std::_Exit(42);
        }
        if (phase == "resume") {
            if (vm.sessionId() != qEnvironmentVariableIntValue("EXAMGUARDIAN_TEST_SESSION")
                || vm.savedAnswers() != answers || vm.durationSeconds() <= 0
                || vm.durationSeconds() > expectedDuration) {
                app.exit(1);
                return;
            }
            vm.saveAnswers(vm.savedAnswers());
            return;
        }
        // .NET emits seven fractional digits. The client must use server time and parse the actual contract.
        if (vm.sessionId()<=0 || vm.questions().isEmpty() || vm.durationSeconds()<=expectedDuration-5 || vm.durationSeconds()>expectedDuration) { app.exit(1); return; }
        vm.saveAnswers(answers);
    });
    bool offline = false;
    bool firstSaved = false;
    QObject::connect(&vm,&ExamViewModel::answersSaved,&app,[&](bool success) {
        if (qEnvironmentVariable("EXAMGUARDIAN_TEST_PHASE") == "cohort") {
            if (!firstSaved) {
                if (!success) { app.exit(1); return; }
                firstSaved = true;
                QTextStream(stdout) << "ready" << Qt::endl;
                if (QTextStream(stdin).readLine() != "edit") { app.exit(1); return; }
                auto changed = answers;
                changed[changed.firstKey()] = 1 - changed.first().toInt();
                vm.saveAnswers(changed);
                return;
            }
            if (!success) {
                if (!offline) {
                    offline = true;
                    QTextStream(stdout) << "offline" << Qt::endl;
                    // A newer edit made while the first retry is pending.
                    vm.saveAnswers(answers);
                }
                return;
            }
            if (!offline) { app.exit(1); return; }
            vm.submitAnswers(answers);
            return;
        }
        if (qEnvironmentVariable("EXAMGUARDIAN_TEST_PHASE") == "deadline") {
            if (offline) {
                if (success) app.exit(1);
                return;
            }
            if (!success) { app.exit(1); return; }
            offline = true;
            qputenv("EXAMGUARDIAN_URL", "http://127.0.0.1:0");
            vm.saveAnswers({});
            QTimer::singleShot((vm.durationSeconds()+2)*1000, &app, [&] {
                if (vm.durationSeconds() != 0) { app.exit(1); return; }
                qputenv("EXAMGUARDIAN_URL", url.toUtf8());
                vm.submitAnswers({});
            });
            return;
        }
        if (!success) { app.exit(1); return; }
        vm.submitAnswers(answers);
    });
    QObject::connect(&vm,&ExamViewModel::examScoreReceived,&app,[&](int value,int) { score=value; });
    QObject::connect(&vm,&ExamViewModel::submitFinished,&app,[&](bool success,const QString &) { app.exit(success && score==expectedScore ? 0 : 1); });
    QTimer::singleShot(qEnvironmentVariable("EXAMGUARDIAN_TEST_PHASE") == "cohort" ? 65000 : 30000,&app,[&] { qWarning()<<"Native Core contract timed out"; app.exit(1); });
    vm.login(login,qEnvironmentVariable("EXAMGUARDIAN_TEST_STUDENT_PASSWORD"));
    return app.exec();
}
