#include "frame_encoder.h"
#include <QBuffer>

static QByteArray jpeg(const QImage &image, int quality) {
    QByteArray bytes;
    QBuffer buffer(&bytes);
    if (!buffer.open(QIODevice::WriteOnly) || !image.save(&buffer, "JPG", quality)) return {};
    return bytes;
}

QByteArray FrameEncoder::verification(const QImage &image) {
    const auto upload = image.width() > 960 || image.height() > 960
        ? image.scaled(960, 960, Qt::KeepAspectRatio, Qt::SmoothTransformation) : image;
    return jpeg(upload, 85);
}

QByteArray FrameEncoder::continuous(const QImage &image) {
    const auto upload = image.width() > 960 || image.height() > 960
        ? image.scaled(960, 960, Qt::KeepAspectRatio, Qt::SmoothTransformation) : image;
    return jpeg(upload, 85);
}
