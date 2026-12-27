#include <QJsonArray>
#include "answer_sync.h"
#include <QJsonDocument>
#include <QTcpServer>
#include <QTcpSocket>
#include <QTemporaryDir>
#include <QtTest>

class AnswerSyncTest : public QObject {
    Q_OBJECT
    QTemporaryDir directory;
    QTcpServer server;
    QNetworkAccessManager network;
    QNetworkRequest request;
    AnswerSync sync;
    QString path;
    QList<QTcpSocket *> clients;
    QList<QJsonObject> bodies;
    QList<QByteArray> headers;

    void respond(int index, const QByteArray &body) {
        auto *socket = clients.at(index);
        socket->write("HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: " +
                      QByteArray::number(body.size()) + "\r\n\r\n" + body);
        socket->disconnectFromHost();
    }

private slots:
    void initTestCase() {
        QVERIFY(directory.isValid());
        QVERIFY(server.listen(QHostAddress::LocalHost));
        request.setUrl(QUrl(QString("http://127.0.0.1:%1/answers").arg(server.serverPort())));
        connect(&server, &QTcpServer::newConnection, this, [this] {
            auto *socket = server.nextPendingConnection();
            connect(socket, &QTcpSocket::readyRead, this, [this, socket, bytes = QByteArray()]() mutable {
                bytes += socket->readAll();
                const auto end = bytes.indexOf("\r\n\r\n");
                if (end < 0) return;
                const auto doc = QJsonDocument::fromJson(bytes.mid(end + 4));
                if (!doc.isObject()) return;
                clients.append(socket);
                headers.append(bytes.left(end).toLower());
                bodies.append(doc.object());
            });
        });
    }

    void init() {
        clients.clear();
        bodies.clear();
        headers.clear();
        path = directory.filePath(QString::fromLatin1(QTest::currentTestFunction()));
        sync.begin(7, path, {});
    }

    void lostReceiptRetriesSameRevisionAndRejectsStaleAck() {
        sync.begin(7, path, {}, 5);
        QSignalSpy saved(&sync, &AnswerSync::saved);
        sync.save({{"1", 1}}, network, request);
        QTRY_COMPARE(bodies.size(), 1);
        QVERIFY(headers.first().contains("x-answer-revision: 6"));
        clients.first()->write("HTTP/1.1 503 Busy\r\nConnection: close\r\nContent-Length: 0\r\n\r\n");
        clients.first()->disconnectFromHost();
        QTRY_COMPARE(bodies.size(), 2);
        QVERIFY(headers.last().contains("x-answer-revision: 6"));
        respond(1, R"({"id":7,"answerRevision":5,"savedAnswers":{"1":1}})");
        QTRY_COMPARE(saved.size(), 2);
        QVERIFY(!saved.last().first().toBool());
        QVERIFY(QFile::exists(path));
        sync.save({{"1", 0}}, network, request);
        QTRY_COMPARE(bodies.size(), 3);
        QVERIFY(headers.last().contains("x-answer-revision: 7"));
        respond(2, R"({"id":7,"answerRevision":7,"savedAnswers":{"1":0}})");
        QTRY_VERIFY(!QFile::exists(path));
        QCOMPARE(sync.prepareSubmission(bodies.last()), 7);
        QCOMPARE(sync.prepareSubmission({}), 8);
    }

    void submitBeforeDebounceReplacesPendingRetry() {
        sync.begin(7, path, {}, 0);
        sync.save({{"1", "draft"}}, network, request);
        QTRY_COMPARE(bodies.size(), 1);
        const QJsonObject final{{"1", "done"}};
        QCOMPARE(sync.prepareSubmission(final), 2);
        respond(0, R"({"id":7,"answerRevision":1,"savedAnswers":{"1":"draft"}})");
        QTRY_COMPARE(bodies.size(), 2);
        QCOMPARE(bodies.last(), final);
        QVERIFY(headers.last().contains("x-answer-revision: 2"));
        respond(1, R"({"id":7,"answerRevision":2,"savedAnswers":{"1":"done"}})");
        QTRY_VERIFY(!QFile::exists(path));
    }

