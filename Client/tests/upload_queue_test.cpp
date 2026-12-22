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
#include <QProcess>
#include <QMediaCaptureSession>
#include <QMediaRecorder>
#include <QMediaFormat>
#include <QVideoFrameInput>
#include <QVideoFrame>
#include <QImage>
#include <cstdlib>
#include "core_api_client.h"

class UploadQueueTest : public QObject {
    Q_OBJECT
    static QString testToken() {
        const auto claims = QJsonDocument(QJsonObject{{"sub", QUuid::createUuid().toString(QUuid::WithoutBraces)}})
            .toJson(QJsonDocument::Compact).toBase64(QByteArray::Base64UrlEncoding | QByteArray::OmitTrailingEquals);
        return "header." + QString::fromLatin1(claims) + ".signature";
    }
private slots:
    void rateLimitedReportsDoNotBlockVideo() {
        UploadStore queue;
        queue.evidenceTokens.insert("1", "token");
        queue.entries.append(QJsonObject{{"kind","event"},{"sessionId","1"}});
        queue.entries.append(QJsonObject{{"kind","finalize"},{"sessionId","1"}});
        queue.entries.append(QJsonObject{{"sessionId","1"},{"chunkIndex",1}});
        QCOMPARE(queue.nextUpload({}, true), 2);
        queue.entries.removeAt(2);
        QCOMPARE(queue.nextUpload({}, true), -1);
        QCOMPARE(queue.nextUpload({}), 0);
    }

    void timelineRetriesAfterConnectionLossWithoutNewActivity() {
        QTcpServer server;
        QVERIFY(server.listen(QHostAddress::LocalHost));
        qputenv("EXAMGUARDIAN_URL", ("http://127.0.0.1:" + QString::number(server.serverPort())).toUtf8());
        CoreApiClient client;
        client.setAuthToken(testToken());
        client.setAttemptTokens(88, "attempt", "delivery");
        client.queueTimeline(88, QJsonArray{QJsonObject{{"question", 1}}});
        QByteArray original;
        for (int attempt = 0; attempt < 2; ++attempt) {
            QTRY_VERIFY_WITH_TIMEOUT(server.hasPendingConnections(), 4500);
            auto *socket = server.nextPendingConnection();
            QTRY_VERIFY(socket->peek(8192).contains("\r\n\r\n"));
            const auto data = socket->peek(8192);
            const auto bodyStart = data.indexOf("\r\n\r\n") + 4;
            const auto length = QRegularExpression("(?i)content-length: *([0-9]+)")
                                    .match(QString::fromLatin1(data.left(bodyStart))).captured(1).toInt();
            QVERIFY(length > 0);
            QTRY_VERIFY(socket->bytesAvailable() >= bodyStart + length);
            const auto request = socket->readAll();
            const auto payload = request.mid(request.indexOf("\r\n\r\n") + 4);
            if (!attempt) {
                original = payload;
                socket->abort();
            } else {
                QCOMPARE(payload, original);
                const auto body = QJsonDocument::fromJson(payload).toJson(QJsonDocument::Compact);
                socket->write("HTTP/1.1 200 OK\r\nContent-Length: " + QByteArray::number(body.size()) + "\r\n\r\n" + body);
            }
            socket->disconnectFromHost();
        }
        QTRY_COMPARE(client.pendingUploads(), 0);
    }

    void finalizationWaitsOnlyForPendingWorkInItsOwnAttempt() {
        UploadStore store;
        store.evidenceTokens = {{"1", "first"}, {"2", "second"}};
        store.entries = QJsonArray{
            QJsonObject{{"sessionId", "1"}, {"ready", false}},
            QJsonObject{{"sessionId", "1"}, {"kind", "finalize"}},
            QJsonObject{{"sessionId", "2"}, {"blocked", true}},
            QJsonObject{{"sessionId", "2"}, {"unrecoverable", true}},
            QJsonObject{{"sessionId", "2"}, {"kind", "finalize"}},
        };
        QCOMPARE(store.nextUpload({}), 4);
        QCOMPARE(store.nextUpload({"2"}), -1);
        store.entries.append(QJsonObject{{"sessionId", "3"}, {"ready", true}});
        QCOMPARE(store.nextUpload({"2"}), -1);
        store.evidenceTokens["3"] = "third";
        QCOMPARE(store.nextUpload({"2"}), 5);
        store.entries.removeFirst();
        QCOMPARE(store.nextUpload({}), 0);
    }

