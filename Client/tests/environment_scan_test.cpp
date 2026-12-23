#include <QtTest>
#include "process_viewmodel.h"

class EnvironmentScanTest : public QObject {
    Q_OBJECT
private slots:
    void serializesChecksAndRefreshes() {
        ProcessViewModel model;
        QSignalSpy completed(&model, &ProcessViewModel::scanCompleted);
        QVERIFY(!model.isEnvironmentSafe());
        model.runFullScan();
        QVERIFY(model.scanning());
        for (int i=0; i<12; ++i) model.poll();
        model.runFullScan();
        QTRY_COMPARE_WITH_TIMEOUT(completed.size(), 1, 30000);
        QVERIFY(!model.scanning());
        QList<double> samples;
        for (int i=0; i<10; ++i) {
            QElapsedTimer timer;
            timer.start();
            model.poll();
            QVERIFY(completed.wait(10000));
            samples.append(timer.nsecsElapsed() / 1000000.0);
        }
        qInfo() << "Warm scan elapsed ms:" << samples;
    }
    void reusesStableIdentities() {
        ProcessScanner scanner;
        const auto first = scanner.scan();
        const auto next = scanner.scan();
#ifdef Q_OS_WIN
        QVERIFY(first.inspectedFiles > 0);
        QVERIFY(next.inspectedFiles < first.inspectedFiles);
#endif
        qInfo() << "Files examined, initial and repeat:" << first.inspectedFiles << next.inspectedFiles;
    }
    void teacherOverridesNormalizeAndFilterScopes() {
        ProcessViewModel model;
        QSignalSpy changed(&model, &ProcessViewModel::teacherOverridesChanged);
        model.setTeacherOverrides({"VM", "unknown", "displays", "vm", " camera "});
        QCOMPARE(changed.size(), 1);
        QCOMPARE(model.teacherOverrides(), (QStringList{"camera", "displays", "vm"}));
        // Duplicate call does not re-emit
        model.setTeacherOverrides({"vm", "camera", "displays"});
        QCOMPARE(changed.size(), 1);
        model.setTeacherOverrides({});
        QCOMPARE(changed.size(), 2);
        QVERIFY(model.teacherOverrides().isEmpty());
    }
};
QTEST_MAIN(EnvironmentScanTest)
#include "environment_scan_test.moc"
