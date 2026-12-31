#include "process_viewmodel.h"
#include "environment_detector.h"
#include "vm_policy.h"
#include "../core/camera_policy.h"
#ifdef EXAMGUARDIAN_DEVELOPMENT
#include "development_viewmodel.h"
#endif
#include <QCameraDevice>
#include <QGuiApplication>
#include <QMediaDevices>
#include <QScreen>
#include <QtConcurrent/QtConcurrentRun>

ProcessViewModel::ProcessViewModel(QObject *parent) : QObject(parent) {
    connect(&watcher, &QFutureWatcher<EnvironmentScan>::finished, this, [this] {
        result = watcher.result();
        if (refreshRequested) {
            refreshRequested = false;
            start(true);
            return;
        }
        busy = false;
        apply();
        emit scanningChanged();
    });
    // Let a display mode change settle before treating it as another screen.
    auto *settled = new QTimer(this);
    settled->setSingleShot(true);
    settled->setInterval(900);
    connect(qGuiApp, &QGuiApplication::screenAdded, this, [settled] { settled->start(); });
    connect(qGuiApp, &QGuiApplication::screenRemoved, this, [settled] { settled->start(); });
    connect(settled, &QTimer::timeout, this, [this] { if (m_watchDisplays) poll(); });
}

void ProcessViewModel::runFullScan() {
    if (busy) refreshRequested = true;
    else start(true);
}

void ProcessViewModel::poll() {
    if (!busy) start(!hardwareAge.isValid() || hardwareAge.hasExpired(60000));
}

void ProcessViewModel::setTeacherOverrides(const QStringList &overrides) {
    QStringList normalized;
    for (const auto &raw : overrides) {
        const auto value = raw.trimmed().toLower();
        if (value == "vm" || value == "displays" || value == "camera" || value == "programs")
            normalized.append(value);
    }
    normalized.sort();
    normalized.removeDuplicates();
    if (m_teacherOverrides == normalized)
        return;
    m_teacherOverrides = normalized;
    emit teacherOverridesChanged();
    if (!busy && hardwareAge.isValid())
        apply();
}

void ProcessViewModel::start(bool full) {
    if (!busy) {
        busy = true;
        emit scanningChanged();
    }
    if (full) hardwareAge.start();
    // No QObject owned by the UI is captured. At most one job touches the cache.
    watcher.setFuture(QtConcurrent::run([worker = scanner, full, guest = result.guest] {
        EnvironmentScan scan;
        scan.guest = full ? EnvironmentDetector().isVirtualMachine() : guest;
        scan.processes = worker->scan();
        return scan;
    }));
}

void ProcessViewModel::apply() {
    displays = QGuiApplication::screens().size() > 1;
    cameras.clear();
    if (cameraChecks && isRestrictedCamera(QMediaDevices::defaultVideoInput().description()))
        cameras << tr("Face camera");
    if (!deskId.isEmpty()) {
        for (const auto &device : QMediaDevices::videoInputs())
            if (QString::fromUtf8(device.id()) == deskId && isRestrictedCamera(device.description()))
                cameras << tr("Desk camera");
    }
    bool checkPrograms = !m_teacherOverrides.contains("programs");
    bool checkVm = !m_teacherOverrides.contains("vm");
    bool checkCamera = cameraChecks && !m_teacherOverrides.contains("camera");
    bool checkDisplays = !m_teacherOverrides.contains("displays");
#ifdef EXAMGUARDIAN_DEVELOPMENT
    if (auto *dev = DevelopmentViewModel::current) {
        checkPrograms = checkPrograms && !dev->bypass("processGate");
        checkVm = checkVm && !dev->bypass("vmGate");
        checkCamera = checkCamera && !dev->bypass("virtualDeviceGate");
        checkDisplays = checkDisplays && !dev->bypass("displayGate");
    }
#endif
    pause.clear();
    warning.clear();
    if (checkPrograms && remoteSession()) pause = tr("Return to the local computer to continue.");
    else if (checkDisplays && displays) pause = tr("Disconnect the additional display to continue.");
    else if (checkVm && isVmDetected()) pause = tr("Virtual machine detected. Contact your teacher.");
    else if (checkVm && activeRuntime()) pause = tr("Stop the running virtual machine to continue.");
    else if (checkCamera && !cameras.isEmpty()) pause = tr("Reconnect a physical camera to continue.");
    if (checkPrograms) {
        if (incomplete()) warning = tr("System check incomplete. Retrying automatically.");
        else if (!suspiciousApps().isEmpty()) warning = tr("Close restricted apps: %1").arg(suspiciousApps().join(", "));
        else if (!spoofedProcesses().isEmpty()) warning = tr("A system program could not be verified. You may continue; this note may be reviewed by your teacher.");
    }
    const auto decision = evaluateEnvironmentAdmission({
        checkPrograms, checkVm, checkCamera, checkDisplays,
        remoteSession(), displays, isVmDetected(), activeRuntime(),
        !cameras.isEmpty(), incomplete(), !suspiciousApps().isEmpty(), !spoofedProcesses().isEmpty()
    });
    safe = !decision.blocked;
    emit scanCompleted();
}
