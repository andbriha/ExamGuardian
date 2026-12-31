#include <QtTest>
#include <QQmlEngine>
#include <QQmlComponent>
#include <QQmlContext>
#include <QQmlExpression>
#include <QQuickItem>
#include <QQuickWindow>
#include <QScopedPointer>
#include <QFontDatabase>

class QuietExamTest : public QObject {
    Q_OBJECT
    static QQuickItem *findOption(QQuickItem *parent, const QString &name) {
        for (auto *child : parent->childItems()) {
            if (child->objectName() == name) return child;
            if (auto *match = findOption(child, name)) return match;
        }
        return nullptr;
    }
private slots:
    void signInRechecksConsentAndCredentialsAfterFailure() {
        QQmlEngine engine;
        QQmlComponent mock(&engine);
        mock.setData("import QtQuick\n"
                     "QtObject {\n"
                     "  property string serverUrl: 'https://school.example'\n"
                     "  signal loginSucceeded(string token)\n"
                     "  signal loginFailed(string error)\n"
                     "  function configureServer(url) { return url === serverUrl }\n"
                     "  function login(user, password) {}\n"
                     "}", QUrl());
        QScopedPointer<QObject> model(mock.create());
        QVERIFY2(model, qPrintable(mock.errorString()));
        engine.rootContext()->setContextProperty("ExamVM", model.data());
        QQmlComponent page(&engine, QUrl::fromLocalFile(QStringLiteral(QUIET_QML_DIR)+"/LoginScreen.qml"));
        QScopedPointer<QObject> login(page.create());
        QVERIFY2(login, qPrintable(page.errorString()));
        auto *button = login->findChild<QQuickItem*>("loginBtn");
        auto *consent = login->findChild<QQuickItem*>("agreeCheck");
        auto *password = login->findChild<QQuickItem*>("password");
        auto *username = login->findChild<QQuickItem*>("username");
        auto *server = login->findChild<QQuickItem*>("serverAddress");
        QVERIFY(button && consent && password && username && server);
        username->setProperty("text", "student");
        password->setProperty("text", "test");
        QVERIFY(!button->isEnabled());
        consent->setProperty("checked", true);
        QVERIFY(button->isEnabled());
        server->setProperty("text", "invalid");
        QVERIFY(QMetaObject::invokeMethod(button, "clicked"));
        QVERIFY(!login->property("signingIn").toBool());
        QVERIFY(!login->property("errorText").toString().isEmpty());
        server->setProperty("text", model->property("serverUrl"));
        QVERIFY(QMetaObject::invokeMethod(button, "clicked"));
        QVERIFY(!button->isEnabled());
        consent->setProperty("checked", false);
        QVERIFY(QMetaObject::invokeMethod(model.data(), "loginFailed", Q_ARG(QString, "Denied")));
        QVERIFY(!button->isEnabled());
        consent->setProperty("checked", true);
        QVERIFY(button->isEnabled());
        password->setProperty("text", "");
        QVERIFY(!button->isEnabled());
    }

    void interruptedAttemptRequestsExplicitNavigation() {
        QQmlEngine engine;
        QQmlComponent mock(&engine, QUrl::fromLocalFile(QStringLiteral(QUIET_QML_DIR)+"/../../tests/quiet_exam_model.qml"));
        QScopedPointer<QObject> model(mock.create());
        QVERIFY2(model, qPrintable(mock.errorString()));
        for (const auto *name : {"ExamVM", "MediaVM", "ProcessVM", "mainWindow"})
            engine.rootContext()->setContextProperty(name, model.data());
        QQmlComponent component(&engine, QUrl::fromLocalFile(QStringLiteral(QUIET_QML_DIR)+"/ExamScreen.qml"));
        QScopedPointer<QObject> page(component.create());
        QVERIFY2(page, qPrintable(component.errorString()));
        QSignalSpy repeat(page.data(), SIGNAL(repeatEntry()));
        QSignalSpy retry(page.data(), SIGNAL(reconnectRequested()));
        QVERIFY(QMetaObject::invokeMethod(model.data(), "resumeRequired", Q_ARG(int, 17)));
        QVERIFY(QMetaObject::invokeMethod(model.data(), "examLoadFailed", Q_ARG(QString, "Resume required")));
        auto *rules = page->findChild<QQuickItem *>("repeatEntryButton");
        auto *reconnect = page->findChild<QQuickItem *>("reconnectButton");
        QVERIFY(rules && rules->isVisible() && reconnect && reconnect->isVisible());
        QVERIFY(QMetaObject::invokeMethod(rules, "clicked"));
        QCOMPARE(repeat.count(), 1);
        QVERIFY(QMetaObject::invokeMethod(reconnect, "clicked"));
        QCOMPARE(retry.count(), 1);
        QVERIFY(!rules->isVisible() && !reconnect->isVisible());
    }

