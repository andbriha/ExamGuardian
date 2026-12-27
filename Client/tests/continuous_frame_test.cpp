#include "ml_api_client.h"
#include "frame_encoder.h"
#include <QJsonDocument>
#include <QJsonObject>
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
        QCOMPARE(QImage::fromData(FrameEncoder::continuous(image)).size(), QSize(960, 540));
        QCOMPARE(QImage::fromData(FrameEncoder::verification(image)).size(), QSize(960, 540));
        const auto small = image.copy(0, 0, 320, 240);
        QCOMPARE(QImage::fromData(FrameEncoder::continuous(small)).size(), small.size());
        QCOMPARE(QImage::fromData(FrameEncoder::verification(small)).size(), small.size());
    }

    void adaptiveSpacing() {
        QTcpServer server;
        QVERIFY(server.listen(QHostAddress::LocalHost));
        qputenv("EXAMGUARDIAN_URL", "http://127.0.0.1:" + QByteArray::number(server.serverPort()));
        MlApiClient client;
        QSignalSpy results(&client, &MlApiClient::continuousAnalysisFinished);
        client.setAuthToken("test");
        client.setSessionId(1);
        client.setAttemptToken("test");
        client.startContinuousAnalysis();
        QImage image(320, 240, QImage::Format_RGB32);
        image.fill(Qt::green);
        const QVideoFrame frame(image);
        auto respond = [&](int second, int interval, bool busy = false) {
            const int before = results.count();
            client.sendFrameForContinuousAnalysis(frame, second);
            QTRY_VERIFY(server.hasPendingConnections());
            auto *socket = server.nextPendingConnection();
            QByteArray request;
            QTRY_VERIFY((request += socket->readAll()).contains("\xff\xd9"));
            QVERIFY(request.contains("relative_ts=" + QByteArray::number(second) + " "));
            QJsonObject data{{"status", "processed"}, {"violation", false}};
            if (interval) data.insert("next_frame_interval_seconds", interval);
            const auto body = QJsonDocument(data).toJson();
            const QByteArray status = busy ? "429 Too Many Requests" : "200 OK";
            socket->write("HTTP/1.1 " + status + "\r\nContent-Length: " + QByteArray::number(body.size())
                          + "\r\nConnection: close\r\n\r\n" + body);
            QTRY_COMPARE(results.count(), before + 1);
            QCOMPARE(results.last().first().toBool(), !busy);
        };
        respond(1, 2);
        client.sendFrameForContinuousAnalysis(frame, 2);
        respond(3, 1);
        respond(4, 0, true);
        client.sendFrameForContinuousAnalysis(frame, 5);
        respond(6, 999);
        respond(7, 0);
        respond(8, 2);
        client.sendFrameForContinuousAnalysis(frame, 9);
        respond(10, 4);
        client.sendFrameForContinuousAnalysis(frame, 11);
        client.sendFrameForContinuousAnalysis(frame, 12);
        client.sendFrameForContinuousAnalysis(frame, 13);
        respond(14, 1);
        client.startContinuousAnalysis();
        respond(15, 1);

        client.setInitialCameraDelay(1);
        client.startContinuousAnalysis();
        client.sendFrameForContinuousAnalysis(frame, 16);
        respond(17, 1);
        client.startContinuousAnalysis();
        respond(18, 1);
        client.setInitialCameraDelay(99);
        client.startContinuousAnalysis();
        respond(19, 1);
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
