#include "environment_detector.h"
#include "vm_policy.h"
#include "vm_windows.h"

#include <QSettings>
#include <QFile>

#ifdef _WIN32
#include <windows.h>
#include <intrin.h>
#elif defined(Q_OS_LINUX) && (defined(__i386__) || defined(__x86_64__))
#include <cpuid.h>
#endif

bool EnvironmentDetector::checkRegistry() const {
#ifdef _WIN32
    // 1. Check BIOS and system manufacturers
    QSettings bios("HKEY_LOCAL_MACHINE\\HARDWARE\\DESCRIPTION\\System\\BIOS", QSettings::NativeFormat);
    QString vendor = bios.value("SystemManufacturer").toString().toLower();
    QString product = bios.value("SystemProductName").toString().toLower();
    QString biosVer = bios.value("BIOSVersion").toString().toLower();
    QString baseBoard = bios.value("BaseBoardProduct").toString().toLower();

    QString combined = vendor + " " + product + " " + biosVer + " " + baseBoard;

    QStringList badKeywords = {
        "vmware", "virtualbox", "innotek", "qemu", "kvm", "bochs",
        "parallels", "virtual machine", "xen"
    };

    for (const QString &kw : badKeywords) {
        if (combined.contains(kw)) {
            m_detectedVmInfo += QString("[BIOS String: %1] ").arg(kw);
            return true;
        }
    }

#elif defined(Q_OS_LINUX)
    QString combined;
    for (const auto &name : {"sys_vendor", "product_name", "board_vendor"}) {
        QFile file(QString("/sys/class/dmi/id/") + name);
        if (file.open(QIODevice::ReadOnly)) combined += QString::fromUtf8(file.readAll()).toLower();
    }
    for (const auto &keyword : {"vmware", "virtualbox", "qemu", "kvm", "virtual machine", "xen"}) {
        if (combined.contains(keyword)) { m_detectedVmInfo += QString("[DMI: %1] ").arg(keyword); return true; }
    }
#endif
    return false;
}

bool EnvironmentDetector::checkCPUID(QString &hypervisorVendor) const {
#ifdef _WIN32
    int cpuInfo[4] = {0};
    __cpuid(cpuInfo, 1);
    // ECX bit 31 indicates the presence of a hypervisor (Hypervisor Present Bit)
    bool hypervisorPresent = (cpuInfo[2] & (1u << 31)) != 0;

    if (hypervisorPresent) {
        // Get the hypervisor vendor name from leaf 0x40000000
        int hvInfo[4] = {0};
        __cpuid(hvInfo, 0x40000000);

        char vendorStr[13] = {0};
        memcpy(vendorStr + 0, &hvInfo[1], 4);
        memcpy(vendorStr + 4, &hvInfo[2], 4);
        memcpy(vendorStr + 8, &hvInfo[3], 4);

        hypervisorVendor = QString::fromLatin1(vendorStr).trimmed();
        m_detectedVmInfo += QString("[CPUID Hypervisor: %1] ").arg(hypervisorVendor);
        return true;
    }
#elif defined(Q_OS_LINUX) && (defined(__i386__) || defined(__x86_64__))
    unsigned int a, b, c, d;
    __cpuid(1, a, b, c, d);
    if (c & (1u << 31)) {
        __cpuid(0x40000000, a, b, c, d);
        char vendor[13] = {}; memcpy(vendor, &b, 4); memcpy(vendor+4, &c, 4); memcpy(vendor+8, &d, 4);
        hypervisorVendor = QString::fromLatin1(vendor).trimmed();
        m_detectedVmInfo += QString("[CPUID: %1] ").arg(hypervisorVendor); return true;
    }
#endif
    return false;
}

bool EnvironmentDetector::isVirtualMachine() const {
    m_detectedVmInfo.clear();
    VmEvidence evidence;
    QString vendor;
    evidence.hypervisor = checkCPUID(vendor);
    evidence.microsoftHypervisor = vendor == "Microsoft Hv";
    evidence.knownGuestHypervisor = evidence.hypervisor &&
        (vendor.contains("VMware", Qt::CaseInsensitive) || vendor.contains("VBox", Qt::CaseInsensitive) ||
         vendor.contains("KVM", Qt::CaseInsensitive) || vendor.contains("Xen", Qt::CaseInsensitive) ||
         vendor.contains("prl", Qt::CaseInsensitive) || vendor.contains("TCG", Qt::CaseInsensitive));
    const auto native = collectWindowsVmEvidence();
    evidence.firmware = checkRegistry() || native.firmware;
    evidence.devices = native.devices;
    evidence.runningGuestDrivers = native.drivers;
    evidence.runningGuestService = native.services;
    m_detectedVmInfo += native.details.join(' ');
    if (guestDetected(evidence)) return true;
    if (evidence.microsoftHypervisor)
        m_detectedVmInfo = "Windows hypervisor present without corroborating guest evidence.";
    return false;
}