    void extraTimeLocksInputUntilPermissionArrives() {
        QQmlEngine engine;
        QQmlComponent mock(&engine, QUrl::fromLocalFile(QStringLiteral(QUIET_QML_DIR)+"/../../tests/quiet_exam_model.qml"));
        QScopedPointer<QObject> model(mock.create());
        QVERIFY2(model, qPrintable(mock.errorString()));
        model->setProperty("disconnectPolicy", "Lenient");
        for (const auto *name : {"ExamVM", "MediaVM", "ProcessVM", "mainWindow"})
            engine.rootContext()->setContextProperty(name, model.data());
        QQmlComponent component(&engine, QUrl::fromLocalFile(QStringLiteral(QUIET_QML_DIR)+"/ExamScreen.qml"));
        QScopedPointer<QObject> page(component.create());
        QVERIFY2(page, qPrintable(component.errorString()));
        QVERIFY(QMetaObject::invokeMethod(model.data(), "examLoaded"));
        QVERIFY(page->property("canAnswer").toBool());
        model->setProperty("environmentPause", "Disconnect the display");
        QVERIFY(page->property("showQuestions").toBool());
        QVERIFY(page->property("canAnswer").toBool());
        QVERIFY(page->property("canSubmit").toBool());
        QVERIFY(model->property("isExamActive").toBool());
        model->setProperty("environmentPause", "");
        QVERIFY(page->property("canAnswer").toBool());
        model->setProperty("durationSeconds", 0);
        QVERIFY(QMetaObject::invokeMethod(page.data(), "submitExam"));
        QVERIFY(QMetaObject::invokeMethod(model.data(), "extensionPending"));
        QVERIFY(!page->property("canAnswer").toBool());
        QVERIFY(model->property("isExamActive").toBool());
        model->setProperty("durationSeconds", 120);
        QVERIFY(QMetaObject::invokeMethod(model.data(), "extensionGranted"));
        QVERIFY(page->property("canAnswer").toBool());
        model->setProperty("durationSeconds", 0);
        QVERIFY(QMetaObject::invokeMethod(page.data(), "submitExam"));
        QVERIFY(!page->property("canAnswer").toBool());
        QVERIFY(model->property("isExamActive").toBool());
        QVERIFY(QMetaObject::invokeMethod(page.data(), "pauseExpiredRecording"));
        QVERIFY(!model->property("isExamActive").toBool());
        QVERIFY(!page->property("canAnswer").toBool());
        model->setProperty("durationSeconds", 300);
        QVERIFY(QMetaObject::invokeMethod(model.data(), "timerResumed"));
        QVERIFY(page->property("canAnswer").toBool());
        QVERIFY(QMetaObject::invokeMethod(model.data(), "submitFinished", Q_ARG(bool, true), Q_ARG(QString, QString("Saved"))));
        QVERIFY(!model->property("isExamActive").toBool());
    }

