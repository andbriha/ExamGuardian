#include <QtTest>
#include <QTcpServer>
#include <QTcpSocket>
#include <QJsonDocument>
#include <QJsonObject>
#include <QCryptographicHash>
#include <QFile>
#include <QFileInfo>
#include <QStandardPaths>
#include <QRegularExpression>
#include <QUrl>
#include <QUuid>
#include "core_api_client.h"

class UploadQueueTest : public QObject {
    Q_OBJECT
private slots:
    void interruptedUploadRetriesWithoutRestart() {
        QCoreApplication::setApplicationName("QueueDisconnect-"+QUuid::createUuid().toString(QUuid::WithoutBraces));
        QStandardPaths::setTestModeEnabled(true);
        QTcpServer server;
        QVERIFY(server.listen(QHostAddress::LocalHost));
        qputenv("EXAMGUARDIAN_URL", ("http://127.0.0.1:"+QString::number(server.serverPort())).toUtf8());
        const auto claims = QJsonDocument(QJsonObject{{"sub", QUuid::createUuid().toString(QUuid::WithoutBraces)}})
            .toJson(QJsonDocument::Compact).toBase64(QByteArray::Base64UrlEncoding | QByteArray::OmitTrailingEquals);
        CoreApiClient client;
        client.setAuthToken("header." + QString::fromLatin1(claims) + ".signature");
        client.setAttemptTokens(77, "attempt", "delivery");
        const auto path = QUrl(client.beginRecording(77, "screen", 1, 0)).toLocalFile();
        const QByteArray media(4 * 1024 * 1024, 'Z');
        QFile file(path);
        QVERIFY(file.open(QIODevice::WriteOnly));
        QCOMPARE(file.write(media), media.size());
        file.close();
        QSignalSpy delivered(&client, &CoreApiClient::videoUploadedSuccessfully);
        client.uploadVideoChunk("77", 1, path, "screen", 0, 1);
        QTRY_VERIFY_WITH_TIMEOUT(server.hasPendingConnections(), 5000);
        auto *first = server.nextPendingConnection();
        QTRY_VERIFY_WITH_TIMEOUT(first->bytesAvailable() >= 8192, 5000);
        QVERIFY(first->read(8192).contains(QByteArray(1024, 'Z')));
        first->abort();

        QTRY_VERIFY_WITH_TIMEOUT(server.hasPendingConnections(), 10000);
        QCOMPARE(client.pendingUploads(), 1);
        QCOMPARE(delivered.count(), 0);
        QVERIFY(QFile::exists(path));
        auto *retry = server.nextPendingConnection();
        QTRY_VERIFY_WITH_TIMEOUT(retry->peek(8192).contains("\r\n\r\n"), 5000);
        const auto header = retry->peek(8192).split('\n');
        qint64 length = 0;
        for (const auto &line : header) {
            if (line.trimmed().isEmpty()) break;
            if (line.toLower().startsWith("content-length:")) length = line.mid(15).trimmed().toLongLong();
        }
        QVERIFY(length > media.size());
        const auto headerSize = retry->peek(8192).indexOf("\r\n\r\n") + 4;
        QTRY_VERIFY_WITH_TIMEOUT(retry->bytesAvailable() >= headerSize + length, 10000);
        const auto bytes = retry->readAll();
        QVERIFY(bytes.startsWith("POST /api/video/upload-chunk "));
        QVERIFY(bytes.contains(media));
        const auto hash = QCryptographicHash::hash(media, QCryptographicHash::Sha256).toHex().toUpper();
        const auto ack = QJsonDocument(QJsonObject{{"sessionId",77},{"chunkIndex",1},{"stream","screen"},
            {"sha256",QString::fromLatin1(hash)}}).toJson(QJsonDocument::Compact);
        retry->write("HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: " +
                     QByteArray::number(ack.size()) + "\r\n\r\n" + ack);
        retry->disconnectFromHost();
        QTRY_COMPARE_WITH_TIMEOUT(delivered.count(), 1, 5000);
        QCOMPARE(client.pendingUploads(), 0);
        QVERIFY(!QFile::exists(path));
        QFile::remove(QFileInfo(path).absolutePath()+"/uploads.json");
        QFile::remove(QFileInfo(path).absolutePath()+"/evidence-tokens.json");
    }

