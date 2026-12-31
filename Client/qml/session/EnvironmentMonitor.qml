import QtQuick

Timer {
    id: monitor
    required property var processes
    required property var exam
    property var previous: ({})
    property string pauseReason: ""
    property string advice: ""
    property int failures: 0
    interval: 5000
    repeat: true
    triggeredOnStart: true
    onRunningChanged: {
        previous = ({})
        pauseReason = ""
        advice = ""
        failures = 0
    }
    onTriggered: processes.poll()
    property Connections updates: Connections {
        target: monitor.processes
        enabled: monitor.running
        function onScanCompleted() { monitor.reportChanges() }
    }

    // Keep independent episodes. A new display must not repeat an existing app report.
    function reportChanges() {
        failures = processes.incomplete ? failures + 1 : 0
        advice = processes.advice
        if (processes.incomplete && failures < 2) return
        // A missing process list cannot establish recovery.
        if (processes.incomplete) {
            if (failures === 2) exam.reportEnvironmentObservation("environment_unavailable", "")
            return
        }
        const wasPaused = !!pauseReason
        pauseReason = processes.pauseReason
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
        if (processes.isVmDetected) report("virtual_machine", "Guest indicators")
        if (processes.activeRuntime) report("vm_runtime", "Guest runtime")
        if (processes.remoteSession) report("remote_session", "Remote session")
        if (wasPaused && !pauseReason) report("environment_restored", "Device checks clear")
        for (const camera of processes.virtualCameras) report("virtual_camera", camera)
        for (const process of processes.spoofedProcesses) report("spoofed_process", process)
        for (const app of processes.suspiciousApps) report("prohibited_app", app)
        previous = current
    }
}
