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
