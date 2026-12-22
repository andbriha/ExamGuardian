#include "vm_windows.h"

#include <QByteArray>
#ifdef Q_OS_WIN
#include <windows.h>
#include <setupapi.h>

#include <vector>

namespace {
bool runningService(SC_HANDLE manager, const wchar_t *name) {
    SC_HANDLE service = OpenServiceW(manager, name, SERVICE_QUERY_STATUS);
    if (!service) return false;
    SERVICE_STATUS_PROCESS status{};
    DWORD needed = 0;
    const bool running = QueryServiceStatusEx(service, SC_STATUS_PROCESS_INFO,
        reinterpret_cast<BYTE *>(&status), sizeof(status), &needed) && status.dwCurrentState == SERVICE_RUNNING;
    CloseServiceHandle(service);
    return running;
}
}
#endif

WindowsVmEvidence collectWindowsVmEvidence() {
    WindowsVmEvidence result;
#ifdef Q_OS_WIN
    // Read firmware directly as well as registry mirrors. Never log SMBIOS IDs.
    constexpr DWORD rawSmbios = 0x52534D42; // 'RSMB'
    const UINT size = GetSystemFirmwareTable(rawSmbios, 0, nullptr, 0);
    if (size > 8 && size <= 1024 * 1024) {
        QByteArray data(size, '\0');
        if (GetSystemFirmwareTable(rawSmbios, 0, data.data(), size) == size) {
            data = data.toLower();
            for (const auto *vendor : {"vmware", "virtualbox", "innotek", "qemu", "bochs", "parallels", "virtual machine", "xen"}) {
                if (data.contains(vendor)) {
                    result.firmware = true;
                    result.details << QString("[SMBIOS guest marker: %1]").arg(vendor);
                    break;
                }
            }
        } else result.details << "[SMBIOS probe unavailable]";
    } else result.details << "[SMBIOS probe unavailable]";

    // Enumerate present hardware IDs, rather than display names or stale devices.
    HDEVINFO devices = SetupDiGetClassDevsW(nullptr, nullptr, nullptr, DIGCF_ALLCLASSES | DIGCF_PRESENT);
    if (devices != INVALID_HANDLE_VALUE) {
        SP_DEVINFO_DATA device{}; device.cbSize = sizeof(device);
        for (DWORD index = 0; SetupDiEnumDeviceInfo(devices, index, &device); ++index) {
            DWORD bytes = 0, type = 0;
            SetupDiGetDeviceRegistryPropertyW(devices, &device, SPDRP_HARDWAREID, &type, nullptr, 0, &bytes);
            if (!bytes || bytes > 65536) continue;
            std::vector<wchar_t> buffer(bytes / sizeof(wchar_t) + 2, L'\0');
            if (!SetupDiGetDeviceRegistryPropertyW(devices, &device, SPDRP_HARDWAREID, &type,
                    reinterpret_cast<BYTE *>(buffer.data()), bytes, nullptr) || type != REG_MULTI_SZ) continue;
            const QString ids = QString::fromWCharArray(buffer.data(), bytes / sizeof(wchar_t)).toUpper();
            for (const auto *vendor : {"PCI\\VEN_15AD&", "PCI\\VEN_80EE&", "PCI\\VEN_1AF4&", "PCI\\VEN_5853&", "PCI\\VEN_1AB8&"}) {
                if (ids.contains(QLatin1String(vendor))) {
                    result.devices = true;
                    const auto detail = QString("[Present guest PCI vendor: %1]").arg(vendor);
                    if (!result.details.contains(detail)) result.details << detail;
                }
            }
        }
        SetupDiDestroyDeviceInfoList(devices);
    } else result.details << "[Hardware enumeration unavailable]";

    SC_HANDLE manager = OpenSCManagerW(nullptr, nullptr, SC_MANAGER_CONNECT);
    if (manager) {
        for (const auto *name : {L"VBoxGuest", L"VBoxSF", L"vmmouse", L"vmhgfs", L"xenevtchn", L"xenbus"}) {
            if (runningService(manager, name)) {
                result.drivers = true;
                result.details << QString("[Running guest driver: %1]").arg(QString::fromWCharArray(name));
            }
        }
        for (const auto *name : {L"VBoxService", L"VMTools", L"qemu-ga", L"xensvc", L"prl_tools"}) {
            if (runningService(manager, name)) {
                result.services = true;
                result.details << QString("[Running guest service: %1]").arg(QString::fromWCharArray(name));
            }
        }
        CloseServiceHandle(manager);
    }
#endif
    return result;
}
