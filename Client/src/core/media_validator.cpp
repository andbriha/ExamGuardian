#include "media_validator.h"
#include <QTimer>
#include <QVideoFrame>
#include <QDebug>

MediaValidator::MediaValidator(QObject *parent) : QObject(parent) {
    m_verificationTimer = new QTimer(this);
    m_verificationTimer->setInterval(125);
    connect(m_verificationTimer, &QTimer::timeout, this, &MediaValidator::captureVerificationFrame);
    m_analysisTimer = new QTimer(this);
    m_analysisTimer->setInterval(1000);
    connect(m_analysisTimer, &QTimer::timeout, this, &MediaValidator::grabAndSendFrame);
}

bool MediaValidator::isVirtualCamera(const QString &cameraName) {
    QString name = cameraName.toLower();
    QStringList blacklist = {"obs", "virtual", "manycam", "splitcam", "snap camera", "xsplit", "droidcam"};
    for (const QString &bad : blacklist)
        if (name.contains(bad)) return true;
    return false;
}

QString MediaValidator::translateTask(const QString &task) {
    if (task == "turn_left")  return "Turn your head toward YOUR left shoulder and hold briefly";
    if (task == "turn_right") return "Turn your head toward YOUR right shoulder and hold briefly";
    if (task == "nod")        return "Slowly lower your chin and hold briefly; do not nod";
    if (task == "look_up") return "Slowly raise your chin UP";
    if (task == "smile") return "Smile and hold the smile";
    if (task == "open_mouth") return "Open your mouth and hold the position";
    if (task == "close_eyes") return "Close your eyes for two seconds, then open them";
    if (task.startsWith("say_phrase:")) return "Repeat the syllables after the sample in the specified order: «" + task.mid(11) + "»";
    return task;
}

void MediaValidator::startVerificationSession() {
    qDebug() << "[VALIDATOR] Requesting challenge from ML server...";
    stopVerificationSession();
    emit requestChallenge();
}

void MediaValidator::stopVerificationSession() {
    m_verificationTimer->stop();
    m_currentTask.clear();
}

void MediaValidator::onChallengeReceived(const QString &task) {
    m_currentTask = task;
    m_verificationTimer->start(task == "lobby" ? 5000 : 125);
    if (task == "lobby") {
        emit verificationPhaseChanged("lobby");
        QTimer::singleShot(350, this, [this] {
            if (m_currentTask == "lobby") captureVerificationFrame();
        });
        return;
    }
    emit instructionReceived(translateTask(m_currentTask));
    emit verificationPhaseChanged("prepare");
}

QImage MediaValidator::calibrationImage() const {
    if (!m_videoSink || !m_frameClock.isValid() || m_frameClock.elapsed() > 450) return {};
    return m_videoSink->videoFrame().toImage();
}

void MediaValidator::captureVerificationFrame() {
    if (!m_videoSink || !m_frameClock.isValid() || m_frameClock.elapsed() > 3000) {
        emit checkResult(false, "Camera not connected");
        return;
    }

    QVideoFrame frame = m_videoSink->videoFrame();
    if (!frame.isValid()) {
        emit checkResult(false, "Could not capture a frame");
        return;
    }

    emit verifyIdentityAndLiveness(frame.toImage(), m_currentTask);
}

