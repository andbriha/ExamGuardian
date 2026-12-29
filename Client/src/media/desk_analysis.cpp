#include "desk_analysis.h"
#include <QLineF>
#include <algorithm>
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
int borderScore(const QImage &gray, const Corners &corners) {
    int count = 0;
    int total = 0;
    for (int i = 0; i < 4; ++i) {
        QLineF edge(corners[i], corners[(i+1)%4]);
        if (edge.length() < 14) continue;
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
        if (supported >= 12) ++count;
        total += supported;
    }
    return 100*count + total;
}

struct Sheet {
    QString state = "uncertain";
    Corners corners{};
    int score = 0;
    int area = 0;
};

// Rotating the corner search avoids selecting the same corner twice when
// a notebook is diagonal. Only the tiny preview mask is scanned.
Corners projectedCorners(const std::vector<int> &region, int w, int dx, int dy) {
    Corners corners{};
    std::array<int, 4> best{};
    best.fill(-100000);
    for (int i : region) {
        const int x = i%w, y = i/w;
        const int u = x*dx + y*dy, v = y*dx - x*dy;
        const std::array<int,4> projection = {-u-v, u-v, u+v, v-u};
        for (int k = 0; k < 4; ++k) {
            if (projection[k] > best[k]) {
                best[k] = projection[k];
                corners[k] = QPoint(x,y);
            }
        }
    }
    return corners;
}

void inspectRegion(const QImage &gray, const std::vector<int> &region, Sheet &best) {
    const int w = gray.width(), h = gray.height(), size = w*h;
    const bool cut = std::any_of(region.begin(), region.end(), [=](int i) {
        return !insideFrame(QPoint(i%w, i/w), w, h);
    });
    for (const QPoint axis : {QPoint(1,0), QPoint(2,1), QPoint(2,-1), QPoint(1,1)}) {
        const Corners corners = projectedCorners(region, w, axis.x(), axis.y());
        int twiceArea = 0;
        std::array<double,4> sides{};
        for (int k = 0; k < 4; ++k) {
            const auto a = corners[k], b = corners[(k+1)%4];
            twiceArea += a.x()*b.y() - a.y()*b.x();
            sides[k] = QLineF(a,b).length();
        }
        const auto [shortest, longest] = std::minmax_element(sides.begin(), sides.end());
        if (*shortest < 14 || twiceArea < size*.12 ||
            region.size() < twiceArea*.32 || region.size() > twiceArea*.6) continue;
        const int score = borderScore(gray, corners);
        if (score < 300) continue;
        const bool steep = *shortest < .38 * *longest ||
            std::min(sides[0], sides[2]) < .62 * std::max(sides[0], sides[2]) ||
            std::min(sides[1], sides[3]) < .62 * std::max(sides[1], sides[3]);
        QString state = "visible";
        if (cut) state = "cropped";
        else if (twiceArea < size*.20) state = "small";
        else if (twiceArea > size*1.32) state = "tight";
        else if (steep) state = "tilted";
        else if (score < 400 || region.size() < twiceArea*.43) state = "partial";
        const int rank = score + (state == "visible" ? 500 : 0);
        if (rank > best.score) best = {state, corners, rank, twiceArea/2};
    }
}

void findSheet(const QImage &gray, int threshold, Sheet &best, bool separate = false) {
    const int w = gray.width(), h = gray.height(), size = w*h;
    std::vector<unsigned char> mask(size);
    for (int y = 0; y < h; ++y) {
        const auto *line = gray.constScanLine(y);
        for (int x = 0; x < w; ++x) mask[y*w+x] = line[x] >= threshold;
    }
    // Break narrow connections to adjacent sheets before labelling regions.
    if (separate) {
        const auto original = mask;
        for (int y = 1; y < h-1; ++y) {
            for (int x = 1; x < w-1; ++x) {
                const int i = y*w+x;
                mask[i] &= original[i-1] & original[i+1] & original[i-w] & original[i+w];
            }
        }
    }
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
        inspectRegion(gray, region, best);
    }
}
}

bool DeskAnalysis::sameView(const QImage &face, const QImage &desk) {
    if (face.isNull() || desk.isNull()) return false;
    auto thumbnail = [](const QImage &image) {
        return image.scaled(48, 32, Qt::IgnoreAspectRatio, Qt::SmoothTransformation)
                    .convertToFormat(QImage::Format_Grayscale8);
    };
    const auto a = thumbnail(face), b = thumbnail(desk);
    int direct = 0, mirrored = 0, detail = 0;
    for (int y = 0; y < a.height(); ++y) {
        const auto *row = a.constScanLine(y), *other = b.constScanLine(y);
        for (int x = 0; x < a.width(); ++x) {
            direct += std::abs(row[x] - other[x]);
            mirrored += std::abs(row[x] - other[a.width()-1-x]);
            if (x && std::abs(row[x]-row[x-1]) > 12) ++detail;
        }
    }
    const int size = a.width()*a.height();
    return detail > size/30 && qMin(direct, mirrored) < size*5;
}

QVariantMap DeskAnalysis::analyze(const QImage &image, bool checkHands) {
    if (image.isNull()) return {};
    const auto preview = image.scaled(224, 168, Qt::KeepAspectRatio).convertToFormat(QImage::Format_RGB32);
    const auto gray = preview.convertToFormat(QImage::Format_Grayscale8);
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
    Sheet paper;
    QVariantList outline;
    if (!blocked) {
        findSheet(gray, qBound(125, int(mean)+30, 225), paper);
        if (paper.state != "visible") {
            QImage neutral = gray.copy();
            for (int y = 0; y < h; ++y) {
                auto *row = neutral.scanLine(y);
                const auto *rgb = reinterpret_cast<const QRgb *>(preview.constScanLine(y));
                for (int x = 0; x < w; ++x)
                    row[x] = qMax(0, int(row[x]) - qMax(0, qRed(rgb[x])-qBlue(rgb[x])-12));
            }
            findSheet(neutral, qBound(133, int(mean)+17, 180), paper);
            if (paper.state != "visible") findSheet(neutral, 180, paper, true);
            if (paper.state != "visible") findSheet(gray, 200, paper);
        }
        if (paper.score)
            for (auto point : paper.corners)
                outline.append(QVariantMap{{"x", (point.x()+.5)/w}, {"y", (point.y()+.5)/h}});
    }
    return {{"light", light}, {"blocked", blocked}, {"paper", paper.state},
            {"outline", outline}, {"pagePercent", qRound(100.*paper.area/size)},
            {"hands", checkHands && !blocked ? countPalms(image) : -1}};
}
