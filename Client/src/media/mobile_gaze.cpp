#include "mobile_gaze.h"
#include <array>
#include <cmath>
#include <algorithm>

QString MobileGaze::lighting(const QImage &frame) {
    if (frame.isNull()) return "waiting";
    const auto gray = frame.scaled(96,72).convertToFormat(QImage::Format_Grayscale8);
    std::array<int,256> histogram{};
    int clipped = 0, outside = 0;
    // Sample the central 50% of the preview. The face check refines this later.
    for (int y=0; y<72; ++y) {
        const auto *line = gray.constScanLine(y);
        for (int x=0; x<96; ++x) {
            if (x>=24 && x<72 && y>=18 && y<54) {
                ++histogram[line[x]];
                clipped += line[x]>245;
            } else outside += line[x];
        }
    }
    constexpr int count = 48*36;
    int median = 0, total = 0;
    while ((total += histogram[median]) < count/2) ++median;
    if (median < 40) return "too_dark";
    if (clipped > count*.45) return "too_bright";
    if (median < 95 && outside/(3*count) > median+60) return "backlit";
    return "ready";
}

#ifdef EG_MOBILEGAZE
#include "local_onnx_model.h"

namespace {
class Predictor : private LocalOnnxModel {
    static constexpr int side = 448, plane = side*side;
    double angle(OrtValue *output) {
        float *logits = nullptr;
        check(api->GetTensorMutableData(output,reinterpret_cast<void **>(&logits)));
        const float peak = *std::max_element(logits,logits+90);
        double mass=0, sum=0;
        for (int i=0;i<90;++i) {
            const double weight = std::exp(logits[i]-peak);
            mass += weight;
            sum += weight*(4*i-180);
        }
        return sum/mass;
    }

public:
    Predictor() : LocalOnnxModel(":/gaze/mobilegaze.onnx", side, false) {}
    QVariantList run(const QImage &face) {
        if (!session || face.isNull()) return {};
        const auto rgb = face.scaled(side,side,Qt::IgnoreAspectRatio,Qt::SmoothTransformation)
                             .convertToFormat(QImage::Format_RGB888);
        for (int y=0;y<side;++y) {
            auto line = rgb.constScanLine(y);
            for (int x=0;x<side;++x) {
                const int i=y*side+x;
                pixels[i]=(line[3*x]/255.f-.485f)/.229f;
                pixels[i+plane]=(line[3*x+1]/255.f-.456f)/.224f;
                pixels[i+plane*2]=(line[3*x+2]/255.f-.406f)/.225f;
            }
        }
        const char *names[] = {"x0"}, *outputs[] = {"linear","linear_1"};
        const OrtValue *inputs[] = {input};
        OrtValue *results[2]{};
        QVariantList angles;
        try {
            check(api->Run(session,nullptr,names,inputs,1,outputs,2,results));
            double yaw = angle(results[0]), pitch = angle(results[1]);
            if (std::abs(yaw)<60 && std::abs(pitch)<60) angles = {yaw,pitch};
        } catch (const std::exception &error) { qWarning() << "Gaze inference failed:" << error.what(); }
        for (auto *result : results) api->ReleaseValue(result);
        return angles;
    }
};
}
#endif

QVariantList MobileGaze::predict(const QImage &face) {
#ifdef EG_MOBILEGAZE
    // Release the runtime on normal process shutdown, outside worker TLS teardown.
    static QMutex mutex;
    QMutexLocker lock(&mutex);
    static Predictor predictor;
    return predictor.run(face);
#else
    Q_UNUSED(face)
    return {};
#endif
}
