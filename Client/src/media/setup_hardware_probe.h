#pragma once
#include <QAudioSource>
#include <QObject>
#include <memory>

class SetupHardwareProbe final : public QObject {
    Q_OBJECT
    Q_PROPERTY(bool microphoneReady READ microphoneReady NOTIFY changed)
    Q_PROPERTY(bool screenReady READ screenReady NOTIFY changed)
    Q_PROPERTY(bool microphoneError READ microphoneError NOTIFY changed)
    Q_PROPERTY(double rmsLevel READ rmsLevel NOTIFY changed)
    Q_PROPERTY(double peakLevel READ peakLevel NOTIFY changed)
public:
    bool microphoneReady() const { return m_signal && !m_error; }
    bool microphoneError() const { return m_error; }
    bool screenReady() const { return m_screen; }
    double rmsLevel() const { return m_rms; }
    double peakLevel() const { return m_peak; }
    Q_INVOKABLE void start(bool checkScreen, bool checkMicrophone = true);
    Q_INVOKABLE void stop();
    void processChunk(double rms, double peak, int durationMs);
signals:
    void changed();
private:
    std::unique_ptr<QAudioSource> m_source;
    bool m_screen = false, m_signal = false, m_error = false;
    double m_rms = 0, m_peak = 0;
    int m_elapsedMs = 0;
    double m_noiseFloorRms = 0.0;
    bool m_hasNoiseFloor = false;
    int m_speechMs = 0;
};
