import QtQuick
import QtQuick.Controls
import QtTest
import "../../qml/session"

TestCase {
    name: "ExamEntry"
    when: windowShown

    Component { id: page; Item {} }
    Component {
        id: fixture
        ExamEntryStack {
            id: flow
            checksEnvironment: true
            processes: QtObject {
                signal scanCompleted()
                property bool isEnvironmentSafe: true
                property int scans: 0
                function runFullScan() { ++scans }
            }
            property int starts: 0
            property int retries: 0
            property int blocks: 0
            onReady: function(retry) { if (retry) ++retries; else ++starts }
            onBlocked: {
                ++blocks
                resetToCatalog()
                push(page, StackView.Immediate)
            }
        }
    }

    function openWaitingRoom() {
        const view = createTemporaryObject(fixture, this)
        view.openCatalog(page)
        view.push(page, StackView.Immediate) // device checks
        view.push(page, StackView.Immediate) // rules
        view.push(page, StackView.Immediate) // waiting, no camera
        return view
    }

    function test_cameraFreeExamStillScansBeforeEntry() {
        const view = openWaitingRoom()
        const catalog = view.catalog
        for (let i = 1; i <= 3; ++i) {
            view.requestStart()
            view.requestStart()
            compare(view.processes.scans, i)
            compare(view.starts, 0)
            view.processes.isEnvironmentSafe = false
            view.processes.scanCompleted()
            compare(view.blocks, i)
            compare(view.depth, 2)
            compare(view.get(0), catalog)
            view.push(page, StackView.Immediate)
            view.push(page, StackView.Immediate)
        }
        view.processes.isEnvironmentSafe = true
        view.requestStart()
        view.processes.scanCompleted()
        view.processes.scanCompleted()
        compare(view.starts, 1)
        view.push(page, StackView.Immediate)
        view.requestStart(true)
        compare(view.retries, 0)
        view.processes.scanCompleted()
        compare(view.retries, 1)
    }

    function test_scanAfterLeavingIsIgnored() {
        const view = openWaitingRoom()
        view.requestStart()
        view.resetToCatalog()
        view.processes.scanCompleted()
        compare(view.currentItem, view.catalog)
        compare(view.starts, 0)
        compare(view.blocks, 0)
    }

    function test_lightDoesNotScan() {
        const view = openWaitingRoom()
        view.checksEnvironment = false
        view.requestStart()
        compare(view.starts, 1)
        compare(view.processes.scans, 0)
    }
}
