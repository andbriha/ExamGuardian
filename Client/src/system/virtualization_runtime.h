#pragma once
#include <QString>

// Management consoles and host services are not evidence of a running guest.
inline bool isVirtualizationRuntimeProcess(QString name) {
    name = name.toLower();
    if (name.endsWith(".exe")) name.chop(4);
    return name == "vmware-vmx" || name == "virtualboxvm" || name == "vboxheadless" ||
           name == "qemu-kvm" || name.startsWith("qemu-system-") || name == "prl_vm_app";
}
