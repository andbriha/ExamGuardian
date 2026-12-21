#pragma once
#include <QImage>
#include <QVariantList>

// Called only on the dedicated single-thread gaze pool.
namespace MobileGaze {
QVariantList predict(const QImage &face);
QString lighting(const QImage &frame);
}
