import QtQuick
import QtTest
import "../../qml/session"

TestCase {
    id: test
    name: "EnvironmentEpisodes"
    property var suspiciousApps: ["App A"]
    property var virtualCameras: []
    property var spoofedProcesses: []
    property bool isVmDetected: true
    signal scanCompleted()
    property bool incomplete: false
    property bool remoteSession: false
    property bool activeRuntime: false
    property string pauseReason: ""
    property string advice: ""
    function poll() { scanCompleted() }
    property bool multipleMonitors: false
    property var reports: []
    function reportProhibitedProcess(app) { reports.push(app) }
    function reportEnvironmentObservation(type, details) { reports.push(type) }

    EnvironmentMonitor { id: monitor; processes: test; exam: test }

    function init() {
        monitor.running = false
        monitor.previous = ({})
        monitor.pauseReason = ""
        monitor.failures = 0
        reports = []
        incomplete = multipleMonitors = remoteSession = false
        suspiciousApps = ["App A"]
        pauseReason = ""
        isVmDetected = true
    }
    function test_pauseAndRestore() {
        suspiciousApps = []
        isVmDetected = false
        remoteSession = true
        pauseReason = "Use local session"
        monitor.running = true
        tryCompare(monitor, "pauseReason", pauseReason)
        incomplete = true
        remoteSession = false
        pauseReason = ""
        scanCompleted()
        scanCompleted()
        scanCompleted()
        verify(monitor.pauseReason.length > 0)
        incomplete = false
        scanCompleted()
        scanCompleted()
        compare(monitor.pauseReason, "")
        compare(reports, ["remote_session", "environment_unavailable", "environment_restored"])
        monitor.running = false
    }
    function test_independentEpisodes() {
        monitor.reportChanges()
        monitor.reportChanges()
        multipleMonitors = true
        suspiciousApps = ["App A", "App B"]
        monitor.reportChanges()
        compare(reports, ["virtual_machine", "App A", "multiple_monitors", "App B"])
        suspiciousApps = []
        isVmDetected = false
        monitor.reportChanges()
        suspiciousApps = ["App B"]
        monitor.reportChanges()
        compare(reports.length, 5)
        compare(reports[4], "App B")
    }
}
