#pragma once
#include <QString>

class EnvironmentDetector {
public:
    bool isVirtualMachine() const;
    QString getVmDetails() const { return m_detectedVmInfo.trimmed(); }
private:
    bool checkRegistry() const;
    bool checkCPUID(QString &hypervisorVendor) const;
    mutable QString m_detectedVmInfo;
};
