#include "process_scanner.h"
#include "virtualization_runtime.h"
#include <QDateTime>
#include <QDir>
#include <QFileInfo>
#include <QFile>
#include <algorithm>

#ifdef Q_OS_WIN
#include <windows.h>
#include <tlhelp32.h>
#include <winver.h>
#include <wintrust.h>
#include <softpub.h>
#include <wtsapi32.h>

namespace {
bool checkRemoteSession(ProcessReport &report) {
    LPWSTR data = nullptr;
    DWORD bytes = 0;
    const bool ok = WTSQuerySessionInformationW(WTS_CURRENT_SERVER_HANDLE, WTS_CURRENT_SESSION,
        WTSClientProtocolType, &data, &bytes) && data && bytes >= sizeof(USHORT);
    if (ok) report.remote = *reinterpret_cast<const USHORT *>(data) == 2;
    if (data) WTSFreeMemory(data);
    return ok;
}

// No UI or network retrieval. An unavailable trust chain is not a violation.
bool trustedSignature(const QString &path) {
    const auto fileName = path.toStdWString();
    WINTRUST_FILE_INFO file{};
    file.cbStruct = sizeof(file);
    file.pcwszFilePath = fileName.c_str();
    WINTRUST_DATA data{};
    data.cbStruct = sizeof(data);
    data.dwUIChoice = WTD_UI_NONE;
    data.fdwRevocationChecks = WTD_REVOKE_NONE;
    data.dwUnionChoice = WTD_CHOICE_FILE;
    data.pFile = &file;
    data.dwStateAction = WTD_STATEACTION_VERIFY;
    data.dwProvFlags = WTD_CACHE_ONLY_URL_RETRIEVAL | WTD_REVOCATION_CHECK_NONE;
    GUID policy = WINTRUST_ACTION_GENERIC_VERIFY_V2;
    const LONG result = WinVerifyTrust(nullptr, &policy, &data);
    data.dwStateAction = WTD_STATEACTION_CLOSE;
    WinVerifyTrust(nullptr, &policy, &data);
    return result == ERROR_SUCCESS;
}

QStringList identityFields(const QString &filePath) {
    std::wstring wPath = filePath.toStdWString();
    DWORD handle = 0;
    DWORD size = GetFileVersionInfoSizeW(wPath.c_str(), &handle);
    if (!size || size > 1024 * 1024) return {};

    QByteArray buffer(size, 0);
    if (!GetFileVersionInfoW(wPath.c_str(), handle, size, buffer.data())) {
        return {};
    }

    struct LANGANDCODEPAGE {
        WORD wLanguage;
        WORD wCodePage;
    } *lpTranslate;

    UINT cbTranslate = 0;
    if (!VerQueryValueW(buffer.data(), L"\\VarFileInfo\\Translation", (LPVOID*)&lpTranslate, &cbTranslate) || cbTranslate < sizeof(LANGANDCODEPAGE)) {
        return {};
    }

    wchar_t subBlock[128];
    LPVOID lpBuffer = nullptr;
    UINT dwBytes = 0;
    QStringList fieldsFound;

    // Check fields: FileDescription, ProductName, OriginalFilename
    const wchar_t* fields[] = { L"FileDescription", L"ProductName", L"OriginalFilename" };
    for (const wchar_t* field : fields) {
        swprintf_s(subBlock, L"\\StringFileInfo\\%04x%04x\\%ls",
                   lpTranslate[0].wLanguage, lpTranslate[0].wCodePage, field);
        if (VerQueryValueW(buffer.data(), subBlock, &lpBuffer, &dwBytes) && dwBytes > 0) {
            fieldsFound << QString::fromWCharArray(static_cast<const wchar_t*>(lpBuffer), int(dwBytes)-1).trimmed().toLower();
        }
    }

    return fieldsFound;
}

bool unexpectedSystemPath(const QString &name, const QString &path) {
    static const QStringList critical = {"svchost.exe","csrss.exe","lsass.exe","services.exe",
        "winlogon.exe","smss.exe","taskhostw.exe","conhost.exe","dwm.exe","sihost.exe"};
    if (!critical.contains(name)) return false;
    static const QString windows = [] {
        wchar_t dir[MAX_PATH]{};
        const auto length = GetWindowsDirectoryW(dir, MAX_PATH);
        return length && length < MAX_PATH ? QDir::fromNativeSeparators(QString::fromWCharArray(dir)).toLower() : QString();
    }();
    if (windows.isEmpty()) return false;
    const auto parent = QFileInfo(path).absolutePath().toLower();
    return parent != windows + "/system32" && parent != windows + "/syswow64";
}

QString restrictedApp(const QString &name) {
    static const QStringList blocked = {
        // Messengers
        "telegram.exe", "discord.exe", "skype.exe", "viber.exe", "whatsapp.exe",
        "teams.exe", "ms-teams.exe", "slack.exe", "zoom.exe",
        // Remote control
        "teamviewer.exe", "anydesk.exe", "radmin.exe", "rustdesk.exe",
        "vncviewer.exe", "ammyy.exe", "parsec.exe", "sunloginclient.exe",
        // Screen recording
        "obs64.exe", "obs32.exe", "fraps.exe", "bandicam.exe", "camtasia.exe",
        // Analysis and cheating utilities
        "cheatengine.exe", "x64dbg.exe", "ida64.exe", "wireshark.exe",
        "httpdebugger.exe", "fiddler.exe", "charles.exe", "procexp.exe", "processhacker.exe"
    };

    return blocked.contains(name) ? name : QString();
}

void inspectFile(const QString &path, const QString &name, QString &restricted, bool &mismatch, bool &runtime) {
    const bool unexpected = unexpectedSystemPath(name, path);
    if (!unexpected && (!restricted.isEmpty() || runtime)) return;
    const auto fields = identityFields(path);
    static const QHash<QString,QString> products = {
        {"obs studio","obs64.exe"}, {"discord","discord.exe"}, {"telegram desktop","telegram.exe"},
        {"anydesk","anydesk.exe"}, {"teamviewer","teamviewer.exe"}, {"rustdesk","rustdesk.exe"}
    };
    QString match;
    bool vm = false;
    for (const auto &field : fields) {
        if (match.isEmpty()) match = products.value(field, restrictedApp(field));
        vm |= isVirtualizationRuntimeProcess(field);
    }
    if (unexpected || !match.isEmpty() || vm) {
        const bool trusted = trustedSignature(path);
        mismatch = unexpected && !trusted;
        // Unverified product strings alone do not establish application identity.
        if (trusted && !match.isEmpty()) restricted = match;
        if (trusted && vm) runtime = true;
    }
}
}
#endif