    void screensRemainUsableWithoutProctoringAlerts() {
#ifdef Q_OS_WIN
        QFontDatabase::addApplicationFont(qEnvironmentVariable("SystemRoot")+"/Fonts/segoeui.ttf");
        QGuiApplication::setFont(QFont("Segoe UI"));
#endif
        QQmlEngine engine;
        QQmlComponent mock(&engine, QUrl::fromLocalFile(QStringLiteral(QUIET_QML_DIR)+"/../../tests/quiet_exam_model.qml"));
        QScopedPointer<QObject> model(mock.create());
        QVERIFY2(model, qPrintable(mock.errorString()));
        for (const auto *name : {"ExamVM", "MediaVM", "ProcessVM", "mainWindow"}) engine.rootContext()->setContextProperty(name,model.data());
        QQuickWindow window; window.resize(1024,768); window.show();
        for (const auto *screen : {"ExamScreen", "AgreementScreen"}) {
            QQmlComponent component(&engine,QUrl::fromLocalFile(QStringLiteral(QUIET_QML_DIR)+"/"+screen+".qml"));
            QScopedPointer<QObject> object(component.create());
            QVERIFY2(object, qPrintable(component.errorString()));
            auto *item=qobject_cast<QQuickItem*>(object.data()); QVERIFY(item);
            item->setParentItem(window.contentItem()); item->setSize(QSizeF(1024,768));
            if (QString(screen)=="ExamScreen") {
                model->setProperty("pendingConflicts", QVariantMap{{"1", 1}});
                model->setProperty("savedAnswers", QVariantMap{{"1", 0}});
                QVERIFY(QMetaObject::invokeMethod(model.data(),"examLoaded"));
                auto *draft = findOption(item, "answerOption1");
                QVERIFY(draft);
                QVERIFY(draft->property("text").toString().contains("local draft"));
                QVERIFY(QMetaObject::invokeMethod(draft, "click"));
                QCOMPARE(object->property("answers").value<QJSValue>().property("1").toInt(), 1);
                QVERIFY(!draft->property("text").toString().contains("local draft"));
                QVERIFY(draft->property("checked").toBool());
                QVERIFY(QMetaObject::invokeMethod(draft, "click"));
                QVERIFY(draft->property("checked").toBool());
                QVERIFY(QMetaObject::invokeMethod(model.data(),"prohibitedProcessAlert",Q_ARG(QString,QString("Discord"))));
                QVERIFY(!object->property("prohibitedAppAlert").isValid());
                QVERIFY(item->isEnabled());

                auto *toggle = findOption(item, "scratchpadToggle");
                QVERIFY(toggle);
                QVERIFY(!toggle->isVisible());
                QVERIFY(!findOption(item, "scratchpadEditor"));
                model->setProperty("allowDigitalScratchpad", true);
                QVERIFY(toggle->isVisible());
                QVERIFY(QMetaObject::invokeMethod(toggle, "click"));
                auto *editor = findOption(item, "scratchpadEditor");
                QVERIFY(editor && editor->isVisible());
                editor->setProperty("text", "12 * 8 / 2");
                QVERIFY(QMetaObject::invokeMethod(toggle, "click"));
                QVERIFY(!editor->isVisible());
                QVERIFY(QMetaObject::invokeMethod(toggle, "click"));
                QCOMPARE(editor->property("text").toString(), "12 * 8 / 2");
                QCOMPARE(object->property("answers").value<QJSValue>().property("1").toInt(), 1);
                model->setProperty("sessionId", 18);
                QVERIFY(editor->property("text").toString().isEmpty());
                const QVariantList options{
                    QVariantMap{{"orderIndex", 0}, {"text", "Red"}},
                    QVariantMap{{"orderIndex", 1}, {"text", "Blue"}},
                    QVariantMap{{"orderIndex", 2}, {"text", QString("Long option ").repeated(40)}}};
                object->setProperty("questions", QVariantList{QVariantMap{
                    {"id", 9}, {"text", "Select all"}, {"options", options},
                    {"multipleAnswers", true}, {"hasAudio", true}},
                    QVariantMap{{"id", 10}, {"text", "Write"}, {"written", true}, {"options", QVariantList{}}}});
                auto *play = findOption(item, "playListening");
                QVERIFY(play && play->isVisible());
                auto *first = findOption(item, "answerOption0");
                auto *third = findOption(item, "answerOption2");
                QVERIFY(first && third);
                QTRY_VERIFY(third->height() > first->height());
                QVERIFY(third->width() <= item->width());
                QVERIFY(QMetaObject::invokeMethod(first, "click"));
                QVERIFY(QMetaObject::invokeMethod(third, "click"));
                QCOMPARE(object->property("answers").value<QJSValue>().property("9").toInt(), 5);
                QVERIFY(first->property("checked").toBool());
                QVERIFY(third->property("checked").toBool());
                QVERIFY(QMetaObject::invokeMethod(first, "click"));
                QCOMPARE(object->property("answers").value<QJSValue>().property("9").toInt(), 4);
                QVERIFY(QMetaObject::invokeMethod(play, "click"));
                auto *audio = model->property("listening").value<QObject *>();
                QVERIFY(audio);
                QCOMPARE(audio->property("state").toString(), "playing");
                object->setProperty("currentIndex", 1);
                QCOMPARE(audio->property("state").toString(), "idle");
                QVERIFY(!play->isVisible());
                auto *written = findOption(item, "writtenResponse");
                QVERIFY(written && written->isVisible());
                written->setProperty("text", "First line\nSecond line");
                QCOMPARE(object->property("answers").value<QJSValue>().property("10").toString(), "First line\nSecond line");
                object->setProperty("currentIndex", 0);
                QCOMPARE(object->property("answers").value<QJSValue>().property("9").toInt(), 4);
                object->setProperty("currentIndex", 1);
                QCOMPARE(written->property("text").toString(), "First line\nSecond line");
                const QVariantMap gaps{{"kind", "gaps"}, {"prompts", QStringList{"Blank 1", "Blank 2"}}};
                const QVariantMap pairs{{"kind", "matching"}, {"prompts", QStringList{"A", "B"}},
                                        {"choices", QStringList{"X", "Y"}}};
                object->setProperty("questions", QVariantList{
                    QVariantMap{{"id", 11}, {"text", "Match"}, {"interaction", pairs}, {"options", QVariantList{}}},
                    QVariantMap{{"id", 12}, {"text", "___ and ___"}, {"interaction", gaps}, {"options", QVariantList{}}}});
                auto *field = findOption(item, "answerField1");
                QVERIFY(field && field->isVisible());
                field->setProperty("text", "two");
                QVERIFY(QMetaObject::invokeMethod(field, "textEdited"));
                QCOMPARE(object->property("answers").value<QJSValue>().property("12").property(1).toString(), "two");
                object->setProperty("currentIndex", 0);
                auto *match = findOption(item, "matchField0");
                QVERIFY(match && match->isVisible());
                QVERIFY(QMetaObject::invokeMethod(match, "activated", Q_ARG(int, 2)));
                QCOMPARE(object->property("answers").value<QJSValue>().property("11").property(0).toString(), "Y");
                object->setProperty("currentIndex", 1);
                QCOMPARE(findOption(item, "answerField1")->property("text").toString(), "two");
                editor->setProperty("text", "second attempt");
                QVERIFY(QMetaObject::invokeMethod(toggle, "click"));
            }
            QTest::qWait(250);
            const auto capture=window.grabWindow();
            QVERIFY(!capture.isNull());
            QVERIFY(capture.save(QString(screen)+"-quiet.png"));
            if (QString(screen)=="ExamScreen") {
                model->setProperty("durationSeconds", 0);
                QTRY_COMPARE(model->property("submissions").toInt(), 1);
                QVERIFY(model->property("isExamActive").toBool());
                QVERIFY(!object->property("showQuestions").toBool());
                QVERIFY(!findOption(item, "scratchpadEditor"));
                QVERIFY(QMetaObject::invokeMethod(model.data(),"submitFinished",Q_ARG(bool,false),Q_ARG(QString,QString("offline"))));
                QTRY_COMPARE_WITH_TIMEOUT(model->property("submissions").toInt(), 2, 13000);
                QVERIFY(!object->property("canAnswer").toBool());
            }
        }
    }

