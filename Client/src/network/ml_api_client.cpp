#include "ml_api_client.h"

MlApiClient::MlApiClient(QObject *parent)
    : QObject(parent), m_transport(this), m_verification(m_transport, this), m_continuous(m_transport, this) {
    connect(&m_verification, &VerificationClient::verificationProgress, this, &MlApiClient::verificationProgress);
    connect(&m_verification, &VerificationClient::verificationAudioStatus, this, &MlApiClient::verificationAudioStatus);
    connect(&m_verification, &VerificationClient::challengeReceived, this, &MlApiClient::challengeReceived);
    connect(&m_verification, &VerificationClient::verificationError, this, &MlApiClient::verificationError);
    connect(&m_verification, &VerificationClient::admissionReceived, this, &MlApiClient::admissionReceived);
    connect(&m_verification, &VerificationClient::verificationFinished, this, &MlApiClient::verificationFinished);
    connect(&m_continuous, &ContinuousAnalysisClient::calibrationSample, this, &MlApiClient::calibrationSample);
    connect(&m_continuous, &ContinuousAnalysisClient::gazeReference, this, &MlApiClient::gazeReference);
    connect(&m_continuous, &ContinuousAnalysisClient::gazeSample, this, &MlApiClient::gazeSample);
    connect(&m_continuous, &ContinuousAnalysisClient::continuousAnalysisFinished, this, &MlApiClient::continuousAnalysisFinished);
    connect(&m_continuous, &ContinuousAnalysisClient::violationDetected, this, &MlApiClient::violationDetected);
}
