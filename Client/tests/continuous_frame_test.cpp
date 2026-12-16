#include "ml_api_client.h"
#include "frame_encoder.h"
#include <QSignalSpy>
#include <QTcpServer>
#include <QTcpSocket>
#include <QtTest>

class ContinuousFrameTest : public QObject {
    Q_OBJECT
private slots:
    void encodingProfilesPreserveAspectRatio() {
        QImage image(1280, 720, QImage::Format_RGB32);
        image.fill(Qt::green);
        QCOMPARE(QImage::fromData(FrameEncoder::continuous(image)).size(), image.size());
        QCOMPARE(QImage::fromData(FrameEncoder::verification(image)).size(), QSize(960, 540));
        const auto small = image.copy(0, 0, 320, 240);
        QCOMPARE(QImage::fromData(FrameEncoder::verification(small)).size(), small.size());
    }

    void backpressureAndRestart() {
        QTcpServer server;
        QVERIFY(server.listen(QHostAddress::LocalHost));
        qputenv("EXAMGUARDIAN_URL", "http://127.0.0.1:" + QByteArray::number(server.serverPort()));
        MlApiClient client;
        QSignalSpy results(&client, &MlApiClient::continuousAnalysisFinished);
        QSignalSpy alerts(&client, &MlApiClient::violationDetected);
        client.setAuthToken("test");
        client.setSessionId(1);
        client.setAttemptToken("first");
        client.startContinuousAnalysis();
        QImage image(640, 480, QImage::Format_RGB32);
        image.fill(Qt::green);
        const QVideoFrame frame(image);
        client.sendFrameForContinuousAnalysis(frame, 10);
        client.sendFrameForContinuousAnalysis(frame, 11);
        QTRY_VERIFY(server.hasPendingConnections());
        auto *first = server.nextPendingConnection();
        QByteArray body;
        QTRY_VERIFY((body += first->readAll()).contains("--\r\n") && body.contains("\xff\xd9"));
        QVERIFY(body.contains("session_id=1&relative_ts=10"));
        QVERIFY(body.contains("first"));
        QVERIFY(body.toLower().contains("authorization: bearer test"));
        QVERIFY(body.toLower().contains("x-session-token: first"));
        client.cancelVerification();
        client.sendFrameForContinuousAnalysis(frame, 12);
        client.setSessionId(2);
        client.setAttemptToken("second");
        client.startContinuousAnalysis();
        client.sendFrameForContinuousAnalysis(frame, 20);
        QTRY_VERIFY(server.hasPendingConnections());
        auto *second = server.nextPendingConnection();
        body.clear();
        QTRY_VERIFY((body += second->readAll()).contains("\xff\xd9"));
        QVERIFY(body.contains("session_id=2&relative_ts=20"));
        QVERIFY(body.contains("second"));
        QVERIFY(!server.hasPendingConnections());
        QCOMPARE(results.count(), 0);
        const QByteArray result = R"({"status":"processed","violation":false})";
        second->write("HTTP/1.1 200 OK\r\nContent-Length: " + QByteArray::number(result.size())
                      + "\r\nConnection: close\r\n\r\n" + result);
        QTRY_COMPARE(results.count(), 1);
        QVERIFY(results.first().first().toBool());
        QCOMPARE(alerts.count(), 0);
        client.sendFrameForContinuousAnalysis(frame, 21);
        QTRY_VERIFY(server.hasPendingConnections());
        auto *invalid = server.nextPendingConnection();
        body.clear();
        QTRY_VERIFY((body += invalid->readAll()).contains("\xff\xd9"));
        invalid->write("HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{}");
        QTRY_COMPARE(results.count(), 2);
        QVERIFY(!results.last().first().toBool());
        QCOMPARE(alerts.count(), 0);

        client.sendFrameForContinuousAnalysis(frame, 22);
        client.stopContinuousAnalysis();
        client.sendFrameForContinuousAnalysis(frame, 22);
        QTest::qWait(150);
        QVERIFY(!server.hasPendingConnections());
        QCOMPARE(results.count(), 2);
    }
};
QTEST_GUILESS_MAIN(ContinuousFrameTest)
#include "continuous_frame_test.moc"
