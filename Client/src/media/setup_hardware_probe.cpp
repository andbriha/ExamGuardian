#include "setup_hardware_probe.h"
#include <QGuiApplication>
#include <QMediaDevices>
#include <QScreen>
#include <QPixmap>
#include <cmath>

static bool readableScreen() {
    auto *screen = QGuiApplication::primaryScreen();
    if (!screen) return false;
    const auto image = screen->grabWindow(0).toImage().scaled(64, 36, Qt::IgnoreAspectRatio, Qt::SmoothTransformation);
    if (image.isNull()) return false;
    int lit = 0;
    for (int y = 0; y < image.height(); ++y)
        for (int x = 0; x < image.width(); ++x)
            if (qGray(image.pixel(x, y)) > 8) ++lit;
    return lit > 20;
}

void SetupHardwareProbe::stop() {
    if (m_source) {
        m_source->stop();
        m_source.reset();
    }
}

void SetupHardwareProbe::processChunk(double rms, double peak, int durationMs) {
    m_rms = rms;
    m_peak = peak;
    const int chunkMs = qMax(1, durationMs);
    m_elapsedMs += chunkMs;
    if (m_elapsedMs <= 300) {
        emit changed();
        return;
    }
    if (!m_hasNoiseFloor) {
        m_noiseFloorRms = rms;
        m_hasNoiseFloor = true;
    } else if (rms <= m_noiseFloorRms * 1.6) {
        m_noiseFloorRms = m_noiseFloorRms * 0.85 + rms * 0.15;
    } else {
        m_noiseFloorRms = m_noiseFloorRms * 0.98 + rms * 0.02;
    }
    const bool active = peak >= 0.035 && rms >= qMax(0.015, m_noiseFloorRms * 2.2);
    m_speechMs = active ? m_speechMs + qMin(chunkMs, m_elapsedMs - 300) : 0;
    if (m_speechMs >= 120) {
        m_signal = true;
    }
    emit changed();
}

void SetupHardwareProbe::start(bool checkScreen, bool checkMicrophone) {
    stop();
    m_screen = !checkScreen || readableScreen();
    m_error = m_signal = false;
    m_rms = m_peak = 0;
    m_elapsedMs = 0;
    m_noiseFloorRms = 0.0;
    m_hasNoiseFloor = false;
    m_speechMs = 0;
    if (!checkMicrophone) { emit changed(); return; }
    const auto device = QMediaDevices::defaultAudioInput();
    QAudioFormat format;
    format.setSampleRate(16000);
    format.setChannelCount(1);
    format.setSampleFormat(QAudioFormat::Int16);
    if (!device.isFormatSupported(format)) format = device.preferredFormat();
    if (device.isNull() || !format.isValid()) {
        m_error = true;
        emit changed();
        return;
    }
    m_source = std::make_unique<QAudioSource>(device, format);
    connect(m_source.get(), &QAudioSource::stateChanged, this, [this](QtAudio::State state) {
        if (state == QtAudio::StoppedState && m_source->error() != QtAudio::NoError) {
            m_error = true;
            emit changed();
        }
    });
    auto *stream = m_source->start();
    m_error = !stream;
    emit changed();
    if (!stream) return;
    connect(stream, &QIODevice::readyRead, this, [this, stream, format] {
        const auto data = stream->readAll();
        const auto size = format.bytesPerSample();
        const auto count = data.size() / size;
        if (!count) return;
        double sum = 0, peak = 0;
        for (qsizetype i = 0; i < count; ++i) {
            const double sample = format.normalizedSampleValue(data.constData() + i * size);
            sum += sample * sample;
            peak = qMax(peak, std::abs(sample));
        }
        const double rms = std::sqrt(sum / count);
        const int sampleRate = qMax(1, format.sampleRate() * format.channelCount());
        const int durationMs = qMax(1, int((count * 1000LL) / sampleRate));
        processChunk(rms, peak, durationMs);
    });
}
