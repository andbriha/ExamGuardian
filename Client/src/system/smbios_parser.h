#pragma once

#include <QByteArray>
#include <QString>
#include <QStringList>
#include <algorithm>
#include <cstdint>

inline bool matchesSmbiosToken(const QString &lower, const char *token, bool wordBoundary) {
    const QLatin1String needle(token);
    if (!wordBoundary) return lower.contains(needle);
    int from = 0;
    while (from <= lower.size() - needle.size()) {
        const int idx = lower.indexOf(needle, from);
        if (idx < 0) return false;
        const bool leftOk = (idx == 0) || !lower[idx - 1].isLetterOrNumber();
        const int after = idx + needle.size();
        const bool rightOk = (after >= lower.size()) || !lower[after].isLetterOrNumber();
        if (leftOk && rightOk) return true;
        from = idx + 1;
    }
    return false;
}

inline QString detectGuestFirmwareMarker(const QString &text) {
    const QString lower = text.trimmed().toLower();
    if (lower.isEmpty()) return {};
    for (const auto *token : {"vmware", "virtualbox", "innotek", "qemu", "bochs", "parallels", "virtual machine"}) {
        if (matchesSmbiosToken(lower, token, false)) return QString::fromLatin1(token);
    }
    for (const auto *token : {"xen", "kvm"}) {
        if (matchesSmbiosToken(lower, token, true)) return QString::fromLatin1(token);
    }
    return {};
}

// Parse RawSMBIOSData (8-byte header + SMBIOS structures) and inspect only
// vendor, product, and version fields on Types 0-3, skipping serial numbers,
// asset tags, and UUIDs.
inline QString detectSmbiosGuestVendor(const QByteArray &raw) {
    if (raw.size() <= 8 || raw.size() > 1024 * 1024) return {};
    const uint32_t tableLen =
        static_cast<uint32_t>(static_cast<uint8_t>(raw[4])) |
        (static_cast<uint32_t>(static_cast<uint8_t>(raw[5])) << 8) |
        (static_cast<uint32_t>(static_cast<uint8_t>(raw[6])) << 16) |
        (static_cast<uint32_t>(static_cast<uint8_t>(raw[7])) << 24);
    const int start = 8;
    const int available = raw.size() - start;
    const int end = start + static_cast<int>(std::min<uint32_t>(tableLen, static_cast<uint32_t>(available)));

    int pos = start;
    while (pos + 4 <= end) {
        const uint8_t type = static_cast<uint8_t>(raw[pos]);
        const uint8_t length = static_cast<uint8_t>(raw[pos + 1]);
        if (length < 4 || pos + length > end) break;

        QStringList strings;
        int cursor = pos + length;
        if (cursor + 1 >= end) break;
        if (raw[cursor] == '\0') {
            if (raw[cursor + 1] != '\0') break;
            cursor += 2;
        } else {
            bool terminated = false;
            while (cursor < end) {
                if (raw[cursor] == '\0') {
                    ++cursor;
                    terminated = true;
                    break;
                }
                const int nul = raw.indexOf('\0', cursor);
                if (nul < 0 || nul >= end) {
                    pos = end;
                    break;
                }
                strings << QString::fromLatin1(raw.constData() + cursor, nul - cursor);
                cursor = nul + 1;
            }
            if (!terminated) break;
        }

        auto stringAt = [&](int offset) -> QString {
            if (offset >= length) return {};
            const uint8_t idx = static_cast<uint8_t>(raw[pos + offset]);
            if (idx >= 1 && idx <= strings.size()) return strings[idx - 1];
            return {};
        };

        auto checkOffset = [&](int offset) -> QString {
            const QString field = stringAt(offset);
            if (field.isEmpty()) return {};
            return detectGuestFirmwareMarker(field);
        };

        QString match;
        if (type == 0) {
            // BIOS Information: Vendor (4), BIOS Version (5)
            for (const int offset : {4, 5}) {
                match = checkOffset(offset);
                if (!match.isEmpty()) return match;
            }
        } else if (type == 1) {
            // System Information: Manufacturer (4), Product Name (5), Version (6); skip Serial (7)
            for (const int offset : {4, 5, 6}) {
                match = checkOffset(offset);
                if (!match.isEmpty()) return match;
            }
        } else if (type == 2) {
            // Baseboard Information: Manufacturer (4), Product (5), Version (6); skip Serial (7), Asset Tag (8)
            for (const int offset : {4, 5, 6}) {
                match = checkOffset(offset);
                if (!match.isEmpty()) return match;
            }
        } else if (type == 3) {
            // System Enclosure: Manufacturer (4), Version (6); skip Type (5), Serial (7), Asset Tag (8)
            for (const int offset : {4, 6}) {
                match = checkOffset(offset);
                if (!match.isEmpty()) return match;
            }
        } else if (type == 127) {
            break;
        }

        pos = cursor;
    }
    return {};
}