    void onlyLatestEditIsConfirmed() {
        QSignalSpy saved(&sync, &AnswerSync::saved);
        sync.save({{"1", 0}}, network, request);
        sync.save({{"1", 1}}, network, request);
        sync.save({{"1", 2}}, network, request);
        QTRY_COMPARE(bodies.size(), 1);
        respond(0, R"({"id":7,"savedAnswers":{"1":0}})");
        QTRY_COMPARE(bodies.size(), 2);
        QCOMPARE(bodies.last().value("1").toInt(), 2);
        QCOMPARE(saved.size(), 0);
        QVERIFY(QFile::exists(path));
        respond(1, R"({"id":7,"savedAnswers":{"1":2}})");
        QTRY_COMPARE(saved.size(), 1);
        QVERIFY(saved.first().first().toBool());
        QVERIFY(!QFile::exists(path));
        sync.save({{"1", 2}}, network, request);
        QVERIFY(!QFile::exists(path));
        QTest::qWait(50);
        QCOMPARE(bodies.size(), 2);
    }

    void invalidReceiptPreservesDraftAcrossRestart() {
        QSignalSpy saved(&sync, &AnswerSync::saved);
        const QVariantMap answers{{"1", 2}};
        sync.save(answers, network, request);
        QTRY_COMPARE(bodies.size(), 1);
        respond(0, R"({"id":8,"savedAnswers":{"1":2}})");
        QTRY_COMPARE(saved.size(), 1);
        QVERIFY(!saved.first().first().toBool());
        AnswerSync restarted;
        QCOMPARE(restarted.begin(7, path, {}), answers);
        restarted.save(answers, network, request);
        QTRY_COMPARE(bodies.size(), 2);
        respond(1, R"({"id":7,"savedAnswers":{"1":2}})");
        QTRY_VERIFY(!QFile::exists(path));
    }

    void lostConnectionAndRevertedEdit() {
        QSignalSpy saved(&sync, &AnswerSync::saved);
        sync.save({{"1", 1}}, network, request);
        QTRY_COMPARE(bodies.size(), 1);
        clients.first()->write("HTTP/1.1 200 OK\r\nContent-Length: 50\r\n\r\n{");
        clients.first()->disconnectFromHost();
        QTRY_COMPARE(saved.size(), 1);
        QVERIFY(!saved.first().first().toBool());
        QVERIFY(QFile::exists(path));
        sync.save({}, network, request);
        QTRY_COMPARE(bodies.size(), 2);
        QVERIFY(bodies.last().isEmpty());
        respond(1, R"({"id":7,"savedAnswers":{}})");
        QTRY_VERIFY(!QFile::exists(path));
    }

    void lateReplyCannotClearAnotherAttempt() {
        QSignalSpy saved(&sync, &AnswerSync::saved);
        sync.save({{"1", 2}}, network, request);
        QTRY_COMPARE(bodies.size(), 1);
        const QString other = path + ".other";
        sync.begin(8, other, {});
        sync.save({{"1", 2}}, network, request);
        QTRY_COMPARE(bodies.size(), 2);
        respond(0, R"({"id":7,"savedAnswers":{"1":2}})");
        QTRY_COMPARE(clients.first()->state(), QAbstractSocket::UnconnectedState);
        QVERIFY(QFile::exists(other));
        respond(1, R"({"id":8,"savedAnswers":{"1":2}})");
        QTRY_VERIFY(!QFile::exists(other));
        QVERIFY(QFile::exists(path));
        QCOMPARE(saved.size(), 1);
    }

    void earlierGradedSnapshotKeepsLocalDraft() {
        sync.save({{"1", 2}}, network, request);
        QTRY_COMPARE(bodies.size(), 1);
        sync.finish({{"1", 1}});
        respond(0, R"({"id":7,"savedAnswers":{"1":2}})");
        QTRY_COMPARE(clients.first()->state(), QAbstractSocket::UnconnectedState);
        QVERIFY(QFile::exists(path));
    }

    void corruptFileDoesNotEraseServerAnswers() {
        QFile file(path);
        QVERIFY(file.open(QIODevice::WriteOnly));
        file.write("{");
        file.close();
        const QJsonObject answers{{"1", 3}};
        QCOMPARE(sync.begin(7, path, answers), answers.toVariantMap());
    }

