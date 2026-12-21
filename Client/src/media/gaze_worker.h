#pragma once
#include <QElapsedTimer>
#include <QImage>
#include <QThreadPool>
#include <QTimer>
#include <QVariantList>

class MediaValidator;

// At most one inference in flight. No queue of full-resolution frames.
class GazeWorker : public QObject {
    Q_OBJECT
public:
    GazeWorker();
    void beginCalibration(int ticket, const QImage &frame);
    void finishCalibration(int ticket, const QVariantList &features);
    void monitor(MediaValidator *camera);
    void markCapture(int seconds, const QImage &frame);
    void updateRegion(int seconds, const QVariantList &features);
    void releaseReference(int seconds);
    void allow(bool allowed);

signals:
    void calibrated(int ticket, const QVariantList &features);
    void captured(int key);
    void compared(int second, const QVariantList &angles);
    void estimated(int key, const QVariantList &angles);

private:
    void tick();
    void submit(const QImage &image, int key, const QVariantList &features);
    QThreadPool pool;
    QTimer timer;
    QTimer calibrationExpiry, referenceExpiry;
    QElapsedTimer clock;
    MediaValidator *source = nullptr;
    QImage calibration;
    QImage reference;
    int referenceSecond = -1;
    QRectF region;
    qint64 referenceTime = -1;
    qint64 regionTime = -1;
    quint64 lastFrame = 0, generation = 0;
    int pendingTicket = 0, serial = 0;
    bool busy = false, allowed = false;
    double cost = 40;
};
