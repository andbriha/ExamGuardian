import QtQuick
import QtQuick.Controls

StackView {
    id: flow
    required property var processes
    required property bool checksEnvironment
    property Item catalog: null
    property Item pendingPage: null
    property bool retrying: false
    signal ready(bool retry)
    signal blocked()

    function openCatalog(component) {
        catalog = push(component)
    }

    // Discard the whole previous entry path, including its waiting timers.
    function resetToCatalog() {
        pendingPage = null
        if (catalog && currentItem !== catalog)
            pop(catalog, StackView.Immediate)
    }

    function requestStart(retry = false) {
        if (pendingPage || !currentItem || currentItem === catalog) return
        if (!checksEnvironment) {
            ready(retry)
            return
        }
        pendingPage = currentItem
        retrying = retry
        processes.runFullScan()
    }

    onCurrentItemChanged: pendingPage = null
    Connections {
        target: flow.processes
        function onScanCompleted() {
            if (!flow.pendingPage || flow.pendingPage !== flow.currentItem) return
            flow.pendingPage = null
            if (flow.processes.isEnvironmentSafe) flow.ready(flow.retrying)
            else flow.blocked()
        }
    }
}