void MediaValidator::onVerificationFinished(bool verified, const QString &stage, const QString &reason, double distance) {
    if (verified) {
        stopVerificationSession();
        qDebug() << "[VALIDATOR] Verification passed successfully!";
        emit progressUpdated("✅ Verification completed successfully!");
#ifdef EXAMGUARDIAN_DEVELOPMENT
        if (stage == "development" && reason == "identity_skipped") {
            emit checkResult(true, "DEV: identity verification skipped. This is an unverified test attempt.");
            return;
        }
#endif
        emit checkResult(true, "Verification passed");
        return;
    }

    qDebug() << "[VALIDATOR] Verification in progress. Stage:" << stage << "Reason:" << reason << "Dist:" << distance;

    if(stage=="identity" || stage=="quality" || reason=="look_forward_first" || reason=="refresh_identity" || reason=="next_action") emit verificationPhaseChanged("prepare");
    else if(reason=="return_neutral" || reason=="confirm_live_face") emit verificationPhaseChanged("return");
    else if(reason=="hold_pose") emit verificationPhaseChanged("hold");
    else if(reason=="perform_action" || reason=="wrong_pose" || reason=="opposite_direction" || reason=="say_phrase") emit verificationPhaseChanged("perform");
    QString hint;
    if (stage == "lobby" && reason == "development") {
        emit verificationPhaseChanged("lobby");
        hint = "DEV: identity verification skipped. Waiting for the scheduled start.";
    } else if (stage == "lobby") {
        hint = reason == "waiting" ? "Identity verified. Stay in view and keep the app open."
                                   : "Look straight at the camera to confirm your presence.";
    } else if (stage == "quality") {
        if (reason == "too_dark") hint = "Add lighting in front of your face, rather than behind you.";
        else if (reason == "too_bright") hint = "Reduce the bright light in front of your face.";
        else if (reason == "too_blurry") hint = "Clean the camera and wait for it to focus.";
        else if (reason == "multiple_faces") hint = "Only one person should be in the frame.";
        else if (reason == "face_too_small") hint = "Move closer to the camera.";
        else hint = "Position your face in the center of the frame.";
    } else if (stage == "identity") {
        if (reason == "spoof_suspected") {
            hint = "The frame failed the photo/video spoofing check. Look straight at the camera and wait for another check.";
        } else if (reason == "no_photo_on_server") {
            hint = "Reference photo is missing on the server";
        } else if (reason == "no_face_in_frame" || reason == "no_face_detected") {
            hint = "Your face is not visible. Please look straight at the camera";
        } else {
            hint = "Look straight at the camera to confirm your identity";
        }
    } else if (stage == "liveness") {
        if (reason == "quality_paused") {
            hint = "The frame is blurry or the lighting has changed. Wait a moment; your action progress has been saved.";
        } else if (reason == "confirm_live_face") {
            hint = "Challenge completed. Keep facing the camera to finish this step; you do not need to repeat the action.";
        } else if (reason == "refresh_identity") {
            hint = "Action progress saved. Look straight ahead briefly to refresh identity confirmation.";
        } else if (reason == "opposite_direction") {
            hint = "Movement detected, but in the opposite direction. " + translateTask(m_currentTask);
        } else if (reason == "server_busy") {
            hint = "Verification queue busy. Keep the app open. Retrying automatically…";
        } else if (reason == "return_neutral") {
            hint = "Return to the starting position: look straight ahead, open your eyes and relax your face.";
        } else if (reason == "fresh_frame_required") {
            hint = "Waiting for a new camera frame.";
        } else if (reason == "next_action") {
            hint = "Action accepted! Next challenge…";
        } else if (reason == "look_forward_first") {
            hint = "Calibration: look straight ahead, open your eyes and hold your head still for one second.";
        } else if (reason == "hold_pose") {
            hint = "Hold the action for a moment longer, then wait for the prompt.";
        } else if (reason == "wrong_pose" || reason == "perform_action" || reason == "say_phrase") {
            hint = "Identity confirmed! Now complete the challenge: " + translateTask(m_currentTask);
        } else if (reason == "face_too_small") {
            hint = "Move a little closer to the camera";
        } else if (reason == "no_face") {
            hint = "Face not found. Check the lighting";
        } else {
            hint = "Complete the challenge: " + translateTask(m_currentTask);
        }
    } else {
        hint = "Try again";
    }

    emit progressUpdated(hint);
    emit checkResult(false, hint);
}

void MediaValidator::setVideoSink(QVideoSink *sink) {
    if (m_videoSink) disconnect(m_videoSink,nullptr,this,nullptr);
    m_frameClock.invalidate();
    m_videoSink = sink;
    if (sink) connect(sink,&QVideoSink::videoFrameChanged,this,[this](const QVideoFrame &){++m_frameNumber; m_frameClock.restart();});
}

void MediaValidator::startContinuousProctoring(int elapsedSeconds) {
    m_startOffset = elapsedSeconds; m_sessionClock.start();
    m_sessionStartTime = QDateTime::currentDateTime();
    if (!m_analysisTimer->isActive()) {
        m_analysisTimer->start();
        qDebug() << "[PROCTORING] Started (1 FPS)";
    }
}

void MediaValidator::stopContinuousProctoring() {
    m_analysisTimer->stop();
}

void MediaValidator::grabAndSendFrame() {
    if (!m_videoSink || !m_frameClock.isValid() || m_frameClock.elapsed() > 3000) { emit cameraAvailabilityChanged(false); emit analysisUnavailable("No fresh camera frame received. Check the device."); return; }
    QVideoFrame frame = m_videoSink->videoFrame();
    emit cameraAvailabilityChanged(frame.isValid());
    if (frame.isValid()) {
        int relSec = 0;
        if (m_sessionStartTime.isValid()) {
            relSec = m_startOffset + m_sessionClock.elapsed()/1000;
        }
        emit frameCaptured(frame, relSec);
    }
}
