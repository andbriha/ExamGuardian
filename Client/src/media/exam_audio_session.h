#pragma once

#include "audio_capture.h"
#include "pronunciation_player.h"

class ExamAudioSession final : public QObject {
    Q_OBJECT
public:
    explicit ExamAudioSession(QObject *parent = nullptr);
    void beginVerification();
    void endVerification();
    void setChallenge(const QString &task);
    void playPronunciation();
    void startMonitoring(int elapsedSeconds);
    void stopMonitoring();

signals:
    void verificationSample(const QByteArray &pcm);
    void monitoringSample(const QByteArray &pcm, int seconds);
    void syllablesChanged(const QString &syllables);
    void pronunciationPlayingChanged(bool playing);
    void verificationAudioStatus(const QString &message);
    void analysisStatusChanged(const QString &message);
    void microphoneAvailabilityChanged(bool available);

private:
    enum class Mode { Idle, Verification, Monitoring };
    Mode m_mode = Mode::Idle;
    bool m_pronunciationPlaying = false;
    QString m_syllables;
    PronunciationPlayer m_pronunciation;
    AudioCapture m_audio;
};