    void cancelledRecoveryDoesNotReportIntoNextQueue() {
        RecordingRecovery recovery;
        QSignalSpy inspected(&recovery, &RecordingRecovery::inspected);
        const QJsonObject oldClip{{"path", "missing-first.mp4"}, {"ready", false}};
        const QJsonObject newClip{{"path", "missing-second.mp4"}, {"ready", false}};
        recovery.start({oldClip, oldClip});
        recovery.cancel();
        inspected.clear();
        recovery.start({newClip});
        QTRY_COMPARE_WITH_TIMEOUT(inspected.count(), 1, 17000);
        QCOMPARE(inspected.first().first().toJsonObject(), newClip);
        QCOMPARE(inspected.first().last().toLongLong(), 0LL);
        QTest::qWait(100);
        QCOMPARE(inspected.count(), 1);
    }

    void unfinishedAttemptDoesNotBlockLaterMedia() {
        QStandardPaths::setTestModeEnabled(true);
        QTcpServer server;
        QVERIFY(server.listen(QHostAddress::LocalHost));
        qputenv("EXAMGUARDIAN_URL", ("http://127.0.0.1:" + QString::number(server.serverPort())).toUtf8());
        CoreApiClient client;
        client.setAuthToken(testToken());
        client.setAttemptTokens(88,"attempt","delivery");
        client.finalizeEvidence(88,1,1);
        QTRY_VERIFY(server.hasPendingConnections());
        auto *first = server.nextPendingConnection();
        QTRY_VERIFY(first->peek(8192).contains("\"screen\""));
        first->readAll();
        auto path = QUrl(client.beginRecording(88,"camera",2,30)).toLocalFile();
        QFile video(path);
        QVERIFY(video.open(QIODevice::WriteOnly));
        video.write("queued-clip");
        video.close();
        client.uploadVideoChunk("88",2,path,"camera",30,1);
        first->write("HTTP/1.1 409 Conflict\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{}");
        first->disconnectFromHost();
        QTRY_VERIFY(server.hasPendingConnections());
        auto *next = server.nextPendingConnection();
        QTRY_VERIFY(next->peek(8192).contains("queued-clip"));
        QCOMPARE(client.pendingUploads(), 2);
        client.setAuthToken({});
        video.remove();
        auto directory = QFileInfo(path).absolutePath();
        QFile::remove(directory+"/uploads.json");
        QFile::remove(directory+"/evidence-tokens.json");
    }

    void restartUsesIndependentStreamIndices() {
        QStandardPaths::setTestModeEnabled(true);
        QTcpServer server;
        QVERIFY(server.listen(QHostAddress::LocalHost));
        qputenv("EXAMGUARDIAN_URL", ("http://127.0.0.1:" + QString::number(server.serverPort())).toUtf8());
        CoreApiClient client;
        client.setAuthToken(testToken());
        client.setAttemptTokens(88,"attempt","delivery");
        auto path = QUrl(client.beginRecording(88,"camera",4,90)).toLocalFile();
        QVERIFY(!path.isEmpty());
        connect(&server, &QTcpServer::newConnection, this, [&] {
            auto *socket = server.nextPendingConnection();
            connect(socket, &QTcpSocket::readyRead, socket, [socket] {
                if (!socket->peek(8192).contains("\r\n\r\n")) return;
                const auto request = socket->readAll();
                const int last = request.contains("stream=camera") ? 3 : request.contains("stream=desk") ? 12 : 7;
                const auto json = QJsonDocument(QJsonArray{QJsonObject{{"chunkIndex", last}}}).toJson();
                socket->write("HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: " +
                              QByteArray::number(json.size()) + "\r\n\r\n" + json);
                socket->disconnectFromHost();
            });
        });
        QSignalSpy ready(&client, &CoreApiClient::recordingReady);
        client.fetchNextChunkIndex(88);
        QTRY_COMPARE(ready.size(), 1);
        QCOMPARE(ready.first().at(0).toInt(), 5);
        QCOMPARE(ready.first().at(1).toInt(), 8);
        QCOMPARE(ready.first().at(2).toInt(), 0);
        client.fetchNextChunkIndex(88, true);
        QTRY_COMPARE(ready.size(), 2);
        QCOMPARE(ready.last().at(2).toInt(), 13);
        auto directory = QFileInfo(path).absolutePath();
        QFile::remove(directory+"/uploads.json");
        QFile::remove(directory+"/evidence-tokens.json");
    }

