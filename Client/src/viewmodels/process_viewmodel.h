#pragma once
#include <QFutureWatcher>
#include <QElapsedTimer>
#include <QObject>
#include <QTimer>
#include <memory>
#include "process_scanner.h"

struct EnvironmentScan {
    ProcessReport processes;
    bool guest = false;
};

class ProcessViewModel : public QObject {
    Q_OBJECT
    Q_PROPERTY(bool scanning READ scanning NOTIFY scanningChanged)
    Q_PROPERTY(bool isEnvironmentSafe READ isEnvironmentSafe NOTIFY scanCompleted)
    Q_PROPERTY(QStringList suspiciousApps READ suspiciousApps NOTIFY scanCompleted)
    Q_PROPERTY(QStringList spoofedProcesses READ spoofedProcesses NOTIFY scanCompleted)
    Q_PROPERTY(bool isVmDetected READ isVmDetected NOTIFY scanCompleted)
    Q_PROPERTY(bool activeRuntime READ activeRuntime NOTIFY scanCompleted)
    Q_PROPERTY(bool remoteSession READ remoteSession NOTIFY scanCompleted)
    Q_PROPERTY(bool incomplete READ incomplete NOTIFY scanCompleted)
    Q_PROPERTY(QStringList virtualCameras READ virtualCameras NOTIFY scanCompleted)
    Q_PROPERTY(bool multipleMonitors READ multipleMonitors NOTIFY scanCompleted)
    Q_PROPERTY(QString pauseReason READ pauseReason NOTIFY scanCompleted)
    Q_PROPERTY(QString advice READ advice NOTIFY scanCompleted)
    Q_PROPERTY(QStringList teacherOverrides READ teacherOverrides NOTIFY teacherOverridesChanged)

public:
    explicit ProcessViewModel(QObject *parent = nullptr);
    Q_INVOKABLE void runFullScan();
    Q_INVOKABLE void poll();
    Q_INVOKABLE void setCameraChecks(bool enabled, const QString &deskDeviceId) {
        cameraChecks = enabled;
        deskId = enabled ? deskDeviceId : QString();
    }
    Q_INVOKABLE void setTeacherOverrides(const QStringList &overrides);
    bool scanning() const { return busy; }
    bool isEnvironmentSafe() const { return safe; }
    QStringList suspiciousApps() const { return result.processes.restricted; }
    QStringList spoofedProcesses() const { return result.processes.mismatches; }
    bool isVmDetected() const { return result.guest; }
    bool activeRuntime() const { return result.processes.runtime; }
    bool remoteSession() const { return result.processes.remote; }
    bool incomplete() const { return !result.processes.complete; }
    QStringList virtualCameras() const { return cameras; }
    bool multipleMonitors() const { return displays; }
    Q_INVOKABLE void watchDisplays(bool enabled) { m_watchDisplays = enabled; }
    QString pauseReason() const { return pause; }
    QString advice() const { return warning; }
    QStringList teacherOverrides() const { return m_teacherOverrides; }

signals:
    void scanCompleted();
    void scanningChanged();
    void teacherOverridesChanged();

private:
    void start(bool full);
    void apply();
    std::shared_ptr<ProcessScanner> scanner = std::make_shared<ProcessScanner>();
    QFutureWatcher<EnvironmentScan> watcher;
    QElapsedTimer hardwareAge;
    EnvironmentScan result;
    bool cameraChecks = true;
    QStringList cameras;
    QStringList m_teacherOverrides;
    bool m_watchDisplays = false;
    QString deskId, pause, warning;
    bool safe = false;
    bool busy = false;
    bool refreshRequested = false;
    bool displays = false;
};
