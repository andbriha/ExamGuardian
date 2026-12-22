#include <QtTest>
#include "vm_policy.h"
#include "virtualization_runtime.h"
#include "../src/core/camera_policy.h"

class VmPolicyTest : public QObject {
    Q_OBJECT
private slots:
    void physicalHostsAreNotGuests() {
        VmEvidence e;
        QVERIFY(!guestDetected(e));
        e.hypervisor = e.microsoftHypervisor = true;
        QVERIFY(!guestDetected(e));
        e.microsoftHypervisor = false;
        QVERIFY(!guestDetected(e));
        e.knownGuestHypervisor = true;
        QVERIFY(guestDetected(e));
    }
    void guestSignalsAreCorroborated() {
        VmEvidence e;
        e.firmware = true;
        QVERIFY(!guestDetected(e));
        e.devices = true;
        QVERIFY(guestDetected(e));
        e.firmware = false;
        e.hypervisor = e.microsoftHypervisor = true;
        QVERIFY(guestDetected(e));
        e.hypervisor = e.devices = false;
        e.runningGuestService = true;
        QVERIFY(!guestDetected(e));
        e.runningGuestDrivers = true;
        QVERIFY(guestDetected(e));
    }
    void consolesAndBackgroundServicesAreNotVmWorkers() {
        for (const auto *name : {"VMware.exe","VirtualBox.exe","Docker Desktop.exe","vmcompute.exe","vmms",
                                 "wslservice","vboxsvc","vmwarehostd","containerd","my-qemu-system-test"})
            QVERIFY(!isVirtualizationRuntimeProcess(name));
        for (const auto *name : {"vmware-vmx.exe","VirtualBoxVM.exe","VBoxHeadless","qemu-system-x86_64"})
            QVERIFY(isVirtualizationRuntimeProcess(name));
    }
    void cameraNamesUseWords() {
        QVERIFY(!isRestrictedCamera("Jobs USB Webcam"));
        QVERIFY(!isRestrictedCamera("CamOne Plus"));
        QVERIFY(isRestrictedCamera("OBS Virtual Camera"));
        QVERIFY(isRestrictedCamera("Iriun Webcam"));
    }
};
QTEST_GUILESS_MAIN(VmPolicyTest)
#include "vm_policy_test.moc"