    void lowSpaceLeavesExistingQueueIntact() {
        class LimitedStorage : public CoreApiClient {
        public:
            qint64 remaining = 512LL << 20;
            qint64 availableRecordingBytes() const override { return remaining; }
        } client;
        QStandardPaths::setTestModeEnabled(true);
        client.setAuthToken(testToken());
        auto path = QUrl(client.beginRecording(88, "camera", 1, 0)).toLocalFile();
        QVERIFY(!path.isEmpty());
        QFile queue(QFileInfo(path).absolutePath()+"/uploads.json");
        QVERIFY(queue.open(QIODevice::ReadOnly));
        auto before = queue.readAll();
        queue.close();
        client.remaining = 1024;
        QSignalSpy failed(&client, &CoreApiClient::videoUploadFailed);
        QVERIFY(client.beginRecording(88,"screen",1,0).isEmpty());
        QCOMPARE(failed.size(), 1);
        QCOMPARE(client.pendingUploads(), 1);
        QVERIFY(queue.open(QIODevice::ReadOnly));
        QCOMPARE(queue.readAll(), before);
        queue.remove();
    }

    void interruptedRecorderRecovery() {
        QStandardPaths::setTestModeEnabled(true);
        QCoreApplication::setApplicationName("InterruptedRecorder");
        qputenv("EXAMGUARDIAN_URL","http://127.0.0.1:0");
        const QString childToken = qEnvironmentVariable("EXAMGUARDIAN_TEST_CRASH_TOKEN");
        if (!childToken.isEmpty()) {
            CoreApiClient client;
            client.setAuthToken(childToken);
            QMediaCaptureSession capture;
            QVideoFrameInput source;
            QMediaRecorder recorder;
            capture.setVideoFrameInput(&source);
            capture.setRecorder(&recorder);
            recorder.setMediaFormat(QMediaFormat(QMediaFormat::MPEG4));
            for (int index : {1, 2}) {
                auto url = QUrl(client.beginRecording(88,"camera",index,index-1));
                recorder.setOutputLocation(url);
                recorder.record();
                for (int n = 0; n < 30; ++n) {
                    QImage image(320,240,QImage::Format_RGB32);
                    image.fill(QColor(n * 7, 60, 120));
                    QVideoFrame frame(image);
                    frame.setStartTime(n * 40000);
                    frame.setEndTime((n+1) * 40000);
                    bool sent = false;
                    QTRY_VERIFY_WITH_TIMEOUT(sent || (sent = source.sendVideoFrame(frame)), 2000);
                    QTest::qWait(5);
                }
                if (index == 2) {
                    QTRY_VERIFY(QFileInfo(url.toLocalFile()).exists());
                    std::_Exit(42); // bypass destructors while the second MP4 is still open
                }
                recorder.stop();
                QTRY_COMPARE(recorder.recorderState(), QMediaRecorder::StoppedState);
            }
        }
        const auto token = testToken();
        QProcess child;
        auto env = QProcessEnvironment::systemEnvironment();
        env.insert("EXAMGUARDIAN_TEST_CRASH_TOKEN", token);
        child.setProcessEnvironment(env);
        child.start(QCoreApplication::applicationFilePath(), {"interruptedRecorderRecovery"});
        QVERIFY(child.waitForFinished(25000));
        QVERIFY2(child.exitCode() == 42, (child.readAllStandardOutput()+child.readAllStandardError()).constData());
        CoreApiClient restarted;
        restarted.setAuthToken(token);
        QCOMPARE(restarted.pendingUploads(), 2);
        const auto extra = QUrl(restarted.beginRecording(88,"screen",1,0)).toLocalFile();
        QFile queue(QFileInfo(extra).absolutePath()+"/uploads.json");
        auto readQueue = [&]() {
            if (!queue.open(QIODevice::ReadOnly)) return QJsonArray{};
            const auto entries = QJsonDocument::fromJson(queue.readAll()).array();
            queue.close();
            return entries;
        };
        QTRY_VERIFY_WITH_TIMEOUT(readQueue().at(0).toObject()["ready"].toBool(), 18000);
        QTRY_VERIFY_WITH_TIMEOUT(readQueue().at(1).toObject().contains("unrecoverable")
                                 || readQueue().at(1).toObject()["ready"].toBool(), 18000);
        const auto entries = readQueue();
        QCOMPARE(entries.size(), 3);
        QVERIFY(!entries[2].toObject()["ready"].toBool());
        for (int i : {0, 1}) {
            auto path = entries[i].toObject()["path"].toString();
            QVERIFY(QFile::exists(path));
            QFile::remove(path);
        }
        queue.remove();
    }