    void switchingUsersIsolatesPendingUploads() {
        QCoreApplication::setApplicationName("QueueSwitch-"+QUuid::createUuid().toString(QUuid::WithoutBraces));
        QStandardPaths::setTestModeEnabled(true);
        QTcpServer server;
        QVERIFY(server.listen(QHostAddress::LocalHost));
        qputenv("EXAMGUARDIAN_URL", ("http://127.0.0.1:"+QString::number(server.serverPort())).toUtf8());
        const auto token = [] {
            const auto claims = QJsonDocument(QJsonObject{{"sub", QUuid::createUuid().toString(QUuid::WithoutBraces)}})
                .toJson(QJsonDocument::Compact).toBase64(QByteArray::Base64UrlEncoding | QByteArray::OmitTrailingEquals);
            return "header." + QString::fromLatin1(claims) + ".signature";
        };
        const QString first = token(), second = token();
        CoreApiClient client;
        client.setAuthToken(first);
        client.setAttemptTokens(42, "attempt", "first-delivery");
        const auto path = QUrl(client.beginRecording(42, "camera", 1, 0)).toLocalFile();
        QFile file(path);
        QVERIFY(file.open(QIODevice::WriteOnly));
        file.write("first student's recording");
        file.close();
        client.uploadVideoChunk("42", 1, path, "camera", 0, 1);
        QTRY_VERIFY_WITH_TIMEOUT(server.hasPendingConnections(), 5000);
        auto *old = server.nextPendingConnection();
        QTRY_VERIFY_WITH_TIMEOUT(old->peek(8192).contains("\r\n\r\n"), 5000);
        QVERIFY(old->readAll().contains("first-delivery"));
        client.setAuthToken(second);
        QCOMPARE(client.pendingUploads(), 0);
        client.uploadVideoChunk("42", 1, path, "camera", 0, 1);
        QCOMPARE(client.pendingUploads(), 0);
        const auto secondPath = QUrl(client.beginRecording(43, "screen", 1, 0)).toLocalFile();
        QVERIFY(!secondPath.isEmpty());
        QVERIFY(QFileInfo(secondPath).absolutePath() != QFileInfo(path).absolutePath());
        QCOMPARE(client.pendingUploads(), 1);
        client.setAuthToken({});
        QCOMPARE(client.pendingUploads(), 0);
        QVERIFY(client.beginRecording(43, "camera", 1, 0).isEmpty());
        client.setAuthToken(first);
        QCOMPARE(client.pendingUploads(), 1);
        QTRY_VERIFY_WITH_TIMEOUT(server.hasPendingConnections(), 5000);
        auto *retry = server.nextPendingConnection();
        QTRY_VERIFY_WITH_TIMEOUT(retry->peek(8192).contains("\r\n\r\n"), 5000);
        const auto headers = retry->readAll();
        QVERIFY(headers.contains(first.toUtf8()));
        QVERIFY(headers.contains("first-delivery"));
        QVERIFY(!headers.contains(second.toUtf8()));
        client.setAuthToken({});
        QVERIFY(QFile::exists(path));
        QFile::remove(path);
        QFile::remove(QFileInfo(secondPath).absolutePath()+"/uploads.json");
        QFile::remove(QFileInfo(path).absolutePath()+"/uploads.json");
        QFile::remove(QFileInfo(path).absolutePath()+"/evidence-tokens.json");
    }

