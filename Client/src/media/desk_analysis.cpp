#include "desk_analysis.h"
#include <QLineF>
#include <array>
#include <cmath>
#include <vector>

namespace {
using Corners = std::array<QPoint, 4>;

bool insideFrame(const QPoint &p, int w, int h) {
    return p.x() > 2 && p.y() > 2 && p.x() < w-3 && p.y() < h-3;
}

// Verify a bright quadrilateral by sampling across all four candidate edges.
// A border needs a contrast change along most of its length, not just a corner.
int supportedBorders(const QImage &gray, const Corners &corners) {
    int count = 0;
    for (int i = 0; i < 4; ++i) {
        QLineF edge(corners[i], corners[(i+1)%4]);
        if (edge.length() < 25) continue;
        auto normal = edge.normalVector();
        normal.setLength(3);
        const auto delta = normal.p2() - normal.p1();
        int supported = 0;
        for (int n = 1; n <= 20; ++n) {
            const auto point = edge.pointAt(n/21.);
            const auto outside = (point + delta).toPoint();
            const auto inside = (point - delta).toPoint();
            if (!gray.valid(inside) || !gray.valid(outside)) continue;
            if (gray.constScanLine(inside.y())[inside.x()] >
                gray.constScanLine(outside.y())[outside.x()] + 17) ++supported;
        }
        if (supported >= 13) ++count;
    }
    return count;
}

QString sheet(const QImage &gray, int threshold) {
    const int w = gray.width(), h = gray.height(), size = w*h;
    std::vector<unsigned char> mask(size);
    for (int y = 0; y < h; ++y) {
        const auto *line = gray.constScanLine(y);
        for (int x = 0; x < w; ++x) mask[y*w+x] = line[x] >= threshold;
    }
    bool cropped = false;
    std::vector<int> region;
    for (int seed = 0; seed < size; ++seed) {
        if (!mask[seed]) continue;
        region.clear();
        auto add = [&](int index) {
            if (mask[index]) {
                mask[index] = 0;
                region.push_back(index);
            }
        };
        add(seed);
        for (size_t j = 0; j < region.size(); ++j) {
            const int i = region[j];
            if (i%w) add(i-1);
            if (i%w < w-1) add(i+1);
            if (i >= w) add(i-w);
            if (i < size-w) add(i+w);
        }
        if (region.size() < size*.055 || region.size() > size*.82) continue;
        // Top left, top right, bottom right, bottom left in image coordinates.
        Corners corners{};
        std::array<int, 4> best = {-size, -size, -size, -size};
        bool cut = false;
        for (int i : region) {
            const int x = i%w, y = i/w;
            const std::array<int,4> projection = {-x-y, x-y, x+y, y-x};
            for (int k = 0; k < 4; ++k) {
                if (projection[k] > best[k]) {
                    best[k] = projection[k];
                    corners[k] = QPoint(x,y);
                }
            }
            if (!insideFrame(QPoint(x,y),w,h)) cut = true;
        }
        int twiceArea = 0;
        for (int k = 0; k < 4; ++k) {
            const auto a = corners[k], b = corners[(k+1)%4];
            twiceArea += a.x()*b.y() - a.y()*b.x();
        }
        if (twiceArea < size*.12 || region.size() < twiceArea*.34 || region.size() > twiceArea*.6)
            continue;
        const int supported = supportedBorders(gray, corners);
        if (cut && supported >= 3) cropped = true;
        if (!cut && supported == 4) return "visible";
    }
    return cropped ? "cropped" : "uncertain";
}
}

QVariantMap DeskAnalysis::analyze(const QImage &image, bool checkHands) {
    if (image.isNull()) return {};
    const auto gray = image.scaled(224, 168, Qt::KeepAspectRatio).convertToFormat(QImage::Format_Grayscale8);
    const int w = gray.width(), h = gray.height(), size = w*h;
    if (w < 16 || h < 16) return {};
    int dark = 0, clipped = 0, edges = 0, sum = 0;
    double squared = 0;
    for (int y = 0; y < h; ++y) {
        const auto *row = gray.constScanLine(y);
        const auto *above = gray.constScanLine(qMax(0, y-1));
        for (int x = 0; x < w; ++x) {
            const int v = row[x];
            dark += v < 40;
            clipped += v > 250;
            sum += v;
            squared += v*v;
            if (x && (std::abs(v-row[x-1]) > 15 || std::abs(v-above[x]) > 15)) ++edges;
        }
    }
    const double mean = double(sum)/size;
    const double variance = squared/size - mean*mean;
    const bool blocked = dark > size*.96 || clipped > size*.96 ||
                         (edges < size*.003 && variance < 144);
    const QString light = dark > size*.65 ? "dark" : clipped > size*.55 ? "glare" : "ready";
    QString paper = "uncertain";
    if (!blocked) {
        paper = sheet(gray, qBound(125, int(mean)+30, 225));
        if (paper != "visible") {
            const auto bright = sheet(gray, 200);
            if (bright == "visible" || paper == "uncertain") paper = bright;
        }
    }
    return {{"light", light}, {"blocked", blocked}, {"paper", paper},
            {"hands", checkHands && !blocked ? countPalms(image) : -1}};
}