    void manualCheckInFallbackAppearsAndProceedsOnApproval() {
        QQmlEngine engine;
        QQmlComponent mock(&engine);
        mock.setData(
            "import QtQuick\n"
            "QtObject {\n"
            "  property var selectedExam: ({ estimateGaze: false, requireDeskCamera: false, scheduledStartTime: new Date(Date.now() - 60000).toISOString() })\n"
            "  property var environmentOverrides: []\n"
            "  property var gazeModel: null\n"
            "  property bool deskReady: true\n"
            "  property int prepareCalls: 0\n"
            "  property int submitCalls: 0\n"
            "  property int cancelCalls: 0\n"
            "  signal lightingChecked(string quality)\n"
            "  signal syllablesChanged(string value)\n"
            "  signal pronunciationPlayingChanged(bool playing)\n"
            "  signal verificationAudioStatus(string message)\n"
            "  signal verificationProgress(int current, int total)\n"
            "  signal verificationError(string message)\n"
            "  signal verificationPhaseChanged(string phase)\n"
            "  signal instructionReceived(string instruction)\n"
            "  signal checkResult(bool passed, string message)\n"
            "  signal progressUpdated(string hint)\n"
            "  signal manualCheckInPrepared(int requestId, string promptText, string code)\n"
            "  signal manualCheckInPending(int requestId)\n"
            "  signal manualCheckInWaitingRoom(string reviewerNotes)\n"
            "  signal manualCheckInApproved(string reviewerNotes)\n"
            "  signal manualCheckInDenied(string message)\n"
            "  signal manualCheckInError(string message)\n"
            "  function catalogTimeMs() { return Date.now() }\n"
            "  function startPreview(output) { return 'Integrated Webcam' }\n"
            "  function isVirtualCamera(name) { return false }\n"
            "  function setVideoSink(sink) {}\n"
            "  function lightingStatus() { return 'waiting' }\n"
            "  function startVerificationSession() {}\n"
            "  function stopVerificationSession() {}\n"
            "  function prepareManualCheckIn() { prepareCalls++ }\n"
            "  function submitManualCheckIn(id, failure, note) { submitCalls++ }\n"
            "  function cancelManualCheckIn() { cancelCalls++ }\n"
            "  function playPronunciation() {}\n"
            "}", QUrl());
        QScopedPointer<QObject> model(mock.create());
        QVERIFY2(model, qPrintable(mock.errorString()));
        for (const auto *name : {"ExamVM", "MediaVM", "mainWindow"})
            engine.rootContext()->setContextProperty(name, model.data());

        QQmlComponent component(&engine, QUrl::fromLocalFile(QStringLiteral(QUIET_QML_DIR) + "/MediaCheckScreen.qml"));
        QScopedPointer<QObject> page(component.createWithInitialProperties({{"preview", QVariant::fromValue(model.data())}}));
        QVERIFY2(page, qPrintable(component.errorString()));
        QSignalSpy passedSpy(page.data(), SIGNAL(mediaCheckPassed()));

        QVERIFY(QMetaObject::invokeMethod(model.data(), "verificationError", Q_ARG(QString, "Face mismatch")));
        QCOMPARE(page->property("step").toInt(), 6);
        QVERIFY(!page->property("manualFallbackAvailable").toBool());

        QVERIFY(QMetaObject::invokeMethod(model.data(), "verificationError", Q_ARG(QString, "Face mismatch again")));
        QVERIFY(page->property("manualFallbackAvailable").toBool());

        auto *manualBtn = page->findChild<QQuickItem *>("manualCheckInBtn");
        QVERIFY(manualBtn);
        QVERIFY(QMetaObject::invokeMethod(manualBtn, "click"));
        QCOMPARE(model->property("prepareCalls").toInt(), 1);

        QVERIFY(QMetaObject::invokeMethod(model.data(), "manualCheckInPrepared",
            Q_ARG(int, 42), Q_ARG(QString, "Show 3 fingers (code 7391)."), Q_ARG(QString, "7391")));
        QCOMPARE(page->property("step").toInt(), 10);

        auto *submitBtn = page->findChild<QQuickItem *>("submitManualCheckInBtn");
        QVERIFY(submitBtn);
        QVERIFY(QMetaObject::invokeMethod(submitBtn, "click"));
        QCOMPARE(model->property("submitCalls").toInt(), 1);

        QVERIFY(QMetaObject::invokeMethod(model.data(), "manualCheckInPending", Q_ARG(int, 42)));
        QCOMPARE(page->property("step").toInt(), 11);

        QVERIFY(QMetaObject::invokeMethod(model.data(), "manualCheckInDenied", Q_ARG(QString, "ID photo unclear")));
        QCOMPARE(page->property("step").toInt(), 6);
        QVERIFY(page->property("errorMessage").toString().contains("ID photo unclear"));

        QVERIFY(QMetaObject::invokeMethod(model.data(), "manualCheckInApproved", Q_ARG(QString, "Verified student ID")));
        QCOMPARE(page->property("step").toInt(), 5);
        QTRY_COMPARE_WITH_TIMEOUT(passedSpy.count(), 1, 3000);
    }