ProcessReport ProcessScanner::scan() {
    ProcessReport report;
#ifdef Q_OS_WIN
    const bool sessionKnown = checkRemoteSession(report);
    HANDLE snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snapshot == INVALID_HANDLE_VALUE) return report;
    QHash<QString, Entry> next;
    PROCESSENTRY32W pe{};
    pe.dwSize = sizeof(pe);
    if (Process32FirstW(snapshot, &pe)) {
        do {
            const auto name = QString::fromWCharArray(pe.szExeFile).toLower();
            QString app = restrictedApp(name);
            bool runtime = isVirtualizationRuntimeProcess(name);
            bool mismatch = false;
            // Protected system processes can be inaccessible even on a healthy PC.
            if (HANDLE handle = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, pe.th32ProcessID)) {
                wchar_t buffer[32768];
                DWORD length = 32768;
                const bool ok = QueryFullProcessImageNameW(handle, 0, buffer, &length);
                CloseHandle(handle);
                if (ok) {
                    const QString path = QString::fromWCharArray(buffer, int(length));
                    auto it = next.constFind(path);
                    if (it == next.cend()) {
                        const QFileInfo info(path);
                        const auto size = info.size();
                        const auto modified = info.lastModified().toMSecsSinceEpoch();
                        const auto previous = cache.constFind(path);
                        if (previous != cache.cend() && previous->size == size && previous->modified == modified) {
                            it = next.insert(path, *previous);
                        } else {
                            ++report.inspectedFiles;
                            inspectFile(path, name, app, mismatch, runtime);
                            it = next.insert(path, Entry{size, modified, app, mismatch, runtime});
                        }
                    }
                    app = it->restricted;
                    mismatch = it->mismatch;
                    runtime = it->runtime;
                }
            }
            if (mismatch) report.mismatches << name;
            if (!app.isEmpty()) report.restricted << app;
            report.runtime |= runtime;
        } while (Process32NextW(snapshot, &pe));
        report.complete = GetLastError() == ERROR_NO_MORE_FILES && sessionKnown;
    }
    CloseHandle(snapshot);
    cache.swap(next);
#elif defined(Q_OS_LINUX)
    static const QStringList blocked = {"discord","telegram-desktop","telegram","anydesk","teamviewer",
        "obs","obs-studio","rustdesk","zoom","slack","skype","vncviewer","wireshark"};
    for (const auto &pid : QDir("/proc").entryList(QDir::Dirs | QDir::NoDotAndDotDot)) {
        bool numeric = false;
        pid.toUInt(&numeric);
        if (!numeric) continue;
        QFile comm("/proc/" + pid + "/comm");
        if (!comm.open(QIODevice::ReadOnly)) continue;
        report.complete = true;
        const auto name = QString::fromUtf8(comm.readAll()).trimmed().toLower();
        const auto exe = QFileInfo(QFileInfo("/proc/" + pid + "/exe").symLinkTarget()).fileName().toLower();
        if (blocked.contains(name)) report.restricted << name;
        else if (blocked.contains(exe)) report.restricted << exe;
        report.runtime |= isVirtualizationRuntimeProcess(name) || isVirtualizationRuntimeProcess(exe);
    }
#endif
    report.restricted.removeDuplicates();
    report.mismatches.removeDuplicates();
    report.restricted.sort();
    return report;
}
