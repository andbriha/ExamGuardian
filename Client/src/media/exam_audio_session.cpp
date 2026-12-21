#include "exam_audio_session.h"

ExamAudioSession::ExamAudioSession(QObject *parent) : QObject(parent) {
    connect(&m_pronunciation, &PronunciationPlayer::activeChanged, this, [this](bool active) {
        m_pronunciationPlaying = active;
        m_audio.stop();
        emit pronunciationPlayingChanged(active);
        if (!active && m_mode == Mode::Verification) m_audio.start(0, 1);
        emit verificationAudioStatus(active ? "Listen to the sample. Microphone paused." : "Now repeat the syllables yourself.");
    });
    connect(&m_pronunciation, &PronunciationPlayer::unavailable, this, [this] {
        emit verificationAudioStatus("Could not play the sample. Check the audio output.");
    });
    connect(&m_audio, &AudioCapture::captured, this, [this](const QByteArray &pcm, int seconds) {
        if (m_mode == Mode::Verification && !m_pronunciationPlaying) {
            emit verificationSample(pcm);
        } else if (m_mode == Mode::Monitoring) {
            emit microphoneAvailabilityChanged(true);
            emit monitoringSample(pcm, seconds);
        }
    });
    connect(&m_audio, &AudioCapture::unavailable, this, [this](const QString &message) {
        if (m_mode == Mode::Verification) {
            emit verificationAudioStatus(message);
        } else if (m_mode == Mode::Monitoring) {
            emit microphoneAvailabilityChanged(false);
            emit analysisStatusChanged(message);
        }
    });
}

void ExamAudioSession::beginVerification() {
    stopMonitoring();
    m_mode = Mode::Verification;
    emit verificationAudioStatus("Microphone: waiting for a server challenge");
}

void ExamAudioSession::endVerification() {
    if (m_mode == Mode::Verification) {
        m_mode = Mode::Idle;
        m_audio.stop();
    }
    m_pronunciation.stop();
    m_syllables.clear();
    emit syllablesChanged(m_syllables);
}

void ExamAudioSession::setChallenge(const QString &task) {
    if (task == "lobby") { endVerification(); return; }
    if (m_mode != Mode::Verification) return;
    m_pronunciation.stop();
    m_syllables = task.startsWith("say_phrase:") ? task.mid(11) : QString();
    emit syllablesChanged(m_syllables);
    if (!m_pronunciationPlaying && !m_audio.isActive()) m_audio.start(0, 1);
}

void ExamAudioSession::playPronunciation() {
    if (m_mode == Mode::Verification) m_pronunciation.play(m_syllables);
}

void ExamAudioSession::startMonitoring(int elapsedSeconds) {
    if (m_mode == Mode::Verification) endVerification();
    m_mode = Mode::Monitoring;
    m_audio.start(elapsedSeconds);
}

void ExamAudioSession::stopMonitoring() {
    if (m_mode != Mode::Monitoring) return;
    m_mode = Mode::Idle;
    m_audio.stop();
}