    void setupCheckRehearsalAndLiveDeadlineSyncWork() {
        QQmlEngine engine;
        QQmlComponent mock(&engine);
        mock.setData(
            "import QtQuick\n"
            "QtObject {\n"
            "  property bool scanning: false\n"
            "  property bool isEnvironmentSafe: false\n"
            "  property var suspiciousApps: ['Discord']\n"
            "  property string pauseReason: 'Close Discord'\n"
            "  property string advice: ''\n"
            "  property int scans: 0\n"
            "  property int preflights: 0\n"
            "  property var appliedOverrides: []\n"
            "  signal scanCompleted()\n"
            "  signal preflightFinished(bool ok, int latencyMs, string message)\n"
            "  function setCameraChecks(enabled, deskId) {}\n"
            "  function setTeacherOverrides(list) { appliedOverrides = list }\n"
            "  function runFullScan() { scans++; scanCompleted() }\n"
            "  function runConnectionPreflight() { preflights++ }\n"
            "  function isVirtualCamera(name) { return name.indexOf('OBS') >= 0 }\n"
            "  function frameLighting(sink) { return 'ready' }\n"
            "}", QUrl());
        QScopedPointer<QObject> model(mock.create());
        QVERIFY2(model, qPrintable(mock.errorString()));
        for (const auto *name : {"ExamVM", "MediaVM", "ProcessVM"})
            engine.rootContext()->setContextProperty(name, model.data());

        QQuickWindow window;
        window.resize(1024, 720);
        QQmlComponent dialogComp(&engine, QUrl::fromLocalFile(QStringLiteral(QUIET_QML_DIR) + "/SetupCheckDialog.qml"));
        const QVariantMap fakeDevices{
            {"videoInputs", QVariantList{QVariantMap{{"id", "cam1"}, {"description", "HD Webcam"}}}},
            {"audioInputs", QVariantList{QVariantMap{{"id", "mic1"}, {"description", "USB Microphone"}}}},
            {"defaultVideoId", "cam1"}
        };
        QScopedPointer<QObject> dialog(dialogComp.createWithInitialProperties({
            {"parent", QVariant::fromValue(window.contentItem())},
            {"isBlocked", QVariant::fromValue(QJSValue())},
            {"mediaDevicesOverride", fakeDevices},
            {"simulatedLighting", QStringLiteral("too_dark")}
        }));
        QVERIFY2(dialog, qPrintable(dialogComp.errorString()));
        // Bind a JS function for isBlocked via QML expression evaluation
        QQmlExpression setBlocked(engine.rootContext(), dialog.data(), "isBlocked = (name => MediaVM.isVirtualCamera(name))");
        setBlocked.evaluate();
        QVERIFY2(!setBlocked.hasError(), qPrintable(setBlocked.error().toString()));

        QVERIFY(QMetaObject::invokeMethod(dialog.data(), "open"));
        QCOMPARE(model->property("scans").toInt(), 1);
        QCOMPARE(model->property("preflights").toInt(), 1);
        QVERIFY(QMetaObject::invokeMethod(model.data(), "preflightFinished",
            Q_ARG(bool, true), Q_ARG(int, 18), Q_ARG(QString, "Connected (18 ms)")));
        QVERIFY(!dialog->property("allReady").toBool());

        // Fix environment and lighting, then re-run checks
        model->setProperty("isEnvironmentSafe", true);
        model->setProperty("suspiciousApps", QStringList{});
        model->setProperty("pauseReason", "");
        dialog->setProperty("simulatedLighting", "ready");

        auto *rerunBtn = dialog->findChild<QQuickItem *>("rerunSetupChecksBtn");
        QVERIFY(rerunBtn);
        QVERIFY(QMetaObject::invokeMethod(rerunBtn, "clicked"));
        QCOMPARE(model->property("scans").toInt(), 2);
        QCOMPARE(model->property("preflights").toInt(), 2);
        QVERIFY(QMetaObject::invokeMethod(model.data(), "preflightFinished",
            Q_ARG(bool, true), Q_ARG(int, 14), Q_ARG(QString, "Connected (14 ms)")));
        QVERIFY(!dialog->property("allReady").toBool()); // An enumerated device is not an audio signal.
        auto measured = fakeDevices;
        measured["microphoneReady"] = true;
        dialog->setProperty("mediaDevicesOverride", measured);
        QVERIFY(dialog->property("allReady").toBool());
        dialog->setProperty("checkScreen", true);
        QVERIFY(!dialog->property("allReady").toBool());
        measured["screenReady"] = true;
        dialog->setProperty("mediaDevicesOverride", measured);
        QVERIFY(dialog->property("allReady").toBool());

        auto *pair = dialog->findChild<QQuickItem *>("checkCameraPairButton");
        QVERIFY(pair);
        QVERIFY(!pair->isVisible());
        dialog->setProperty("needsDesk", true);
        QVERIFY(pair->isVisible());
        QVERIFY(!dialog->property("allReady").toBool());
        dialog->setProperty("deskReady", true);
        QVERIFY(dialog->property("allReady").toBool());
        dialog->setProperty("needsDesk", false);
        QVERIFY(!pair->isVisible());

        // Also verify ExamScreen updates totalSeconds immediately on durationUpdated() without losing draft answers
        QQmlEngine examEngine;
        QQmlComponent examMockComp(&examEngine, QUrl::fromLocalFile(QStringLiteral(QUIET_QML_DIR) + "/../../tests/quiet_exam_model.qml"));
        QScopedPointer<QObject> examModel(examMockComp.create());
        QVERIFY2(examModel, qPrintable(examMockComp.errorString()));
        for (const auto *name : {"ExamVM", "MediaVM", "ProcessVM", "mainWindow"})
            examEngine.rootContext()->setContextProperty(name, examModel.data());
        QQmlComponent examComp(&examEngine, QUrl::fromLocalFile(QStringLiteral(QUIET_QML_DIR) + "/ExamScreen.qml"));
        QScopedPointer<QObject> examScreen(examComp.create());
        QVERIFY2(examScreen, qPrintable(examComp.errorString()));
        QVERIFY(QMetaObject::invokeMethod(examModel.data(), "examLoaded"));
        QCOMPARE(examScreen->property("totalSeconds").toInt(), 1800);
        examModel->setProperty("durationSeconds", 2100);
        QVERIFY(QMetaObject::invokeMethod(examModel.data(), "durationUpdated"));
        QCOMPARE(examScreen->property("totalSeconds").toInt(), 2100);
    }
};
QTEST_MAIN(QuietExamTest)
#include "quiet_exam_test.moc"
