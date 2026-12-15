#include "listening_player.h"
#include <QtTest>
#include <QAudioBuffer>
#include <QAudioBufferOutput>

class ListeningPlayerTest : public QObject {
    Q_OBJECT
private slots:
    void decodeReplayAndCancel() {
        QByteArray wav;
        QDataStream stream(&wav, QIODevice::WriteOnly);
        stream.setByteOrder(QDataStream::LittleEndian);
        stream.writeRawData("RIFF", 4);
        stream << quint32(36 + 12800);
        stream.writeRawData("WAVEfmt ", 8);
        stream << quint32(16) << quint16(1) << quint16(1) << quint32(16000)
               << quint32(32000) << quint16(2) << quint16(16);
        stream.writeRawData("data", 4);
        for (int i = 0; i < 6400; ++i)
            stream << qint16(500 * qSin(0.2 * i));

        QNetworkAccessManager network;
        QNetworkRequest clip(QUrl("data:audio/wav;base64," + wav.toBase64()));
        QNetworkRequest invalid(QUrl("data:text/plain,invalid"));
        QAudioBufferOutput decoded;
        ListeningPlayer listening;
        listening.m_output.setMuted(true);
        listening.m_player.setAudioBufferOutput(&decoded);
        int frames = 0;
        connect(&decoded, &QAudioBufferOutput::audioBufferReceived, this,
                [&](const QAudioBuffer &buffer) { frames += buffer.frameCount(); });

        listening.play(network, clip, 1);
        QTRY_VERIFY(frames > 0);
        QTRY_COMPARE(listening.state(), "idle");
        frames = 0;
        listening.play(network, invalid, 1); // Same question reuses its clip.
        QTRY_VERIFY(frames > 0);
        listening.stop();
        QVERIFY(listening.m_audio.data().isEmpty());
        listening.play(network, invalid, 2);
        QTRY_COMPARE(listening.state(), "error");
        listening.play(network, clip, 2);
        listening.stop();
        QCoreApplication::processEvents();
        QCOMPARE(listening.state(), "idle");
        QVERIFY(!listening.m_audio.isOpen());
    }
};

QTEST_GUILESS_MAIN(ListeningPlayerTest)
#include "listening_player_test.moc"
