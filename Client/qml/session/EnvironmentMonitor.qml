import QtQuick

Timer {
    required property var processes
    required property var exam
    property string lastEnvironmentObservation: ""
    interval: 5000
    repeat: true
    onTriggered: {
        processes.runFullScan()
        let observation = JSON.stringify({spoofed:processes.spoofedProcesses,cameras:processes.virtualCameras,monitors:processes.multipleMonitors,vm:processes.isVmDetected})
        if (observation !== lastEnvironmentObservation) {
            if (processes.multipleMonitors) exam.reportEnvironmentObservation("multiple_monitors","Multiple displays detected")
            if (processes.virtualCameras.length) exam.reportEnvironmentObservation("virtual_camera",processes.virtualCameras.join(", "))
            if (processes.spoofedProcesses.length) exam.reportEnvironmentObservation("spoofed_process",processes.spoofedProcesses.join(", "))
            if (processes.isVmDetected) exam.reportEnvironmentObservation("virtual_machine",processes.vmDetails)
            lastEnvironmentObservation=observation
        }
        let apps = processes.suspiciousApps
        if (apps && apps.length > 0) {
            console.log("[SYSTEM] Prohibited application detected during exam:", apps[0])
            exam.reportProhibitedProcess(apps[0])
        }
    }
}
