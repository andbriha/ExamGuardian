#pragma once
#include <QImage>
#include <QVariantMap>

namespace DeskAnalysis {
// -1 means unavailable, 0 means no confident detection.
int countPalms(const QImage &image);
QVariantMap analyze(const QImage &image, bool checkHands);
bool sameView(const QImage &face, const QImage &desk);
}
