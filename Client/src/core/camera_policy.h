#pragma once
#include <QString>
#include <QRegularExpression>

inline bool isRestrictedCamera(const QString &name) {
    static const QRegularExpression known(
        R"(\b(virtual|obs|manycam|splitcam|snap camera|xsplit|droidcam|iriun|epoccam|camo|vcam)\b)",
        QRegularExpression::CaseInsensitiveOption);
    return known.match(name).hasMatch();
}
