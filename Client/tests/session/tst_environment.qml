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
    property string vmDetails: "Probe incomplete"
    property bool multipleMonitors: false
    property var reports: []
    function reportProhibitedProcess(app) { reports.push(app) }
    function reportEnvironmentObservation(type, details) { reports.push(type) }

    EnvironmentMonitor { id: monitor; processes: test; exam: test }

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
