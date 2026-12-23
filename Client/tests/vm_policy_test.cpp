#include <QtTest>
#include "vm_policy.h"
#include "smbios_parser.h"
#include "virtualization_runtime.h"
#include "../src/core/camera_policy.h"

namespace {
QByteArray makeSmbiosStruct(uint8_t type, const QByteArray &formattedPayload, const QStringList &strings) {
    QByteArray out;
    out.append(static_cast<char>(type));
    out.append(static_cast<char>(4 + formattedPayload.size()));
    out.append('\0'); // handle lo
    out.append('\0'); // handle hi
    out.append(formattedPayload);
    if (strings.isEmpty()) {
        out.append('\0');
        out.append('\0');
    } else {
        for (const QString &s : strings) {
            out.append(s.toLatin1());
            out.append('\0');
        }
        out.append('\0');
    }
    return out;
}

QByteArray wrapRawSmbios(const QByteArray &tables) {
    QByteArray raw;
    raw.append('\0'); // Used20CallingMethod
    raw.append(static_cast<char>(3)); // SMBIOSMajorVersion
    raw.append('\0'); // SMBIOSMinorVersion
    raw.append('\0'); // DmiRevision
    const uint32_t len = static_cast<uint32_t>(tables.size());
    raw.append(static_cast<char>(len & 0xFF));
    raw.append(static_cast<char>((len >> 8) & 0xFF));
    raw.append(static_cast<char>((len >> 16) & 0xFF));
    raw.append(static_cast<char>((len >> 24) & 0xFF));
    raw.append(tables);
    return raw;
}
}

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
    void smbiosIgnoresSerialNumbersAndMatchesVendorFields() {
        const QByteArray endTable = makeSmbiosStruct(127, {}, {});

        // 1. Physical PC with "xen" and "vmware" in serial numbers only
        QByteArray physicalTables;
        QByteArray type1Serial(4, '\0');
        type1Serial[0] = 1; // Manufacturer
        type1Serial[1] = 2; // Product
        type1Serial[2] = 3; // Version
        type1Serial[3] = 4; // Serial Number (must be skipped)
        physicalTables.append(makeSmbiosStruct(1, type1Serial, {"Dell Inc.", "Latitude 5540", "1.0", "ABXEN12345"}));

        QByteArray type2Serial(5, '\0');
        type2Serial[0] = 1; // Manufacturer
        type2Serial[1] = 2; // Product
        type2Serial[2] = 3; // Version
        type2Serial[3] = 4; // Serial Number (must be skipped)
        type2Serial[4] = 5; // Asset Tag (must be skipped)
        physicalTables.append(makeSmbiosStruct(2, type2Serial, {"Dell Inc.", "0ABCD", "A00", "VMWARE-SN", "QEMU-ASSET"}));
        physicalTables.append(endTable);
        QVERIFY(detectSmbiosGuestVendor(wrapRawSmbios(physicalTables)).isEmpty());

        // 2. Word boundary: "Nexen Corp" must not match "xen"
        QByteArray nexenPayload(3, '\0');
        nexenPayload[0] = 1;
        QByteArray nexen = makeSmbiosStruct(1, nexenPayload, {"Nexen Corp"});
        nexen.append(endTable);
        QVERIFY(detectSmbiosGuestVendor(wrapRawSmbios(nexen)).isEmpty());

        // 3. Exact "Xen" in Type 1 Manufacturer matches
        QByteArray xen = makeSmbiosStruct(1, nexenPayload, {"Xen"});
        xen.append(endTable);
        QCOMPARE(detectSmbiosGuestVendor(wrapRawSmbios(xen)), QStringLiteral("xen"));

        // 4. "VMware, Inc." in Type 1 Manufacturer matches
        QByteArray vmware = makeSmbiosStruct(1, nexenPayload, {"VMware, Inc."});
        vmware.append(endTable);
        QCOMPARE(detectSmbiosGuestVendor(wrapRawSmbios(vmware)), QStringLiteral("vmware"));

        // 5. Empty string-set on Type 0 followed by Type 2 Product "VirtualBox"
        QByteArray type0Empty(2, '\0');
        QByteArray type2Product(3, '\0');
        type2Product[1] = 1; // Product
        QByteArray vboxTables = makeSmbiosStruct(0, type0Empty, {});
        vboxTables.append(makeSmbiosStruct(2, type2Product, {"VirtualBox"}));
        vboxTables.append(endTable);
        QCOMPARE(detectSmbiosGuestVendor(wrapRawSmbios(vboxTables)), QStringLiteral("virtualbox"));

        // 6. Type 3 Manufacturer "Parallels Software" matches
        QByteArray type3Payload(3, '\0');
        type3Payload[0] = 1; // Manufacturer
        type3Payload[1] = 3; // Chassis type byte (not a string index)
        QByteArray parallels = makeSmbiosStruct(3, type3Payload, {"Parallels Software"});
        parallels.append(endTable);
        QCOMPARE(detectSmbiosGuestVendor(wrapRawSmbios(parallels)), QStringLiteral("parallels"));

        // 7. Malformed / truncated buffers fail safely without crashing
        QVERIFY(detectSmbiosGuestVendor(QByteArray()).isEmpty());
        QVERIFY(detectSmbiosGuestVendor(QByteArray(4, '\0')).isEmpty());
        QByteArray badLen = wrapRawSmbios(QByteArray::fromHex("010200000000"));
        QVERIFY(detectSmbiosGuestVendor(badLen).isEmpty());
        QByteArray unterminated = wrapRawSmbios(QByteArray::fromHex("0105000001") + QByteArray("VMware"));
        QVERIFY(detectSmbiosGuestVendor(unterminated).isEmpty());
    }
    void spoofedProcessesDoNotBlockAdmission() {
        EnvironmentAdmissionInput clean;
        const auto cleanDecision = evaluateEnvironmentAdmission(clean);
        QVERIFY(!cleanDecision.blocked);
        QVERIFY(!cleanDecision.paused);
        QVERIFY(!cleanDecision.advisoryOnly);

        EnvironmentAdmissionInput spoofOnly;
        spoofOnly.hasSpoofedProcesses = true;
        const auto spoofDecision = evaluateEnvironmentAdmission(spoofOnly);
        QVERIFY(!spoofDecision.blocked);
        QVERIFY(!spoofDecision.paused);
        QVERIFY(spoofDecision.advisoryOnly);

        // Other violations still block admission
        for (auto setter : {
            &EnvironmentAdmissionInput::hasRestrictedApps,
            &EnvironmentAdmissionInput::incomplete,
            &EnvironmentAdmissionInput::remoteSession,
            &EnvironmentAdmissionInput::multipleDisplays,
            &EnvironmentAdmissionInput::vmDetected,
            &EnvironmentAdmissionInput::activeRuntime,
            &EnvironmentAdmissionInput::restrictedCamera
        }) {
            EnvironmentAdmissionInput bad;
            bad.*setter = true;
            QVERIFY(evaluateEnvironmentAdmission(bad).blocked);
        }
    }
};
QTEST_GUILESS_MAIN(VmPolicyTest)
#include "vm_policy_test.moc"
