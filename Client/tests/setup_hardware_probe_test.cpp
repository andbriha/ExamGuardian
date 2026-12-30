#include "setup_hardware_probe.h"
#include <QtTest>

class SetupHardwareProbeTest : public QObject {
    Q_OBJECT
private slots:
    void steadyLoudInputDoesNotCountAsSpeech() {
        SetupHardwareProbe probe;
        for (int i = 0; i < 40; ++i)
            probe.processChunk(0.06, 0.15, 50);
        QVERIFY(!probe.microphoneReady());
    }

    void ignoresStartupClickAndSteadyFanNoiseButDetectsSpeech() {
        SetupHardwareProbe probe;
        QVERIFY(!probe.microphoneReady());

        // Driver startup click during initial 300ms warmup must be discarded.
        for (int i = 0; i < 4; ++i)
            probe.processChunk(0.20, 0.60, 50);
        QVERIFY(!probe.microphoneReady());

        // Steady laptop fan / jack hum for 1.5s must not latch microphoneReady.
        for (int i = 0; i < 30; ++i)
            probe.processChunk(0.012, 0.030, 50);
        QVERIFY(!probe.microphoneReady());

        // A single 50ms transient click after warmup must not latch microphoneReady.
        probe.processChunk(0.08, 0.20, 50);
        probe.processChunk(0.010, 0.020, 50);
        QVERIFY(!probe.microphoneReady());

        // Sustained speech modulation (>= 120ms) above noise floor latches ready.
        probe.processChunk(0.045, 0.12, 50);
        probe.processChunk(0.050, 0.14, 50);
        QVERIFY(!probe.microphoneReady());
        probe.processChunk(0.048, 0.13, 50);
        QVERIFY(probe.microphoneReady());
    }
};

QTEST_MAIN(SetupHardwareProbeTest)
#include "setup_hardware_probe_test.moc"