    void offlineStreamsDrainBeforeFinalization_data() {
        QTest::addColumn<bool>("withDesk");
        QTest::newRow("standard") << false;
        QTest::newRow("paper") << true;
    }

    void offlineStreamsDrainBeforeFinalization() {
        QFETCH(bool, withDesk);
        QCoreApplication::setApplicationName("Offline-" + QUuid::createUuid().toString());
        QStandardPaths::setTestModeEnabled(true);
        QTcpServer server;
        QVERIFY(server.listen(QHostAddress::LocalHost));
        const auto port = server.serverPort();
        server.close();
        qputenv("EXAMGUARDIAN_URL", ("http://127.0.0.1:" + QString::number(port)).toUtf8());
        const auto claims = QJsonDocument(QJsonObject{{"sub", QUuid::createUuid().toString(QUuid::WithoutBraces)}})
            .toJson(QJsonDocument::Compact).toBase64(QByteArray::Base64UrlEncoding | QByteArray::OmitTrailingEquals);
        const auto token = "header." + QString::fromLatin1(claims) + ".signature";
        CoreApiClient client;
        client.setAuthToken(token);
        client.setAttemptTokens(77, "attempt", "delivery");
        QSignalSpy failures(&client, &CoreApiClient::videoUploadFailed);
        QSignalSpy finalized(&client, &CoreApiClient::evidenceFinalized);
        struct Clip { QString stream, path; int index; QByteArray data; };
        QList<Clip> clips;
        QStringList streams{"camera", "screen"};
        if (withDesk) streams << "desk";
        for (int index : {1, 2}) {
            for (const QString &stream : streams) {
                auto path = QUrl(client.beginRecording(77, stream, index, index-1)).toLocalFile();
                auto data = stream.toUtf8() + QByteArray::number(index);
                QFile file(path);
                QVERIFY(file.open(QIODevice::WriteOnly));
                QCOMPARE(file.write(data), data.size());
                file.close();
                clips.append(Clip{stream, path, index, data});
                client.uploadVideoChunk("77", index, path, stream, index-1, 1);
            }
        }
        client.finalizeEvidence(77, 2, 2, withDesk ? 2 : -1);
        QTRY_VERIFY(!failures.isEmpty());
        QCOMPARE(client.pendingUploads(), clips.size() + 1);
        for (const auto &clip : clips) QVERIFY(QFile::exists(clip.path));
        QVERIFY(server.listen(QHostAddress::LocalHost, port));
        auto respond = [](QTcpSocket *socket, QJsonObject body) {
            const auto json = QJsonDocument(body).toJson(QJsonDocument::Compact);
            socket->write("HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: " +
                          QByteArray::number(json.size()) + "\r\n\r\n" + json);
            socket->disconnectFromHost();
        };
        int uploaded = 0;
        int manifests = 0;
        connect(&server, &QTcpServer::newConnection, this, [&] {
            auto *socket = server.nextPendingConnection();
            connect(socket, &QTcpSocket::readyRead, socket, [&, socket] {
                auto bytes = socket->property("received").toByteArray() + socket->readAll();
                socket->setProperty("received", bytes);
                const auto end = bytes.indexOf("\r\n\r\n");
                if (end < 0) return;
                const QRegularExpression length("Content-Length: (\\d+)", QRegularExpression::CaseInsensitiveOption);
                const auto match = length.match(QString::fromLatin1(bytes.left(end)));
                if (!match.hasMatch() || bytes.size() < end + 4 + match.captured(1).toInt()) return;
                if (bytes.startsWith("POST /api/video/77/finalize ")) {
                    QCOMPARE(uploaded, clips.size());
                    const auto counts = QJsonDocument::fromJson(bytes.mid(end+4)).object();
                    QCOMPARE(counts["camera"].toInt(), 2);
                    QCOMPARE(counts["screen"].toInt(), 2);
                    QCOMPARE(counts.contains("desk"), withDesk);
                    if (withDesk) QCOMPARE(counts["desk"].toInt(), 2);
                    respond(socket, {{"sessionId",++manifests == 1 ? 78 : 77},{"status","Delivered"}});
                    return;
                }
                QVERIFY(bytes.startsWith("POST /api/video/upload-chunk "));
                QVERIFY(uploaded < clips.size());
                const auto &clip = clips[uploaded++];
                QVERIFY2(bytes.contains(clip.data), bytes.constData());
                const auto hash = QCryptographicHash::hash(clip.data, QCryptographicHash::Sha256).toHex().toUpper();
                respond(socket, {{"sessionId",77},{"chunkIndex",clip.index},{"stream",clip.stream},
                                 {"sha256",QString::fromLatin1(hash)}});
            });
        });
        failures.clear();
        QTRY_VERIFY_WITH_TIMEOUT(manifests == 1 && !failures.isEmpty(), 12000);
        QCOMPARE(client.pendingUploads(), 1);
        QVERIFY(finalized.isEmpty());
        for (const auto &clip : clips) QVERIFY(!QFile::exists(clip.path));
        client.setAuthToken(token);
        QTRY_COMPARE(finalized.count(), 1);
        QCOMPARE(client.pendingUploads(), 0);
        auto directory = QFileInfo(clips.first().path).absolutePath();
        QFile::remove(directory+"/uploads.json");
        QFile::remove(directory+"/evidence-tokens.json");
    }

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

