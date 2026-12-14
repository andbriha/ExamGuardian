#pragma once
#include <QImage>

namespace FrameEncoder {
QByteArray verification(const QImage &image);
QByteArray continuous(const QImage &image);
}
