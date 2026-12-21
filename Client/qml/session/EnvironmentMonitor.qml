import QtQuick

Timer {
    id: monitor
    required property var processes
    required property var exam
    property var previous: ({})
    interval: 5000
    repeat: true
    onRunningChanged: if (!running) previous = ({})
    onTriggered: {
        processes.runFullScan()
        reportChanges()
    }

    // Keep independent episodes. A new display must not repeat an existing app report.
    function reportChanges() {
        const current = {}
        function report(type, details) {
            const key = type + ":" + details
            if (!previous[key] && !current[key]) {
                if (type === "prohibited_app") exam.reportProhibitedProcess(details)
                else exam.reportEnvironmentObservation(type, details)
            }
            current[key] = true
        }
        if (processes.multipleMonitors) report("multiple_monitors", "Multiple displays detected")
        if (processes.isVmDetected) report("virtual_machine", processes.vmDetails)
        for (const camera of processes.virtualCameras) report("virtual_camera", camera)
        for (const process of processes.spoofedProcesses) report("spoofed_process", process)
        for (const app of processes.suspiciousApps) report("prohibited_app", app)
        previous = current
    }
}
