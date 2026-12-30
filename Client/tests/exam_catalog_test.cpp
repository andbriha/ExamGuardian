#include <QtTest>
#include <QTcpServer>
#include <QTcpSocket>
#include "exams/exam_catalog.h"
#include "exams/interruption_client.h"

class ExamCatalogTest : public QObject {
    Q_OBJECT
    QTcpServer server;
    QNetworkAccessManager network;

    void respond(const QByteArray &route, const QByteArray &data) {
        QTRY_VERIFY(server.hasPendingConnections());
        auto *socket = server.nextPendingConnection();
        QByteArray request;
        QTRY_VERIFY((request += socket->readAll()).contains("\r\n\r\n"));
        QVERIFY(request.startsWith(route));
        QVERIFY(request.toLower().contains("authorization: bearer test"));
        socket->write("HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\nContent-Length: "
                      + QByteArray::number(data.size()) + "\r\n\r\n" + data);
        socket->disconnectFromHost();
    }

private slots:
    void initTestCase() {
        QVERIFY(server.listen(QHostAddress::LocalHost));
        qputenv("EXAMGUARDIAN_URL", "http://127.0.0.1:" + QByteArray::number(server.serverPort()));
    }

    void freshPromptDoesNotChangeCards() {
        ExamCatalog catalog(network, this);
        QSignalSpy changed(&catalog, &ExamCatalog::examsChanged);
        for (int hands : {1, 2}) {
            catalog.refresh("test");
            respond("GET /api/Exams ", QByteArray("[{\"id\":42,\"deskCheckHands\":") + QByteArray::number(hands) + "}]");
            QTRY_VERIFY(!catalog.loading());
            QCOMPARE(catalog.find(42).value("deskCheckHands").toInt(), hands);
            QCOMPARE(changed.count(), 1);
        }
    }

    void refreshUpdatesClockWithoutRebuildingCards() {
        ExamCatalog catalog(network, this);
        QSignalSpy changed(&catalog, &ExamCatalog::examsChanged);
        QSignalSpy loaded(&catalog, &ExamCatalog::loaded);
        QSignalSpy failed(&catalog, &ExamCatalog::loadFailed);
        catalog.refresh("test");
        catalog.refresh("test");
        QVERIFY(catalog.loading());
        respond("GET /api/Exams ", R"([{"id":42,"title":"Math","serverTimeUtc":"2026-01-01T12:00:00.000Z"}])");
        QTRY_COMPARE(loaded.count(), 1);
        QVERIFY(!catalog.loading());
        QCOMPARE(changed.count(), 1);
        QCOMPARE(catalog.find(42).value("title").toString(), QString("Math"));
        QVERIFY(!catalog.find(42).contains("serverTimeUtc"));
        QVERIFY(catalog.find(43).isEmpty());
        const double before = catalog.serverTimeMs();
        catalog.refresh("test");
        respond("GET /api/Exams ", R"([{"id":42,"title":"Math","serverTimeUtc":"2026-01-01T12:01:00.000Z"}])");
        QTRY_COMPARE(loaded.count(), 2);
        QVERIFY(catalog.serverTimeMs() > before + 50000);
        QCOMPARE(changed.count(), 1);
        catalog.refresh("test");
        respond("GET /api/Exams ", "{}");
        QTRY_COMPARE(failed.count(), 1);
        QCOMPARE(catalog.exams().size(), 1);
        QVERIFY(!server.hasPendingConnections());
    }

    void interruptionRequiresReasonAndUsesAttemptId() {
        InterruptionClient client(network, this);
        QSignalSpy finished(&client, &InterruptionClient::finished);
        client.requestResume("test", 15, "  ", {});
        client.requestResume("test", 42, "Power loss", {});
        respond("POST /api/ExamSessions/42/interruption ", "{}");
        QTRY_COMPARE(finished.count(), 1);
        QVERIFY(!server.hasPendingConnections());
    }
};

QTEST_GUILESS_MAIN(ExamCatalogTest)
#include "exam_catalog_test.moc"