    void resumeCombinesIndependentChangesAndFlagsConflicts() {
        sync.begin(7, path, {{"1", 0}, {"2", 0}, {"3", 0}});
        sync.save({{"1", 1}, {"2", 0}, {"3", 1}}, network, request);
        QTRY_COMPARE(bodies.size(), 1);
        const QJsonObject serverAnswers{{"1", 0}, {"2", 2}, {"3", 2}, {"4", 0}};
        const QVariantMap merged{{"1", 1}, {"2", 2}, {"3", 2}, {"4", 0}};
        sync.finish({});
        respond(0, R"({"id":7,"savedAnswers":{}})");
        AnswerSync resumed;
        QCOMPARE(resumed.begin(7, path, serverAnswers), merged);
        QCOMPARE(resumed.conflicts(), QVariantMap({{"3", 1}}));
        resumed.save(merged, network, request);
        QTRY_COMPARE(bodies.size(), 2);
        QCOMPARE(bodies.last(), QJsonObject::fromVariantMap(merged));
        QSignalSpy saved(&resumed, &AnswerSync::saved);
        respond(1, R"({"id":7,"savedAnswers":{"1":1,"2":2,"3":2,"4":0}})");
        QTRY_COMPARE(saved.size(), 1);
        AnswerSync restarted;
        QCOMPARE(restarted.begin(7, path, bodies.last()), merged);
        QCOMPARE(restarted.conflicts(), QVariantMap({{"3", 1}}));
        restarted.resolve("3");
        restarted.save(merged, network, request);
        QTRY_COMPARE(bodies.size(), 3);
        respond(2, R"({"id":7,"savedAnswers":{"1":1,"2":2,"3":2,"4":0}})");
        QTRY_VERIFY(!QFile::exists(path));
    }

    void restoreOrderedAnswerFields() {
        QFile file(path);
        QVERIFY(file.open(QIODevice::WriteOnly));
        file.write(R"({"version":1,"session":7,"base":{},"answers":{"1":["one",""],"2":["X","Y"]}})");
        file.close();
        const auto merged = sync.begin(7, path, {{"2", QJsonArray{"Y", "X"}}});
        QCOMPARE(merged.value("1").toStringList(), QStringList({"one", ""}));
        QCOMPARE(sync.conflicts().value("2").toStringList(), QStringList({"X", "Y"}));
    }

    void recoverWrittenDraftAndKeepServerConflict() {
        QFile file(path);
        QVERIFY(file.open(QIODevice::WriteOnly));
        file.write(R"({"version":1,"session":7,"base":{"1":"old"},"answers":{"1":"edited","2":"draft"}})");
        file.close();
        const auto merged = sync.begin(7, path, {{"1", "server"}});
        QCOMPARE(merged.value("1").toString(), "server");
        QCOMPARE(merged.value("2").toString(), "draft");
        QCOMPARE(sync.conflicts().value("1").toString(), "edited");
    }

    void legacyDraftNeverReplacesDifferentServerChoice() {
        QFile file(path);
        QVERIFY(file.open(QIODevice::WriteOnly));
        file.write(R"({"1":0,"2":1})");
        file.close();
        const QVariantMap merged{{"1", 2}, {"2", 1}};
        QCOMPARE(sync.begin(7, path, {{"1", 2}}), merged);
        QCOMPARE(sync.conflicts(), QVariantMap({{"1", 0}}));
    }

    void restartAfterLostReceiptNeedsNoDuplicateRequest() {
        sync.save({{"1", 1}}, network, request);
        QTRY_COMPARE(bodies.size(), 1);
        AnswerSync restarted;
        const auto answers = restarted.begin(7, path, {{"1", 1}});
        restarted.save(answers, network, request);
        QVERIFY(!QFile::exists(path));
        QVERIFY(restarted.conflicts().isEmpty());
        sync.finish({});
        respond(0, R"({"id":7,"savedAnswers":{"1":1}})");
    }
};

QTEST_GUILESS_MAIN(AnswerSyncTest)
#include "answer_sync_test.moc"
