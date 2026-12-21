#include "desk_analysis.h"
#ifdef EG_MOBILEGAZE
#include "local_onnx_model.h"
#include <QRectF>
#include <algorithm>

namespace {
class PalmDetector : private LocalOnnxModel {
    static constexpr int side = 192;

    // Two anchors per 8px cell followed by six per 16px cell.
    static int count(const float *boxes, const float *scores, const QRect &content) {
        struct Candidate { float score; QRectF box; };
        std::vector<Candidate> hits;
        for (int i = 0; i < 2016; ++i) {
            if (!(scores[i] > 0.62f)) continue; // raw logit, probability above 0.65
            const bool fine = i < 1152;
            const int cell = fine ? i / 2 : (i - 1152) / 6;
            const int stride = fine ? 8 : 16;
            const int columns = side / stride;
            const float *b = boxes + i * 18;
            const QPointF center((cell % columns + .5) * stride + b[0],
                                 (cell / columns + .5) * stride + b[1]);
            if (!content.contains(center.toPoint()) || b[2] < 6 || b[3] < 6) continue;
            QRectF box(0, 0, b[2], b[3]);
            box.moveCenter(center);
            hits.push_back({scores[i], box});
        }
        if (hits.empty()) return 0;
        const auto best = std::max_element(hits.begin(), hits.end(),
            [](const Candidate &a, const Candidate &b) { return a.score < b.score; })->box;
        for (const auto &hit : hits) {
            const auto overlap = best.intersected(hit.box);
            const double area = overlap.width() * overlap.height();
            const double total = best.width()*best.height() + hit.box.width()*hit.box.height() - area;
            if (area < .25 * total && !best.contains(hit.box.center()) && !hit.box.contains(best.center()))
                return 2;
        }
        return 1;
    }

public:
    PalmDetector() : LocalOnnxModel(":/gaze/palm.onnx", side, true) {}

    int detect(const QImage &image) {
        if (!session || image.isNull()) return -1;
        const auto rgb = image.scaled(side, side, Qt::KeepAspectRatio).convertToFormat(QImage::Format_RGB888);
        const QRect content((side-rgb.width())/2, (side-rgb.height())/2, rgb.width(), rgb.height());
        std::fill(pixels.begin(), pixels.end(), 0.f);
        for (int y = 0; y < rgb.height(); ++y) {
            const auto *row = rgb.constScanLine(y);
            auto *dst = pixels.data() + ((content.top()+y)*side + content.left())*3;
            for (int i = 0; i < rgb.width()*3; ++i) dst[i] = row[i]/255.f;
        }
        const char *names[] = {"input_1"}, *outputs[] = {"Identity", "Identity_1"};
        const OrtValue *inputs[] = {input};
        OrtValue *results[2]{};
        int palms = -1;
        try {
            check(api->Run(session, nullptr, names, inputs, 1, outputs, 2, results));
            float *boxes = nullptr, *scores = nullptr;
            check(api->GetTensorMutableData(results[0], reinterpret_cast<void **>(&boxes)));
            check(api->GetTensorMutableData(results[1], reinterpret_cast<void **>(&scores)));
            palms = count(boxes, scores, content);
        } catch (const std::exception &error) {
            qWarning() << "Palm inference failed:" << error.what();
        }
        for (auto *result : results) api->ReleaseValue(result);
        return palms;
    }
};
}
#endif

int DeskAnalysis::countPalms(const QImage &image) {
#ifdef EG_MOBILEGAZE
    static QMutex mutex;
    QMutexLocker lock(&mutex);
    static PalmDetector detector;
    return detector.detect(image);
#else
    Q_UNUSED(image)
    return -1;
#endif
}
