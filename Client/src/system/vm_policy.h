#pragma once

struct VmEvidence {
    bool hypervisor = false;
    bool microsoftHypervisor = false;
    bool knownGuestHypervisor = false;
    bool firmware = false;
    bool devices = false;
    bool runningGuestDrivers = false;
    bool runningGuestService = false;
};

// VBS uses the Microsoft hypervisor on physical Windows PCs. Guest-specific
// evidence still applies there. An unknown vendor needs independent support.
inline bool guestDetected(const VmEvidence &e) {
    const bool guestTools = e.runningGuestDrivers || e.runningGuestService;
    return e.knownGuestHypervisor ||
           (e.hypervisor && (e.firmware || e.devices || guestTools)) ||
           (e.firmware && (e.devices || guestTools)) ||
           (e.devices && guestTools) ||
           (e.runningGuestDrivers && e.runningGuestService);
}

struct EnvironmentAdmissionInput {
    bool checkPrograms = true;
    bool checkVm = true;
    bool checkCamera = true;
    bool checkDisplays = true;
    bool remoteSession = false;
    bool multipleDisplays = false;
    bool vmDetected = false;
    bool activeRuntime = false;
    bool restrictedCamera = false;
    bool incomplete = false;
    bool hasRestrictedApps = false;
    bool hasSpoofedProcesses = false;
};

struct EnvironmentAdmissionDecision {
    bool blocked = false;
    bool paused = false;
    bool advisoryOnly = false;
};

inline EnvironmentAdmissionDecision evaluateEnvironmentAdmission(const EnvironmentAdmissionInput &in) {
    const bool paused = (in.checkPrograms && in.remoteSession) ||
                        (in.checkDisplays && in.multipleDisplays) ||
                        (in.checkVm && (in.vmDetected || in.activeRuntime)) ||
                        (in.checkCamera && in.restrictedCamera);
    const bool blockedByPrograms = in.checkPrograms && (in.incomplete || in.hasRestrictedApps);
    const bool blocked = paused || blockedByPrograms;
    const bool advisoryOnly = !blocked && in.checkPrograms && in.hasSpoofedProcesses;
    return {blocked, paused, advisoryOnly};
}
