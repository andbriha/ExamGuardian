#include "gaze_worker.h"
#include "media_validator.h"
#include "mobile_gaze.h"
#include <QFutureWatcher>
#include <QtConcurrentRun>
#include <cmath>

namespace {
QRectF faceBox(const QVariantList &features) {
    if (features.size()!=13) return {};
    const QRectF box(QPointF(features[9].toDouble(),features[10].toDouble()),
                     QPointF(features[11].toDouble(),features[12].toDouble()));
    if (!box.isValid() || !QRectF(0,0,1,1).contains(box)) return {};
    return box;
}

QImage crop(const QImage &frame, const QRectF &box) {
    QRect rect(qRound(frame.width()*box.x()),qRound(frame.height()*box.y()),
               qRound(frame.width()*box.width()),qRound(frame.height()*box.height()));
    rect &= frame.rect();
    if (rect.width()<96 || rect.height()<96) return {};
    return frame.copy(rect);
}
}

GazeWorker::GazeWorker() {
    clock.start();
    pool.setMaxThreadCount(1);
    pool.setExpiryTimeout(60000);
    connect(&timer,&QTimer::timeout,this,&GazeWorker::tick);
    // Never retain a full-resolution frame beyond its matching window.
    calibrationExpiry.setSingleShot(true);
    referenceExpiry.setSingleShot(true);
    referenceExpiry.setTimerType(Qt::PreciseTimer);
    calibrationExpiry.setTimerType(Qt::PreciseTimer);
    connect(&calibrationExpiry, &QTimer::timeout, this, [this] { calibration = {}; });
    connect(&referenceExpiry, &QTimer::timeout, this, [this] { reference = {}; });
}

void GazeWorker::beginCalibration(int ticket, const QImage &frame) {
    pendingTicket = ticket;
    calibration = frame;
    calibrationExpiry.start(3500);
}

void GazeWorker::finishCalibration(int ticket, const QVariantList &features) {
    if (ticket!=pendingTicket) return;
    calibrationExpiry.stop();
    const auto face = crop(calibration,faceBox(features));
    calibration = {};
    if (busy || face.isNull()) emit calibrated(ticket,features.mid(0,9));
    else submit(face,ticket,features.mid(0,9));
}

void GazeWorker::monitor(MediaValidator *camera) {
    ++generation;
    source = camera;
    timer.stop();
    referenceSecond = -1;
    referenceExpiry.stop();
    calibrationExpiry.stop();
    calibration = {};
    reference = {};
    region = {};
    allowed = false;
    cost = 40;
    if (camera) timer.start(400);
}

void GazeWorker::markCapture(int seconds, const QImage &frame) {
    if (!source || !timer.isActive()) return;
    reference = frame;
    referenceSecond = seconds;
    referenceTime = clock.elapsed();
    referenceExpiry.start(1000);
    allow(false);
}

void GazeWorker::updateRegion(int seconds, const QVariantList &features) {
    if (!source) return;
    region = faceBox(features);
    regionTime = seconds==referenceSecond ? referenceTime : -2000;
    allow(false);
}

void GazeWorker::releaseReference(int seconds) {
    if (seconds != referenceSecond) return;
    referenceExpiry.stop();
    reference = {};
}

void GazeWorker::allow(bool valid) {
    allowed = false;
    if (!valid) { ++generation; return; }
    // Compare both predictors on the same frame, not across natural eye movements.
    if (source && !busy && timer.isActive() && !reference.isNull() &&
        referenceTime==regionTime && clock.elapsed()-regionTime<1000) {
        const auto face = crop(reference,region);
        releaseReference(referenceSecond);
        if (!face.isNull()) {
            allowed = true;
            lastFrame = source->frameNumber();
            submit(face,-referenceSecond-1,{});
        }
    }
}

void GazeWorker::tick() {
    if (!source || !allowed || busy || !region.isValid() || clock.elapsed()-regionTime>1350 ||
        source->frameNumber()==lastFrame) return;
    lastFrame = source->frameNumber();
    const auto face = crop(source->calibrationImage(),region);
    if (face.isNull()) return;
    emit captured(++serial);
    submit(face,serial,{});
}

void GazeWorker::submit(const QImage &face, int key, const QVariantList &features) {
    busy = true;
    const auto start = clock.elapsed();
    auto *watcher = new QFutureWatcher<QVariantList>(this);
    connect(watcher,&QFutureWatcher<QVariantList>::finished,this,
            [this,watcher,key,features,start,epoch=generation] {
        watcher->deleteLater();
        busy = false;
        const auto angles = watcher->result();
        const auto elapsed = clock.elapsed()-start;
        if (!features.isEmpty()) {
            if (key==pendingTicket) emit calibrated(key,features+angles);
            return;
        }
        if (!source) return;
        // Target 10% of one CPU core. Stop extra samples on persistently slow devices.
        cost = .75*cost+.25*elapsed;
        if (cost>100) timer.stop();
        else {
            const int interval = qBound(250,qRound(cost*10),1000);
            if (std::abs(timer.interval()-interval)>35) timer.setInterval(interval);
        }
        if (epoch!=generation || !allowed) return;
        if (elapsed>350 || clock.elapsed()-regionTime>1350) { allow(false); return; }
        if (key<0) emit compared(-key-1,angles);
        else emit estimated(key,angles);
    });
    watcher->setFuture(QtConcurrent::run(&pool,[face] {
        if (MobileGaze::lighting(face)!="ready") return QVariantList{};
        return MobileGaze::predict(face);
    }));
}