    void backoffGrowsBeyondFiveSecondsOnRepeatedErrors() {
        QCoreApplication::setApplicationName("QueueBackoff-"+QUuid::createUuid().toString(QUuid::WithoutBraces));
        QStandardPaths::setTestModeEnabled(true);
        QTcpServer server;
        QVERIFY(server.listen(QHostAddress::LocalHost));
        const auto port = server.serverPort();
        qputenv("EXAMGUARDIAN_URL", ("http://127.0.0.1:"+QString::number(port)).toUtf8());
        QList<qint64> timestamps;
        QElapsedTimer clock;
        clock.start();
        connect(&server, &QTcpServer::newConnection, this, [&] {
            auto *socket = server.nextPendingConnection();
            connect(socket, &QTcpSocket::readyRead, socket, [&, socket] {
                if (!socket->peek(8192).contains("\r\n\r\n")) return;
                socket->readAll();
                timestamps.append(clock.elapsed());
                if (timestamps.size() == 1) {
                    socket->write("HTTP/1.1 429 Too Many Requests\r\nRetry-After: 2\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{}");
                    socket->disconnectFromHost();
                } else {
                    socket->abort();
                }
            });
            connect(socket, &QTcpSocket::disconnected, socket, &QObject::deleteLater);
        });
        CoreApiClient client;
        client.setAuthToken(testToken());
        client.setAttemptTokens(99, "attempt", "delivery");
        client.reportViolation(99, "app_switched", 0.0, 0, R"({"source":"client"})");
        QTRY_COMPARE_WITH_TIMEOUT(timestamps.size(), 2, 6000);
        const qint64 waitMs = timestamps[1] - timestamps[0];
        QVERIFY2(waitMs >= 1900, qPrintable(QString("Expected Retry-After >= 2s, got %1 ms").arg(waitMs)));
        client.setAuthToken({});
    }
};

QTEST_GUILESS_MAIN(UploadQueueTest)
#include "upload_queue_test.moc"