    void wrongAcknowledgementPreservesFileAndRestartRecovers() {
        QCoreApplication::setApplicationName("QueueContract-"+QUuid::createUuid().toString(QUuid::WithoutBraces));
        QStandardPaths::setTestModeEnabled(true);
        QTcpServer server;
        QVERIFY(server.listen(QHostAddress::LocalHost));
        qputenv("EXAMGUARDIAN_URL",("http://127.0.0.1:"+QString::number(server.serverPort())).toUtf8());
        const QByteArray media="test-media-content";
        const QString hash=QString::fromLatin1(QCryptographicHash::hash(media,QCryptographicHash::Sha256).toHex().toUpper());
        int requests=0; bool correctAck=false; bool sawEvidenceToken=false;
        connect(&server,&QTcpServer::newConnection,this,[&] {
            auto *socket=server.nextPendingConnection();
            connect(socket,&QTcpSocket::readyRead,socket,[&,socket] {
                auto bytes=socket->property("received").toByteArray()+socket->readAll();
                socket->setProperty("received",bytes);
                const int end=bytes.indexOf("\r\n\r\n"); if (end<0) return;
                const auto header=bytes.left(end);
                const QRegularExpression length("Content-Length: (\\d+)",QRegularExpression::CaseInsensitiveOption);
                const auto match=length.match(QString::fromLatin1(header));
                if (!match.hasMatch() || bytes.size()<end+4+match.captured(1).toInt()) return;
                ++requests;
                if(header.startsWith("POST /api/video/41/finalize ")) {
                    socket->write("HTTP/1.1 404 Not Found\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{}");socket->disconnectFromHost();return;
                }
                sawEvidenceToken=header.toLower().contains("x-evidence-token: delivery-capability");
                const auto json=QJsonDocument(QJsonObject{{"sessionId",42},{"chunkIndex",1},{"stream","camera"},{"sha256",correctAck ? hash : "incorrect"}}).toJson(QJsonDocument::Compact);
                socket->write("HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: "+QByteArray::number(json.size())+"\r\nConnection: close\r\n\r\n"+json);
                socket->disconnectFromHost();
            });
            connect(socket,&QTcpSocket::disconnected,socket,&QObject::deleteLater);
        });
        const auto claims=QJsonDocument(QJsonObject{{"sub",QUuid::createUuid().toString(QUuid::WithoutBraces)}}).toJson(QJsonDocument::Compact).toBase64(QByteArray::Base64UrlEncoding|QByteArray::OmitTrailingEquals);
        const QString token="header."+QString::fromLatin1(claims)+".signature";
        QString path;
        {
            CoreApiClient client;
            client.setAuthToken(token);
            client.finalizeEvidence(40,0,0); // another orphan without a capability
            client.setAttemptTokens(41,"old-attempt","old-delivery");
            client.finalizeEvidence(41,0,0); // deleted previous attempt returns 404
            client.setAttemptTokens(42,"attempt-capability","delivery-capability");
            path=QUrl(client.beginRecording(42,"camera",1,0)).toLocalFile();
            QVERIFY(!path.isEmpty());
            QCOMPARE(client.pendingUploads(),3); // intent is durable before capture begins
            QFile file(path); QVERIFY(file.open(QIODevice::WriteOnly)); QCOMPARE(file.write(media),media.size()); file.close();
            QSignalSpy failure(&client,&CoreApiClient::videoUploadFailed);
            client.uploadVideoChunk("42",1,path,"camera",0,1);
            QTRY_VERIFY_WITH_TIMEOUT(failure.count()>=2 && requests>=2,5000);
            QVERIFY(QFile::exists(path)); QCOMPARE(client.pendingUploads(),3);
            client.setAuthToken(token); // refresh must not reload/reclassify a running recording
            QVERIFY(QFile::exists(path));
        }
        correctAck=true;
        {
            CoreApiClient restarted;
            QSignalSpy delivered(&restarted,&CoreApiClient::videoUploadedSuccessfully);
            restarted.setAuthToken(token); // reloads both disk queue and delivery capability
            QTRY_COMPARE_WITH_TIMEOUT(delivered.count(),1,5000);
            QVERIFY(!QFile::exists(path)); QCOMPARE(restarted.pendingUploads(),2);
        }
        QVERIFY(sawEvidenceToken); QVERIFY(requests>=2);
        QFile::remove(QFileInfo(path).absolutePath()+"/uploads.json");
        QFile::remove(QFileInfo(path).absolutePath()+"/evidence-tokens.json");
    }
};

QTEST_GUILESS_MAIN(UploadQueueTest)
#include "upload_queue_test.moc"
