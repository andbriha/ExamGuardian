#pragma once
#if defined(__MINGW32__) && !defined(_stdcall)
#define _stdcall __stdcall
#endif
#include <onnxruntime_c_api.h>
#include <QCoreApplication>
#include <QLibrary>
#include <QMutex>
#include <QFile>
#include <QDebug>
#include <stdexcept>
#include <vector>

class LocalOnnxModel {
protected:
    QLibrary library;
    const OrtApi *api = nullptr;
    OrtEnv *env = nullptr;
    OrtSession *session = nullptr;
    OrtSessionOptions *options = nullptr;
    OrtMemoryInfo *memory = nullptr;
    OrtValue *input = nullptr;
    std::vector<float> pixels;
    void check(OrtStatus *status) {
        if (!status) return;
        std::runtime_error error(api->GetErrorMessage(status));
        api->ReleaseStatus(status);
        throw error;
    }

public:
    LocalOnnxModel(const char *path, int side, bool channelsLast) {
        try {
#ifdef Q_OS_WIN
            const auto file = "/gaze/onnxruntime.dll";
#else
            const auto file = "/gaze/libonnxruntime.so.1.22.0";
#endif
            library.setFileName(QCoreApplication::applicationDirPath()+file);
            auto get = reinterpret_cast<decltype(&OrtGetApiBase)>(library.resolve("OrtGetApiBase"));
            if (!get || !(api = get()->GetApi(ORT_API_VERSION))) throw std::runtime_error("ONNX Runtime unavailable");
            check(api->CreateEnv(ORT_LOGGING_LEVEL_ERROR,"ExamGuardian",&env));
            check(api->CreateSessionOptions(&options));
            // Infrequent single-frame inference: return temporary buffers between samples.
            check(api->DisableCpuMemArena(options));
            check(api->SetIntraOpNumThreads(options,1));
            check(api->SetInterOpNumThreads(options,1));
            check(api->AddSessionConfigEntry(options,"session.intra_op.allow_spinning","0"));
            QFile weights(QString::fromUtf8(path));
            if (!weights.open(QIODevice::ReadOnly)) throw std::runtime_error("Model weights unavailable");
            const auto model = weights.readAll();
            check(api->CreateCpuMemoryInfo(OrtArenaAllocator,OrtMemTypeDefault,&memory));
            pixels.resize(3*side*side);
            const int64_t dims[] = {1, channelsLast ? side : 3, side, channelsLast ? 3 : side};
            check(api->CreateTensorWithDataAsOrtValue(memory,pixels.data(),pixels.size()*sizeof(float),
                                                     dims,4,ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT,&input));
            check(api->CreateSessionFromArray(env,model.data(),model.size(),options,&session));
        } catch (const std::exception &error) {
            qWarning() << "Local model unavailable:" << error.what();
        }
    }
    ~LocalOnnxModel() {
        if (!api) return;
        api->ReleaseValue(input);
        api->ReleaseMemoryInfo(memory);
        api->ReleaseSession(session);
        api->ReleaseSessionOptions(options);
        api->ReleaseEnv(env);
    }
    Q_DISABLE_COPY_MOVE(LocalOnnxModel)
};
