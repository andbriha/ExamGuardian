import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Page {
    id: checkPage
    readonly property bool checkCamera: ExamVM.selectedExam.proctoring?.faceCamera !== "Off"
    signal proceedToExam(var detectedApps)

    background: Rectangle { color: "#f3f6fa" }

    property bool continuing: false
    Component.onCompleted: ProcessVM.runFullScan()
    Timer {
        interval: 5000
        repeat: true
        running: checkPage.StackView.status === StackView.Active && !ProcessVM.isEnvironmentSafe
        onTriggered: ExamVM.loadAvailableExams()
    }
    Connections {
        target: ProcessVM
        function onScanCompleted() {
            if (!checkPage.continuing) return
            checkPage.continuing = false
            if (checkPage.StackView.status === StackView.Active && ProcessVM.isEnvironmentSafe)
                checkPage.proceedToExam([])
        }
    }

    ScrollView {
        anchors.fill: parent
        contentWidth: parent.width

        ColumnLayout {
            anchors.horizontalCenter: parent.horizontalCenter
            width: Math.min(parent.width - 40, 720)
            spacing: 16

            Item { height: 10 }

            StageHeading { step: 2; title: qsTr("System checks"); symbol: "shield" }

            Label {
                text: checkPage.checkCamera
                    ? qsTr("We check running apps, virtual machines, selected cameras and displays. Your full list of programs stays on this device.")
                    : qsTr("We check running apps, virtual machines and displays. Your full list of programs stays on this device.")
                font.pixelSize: 13
                color: "#64748B"
                wrapMode: Text.Wrap
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignHCenter
            }

            // Information checklist
            Rectangle {
                Layout.fillWidth: true
                color: "white"
                radius: 10
                border.color: "#E2E8F0"
                visible: !ProcessVM.scanning && !ProcessVM.incomplete
                Layout.preferredHeight: checklistCol.implicitHeight + 24

                ColumnLayout {
                    id: checklistCol
                    anchors.fill: parent
                    anchors.margins: 14
                    spacing: 10

                    // 1. Processes
                    RowLayout {
                        spacing: 10
                        AppIcon {
                            readonly property bool clear: ProcessVM.suspiciousApps.length === 0
                            symbol: clear ? "check" : "alert"
                            tint: clear ? "#08766d" : "#b42336"
                        }
                        Label {
                            text: "Prohibited software (Discord, Telegram, AnyDesk etc):"
                            font.bold: true
                            font.pixelSize: 13
                            color: "#1E293B"
                            Layout.fillWidth: true
                        }
                        Label {
                            text: ProcessVM.suspiciousApps.length === 0 ? "Clear" : (ProcessVM.suspiciousApps.length + " found")
                            font.bold: true
                            color: ProcessVM.suspiciousApps.length === 0 ? "#16A34A" : "#DC2626"
                        }
                    }

                    // 2. Process spoofing (non-blocking notice)
                    RowLayout {
                        spacing: 10
                        AppIcon {
                            readonly property bool clear: ProcessVM.spoofedProcesses.length === 0
                            symbol: clear ? "check" : "alert"
                            tint: clear ? "#08766d" : "#D97706"
                        }
                        Label {
                            text: "System program identity:"
                            font.bold: true
                            font.pixelSize: 13
                            color: "#1E293B"
                            Layout.fillWidth: true
                        }
                        Label {
                            text: ProcessVM.spoofedProcesses.length === 0 ? "Approved" : "Note for teacher"
                            font.bold: true
                            color: ProcessVM.spoofedProcesses.length === 0 ? "#16A34A" : "#D97706"
                        }
                    }

                    // 3. Virtual machines
                    RowLayout {
                        spacing: 10
                        AppIcon {
                            readonly property bool clear: !ProcessVM.isVmDetected && !ProcessVM.activeRuntime
                            symbol: clear ? "check" : "alert"
                            tint: clear ? "#08766d" : "#b42336"
                        }
                        Label {
                            text: "Virtual machine or guest runtime:"
                            font.bold: true
                            font.pixelSize: 13
                            color: "#1E293B"
                            Layout.fillWidth: true
                        }
                        Label {
                            text: !ProcessVM.isVmDetected && !ProcessVM.activeRuntime ? "Not detected" : "Admission blocked"
                            font.bold: true
                            color: !ProcessVM.isVmDetected && !ProcessVM.activeRuntime ? "#16A34A" : "#DC2626"
                        }
                    }

                    // 4. Virtual cameras
                    RowLayout {
                        visible: checkPage.checkCamera
                        spacing: 10
                        AppIcon {
                            readonly property bool clear: ProcessVM.virtualCameras.length === 0
                            symbol: clear ? "check" : "alert"
                            tint: clear ? "#08766d" : "#b42336"
                        }
                        Label {
                            text: "Virtual video cameras (OBS Virtual Camera / ManyCam):"
                            font.bold: true
                            font.pixelSize: 13
                            color: "#1E293B"
                            Layout.fillWidth: true
                        }
                        Label {
                            text: ProcessVM.virtualCameras.length === 0 ? "Clear" : "Detected"
                            font.bold: true
                            color: ProcessVM.virtualCameras.length === 0 ? "#16A34A" : "#DC2626"
                        }
                    }

                    // 5. Monitors
                    RowLayout {
                        spacing: 10
                        AppIcon {
                            readonly property bool clear: !ProcessVM.multipleMonitors
                            symbol: clear ? "check" : "alert"
                            tint: clear ? "#08766d" : "#b42336"
                        }
                        Label {
                            text: "Display configuration:"
                            font.bold: true
                            font.pixelSize: 13
                            color: "#1E293B"
                            Layout.fillWidth: true
                        }
                        Label {
                            text: !ProcessVM.multipleMonitors ? "1 monitor" : "Multiple screens are prohibited"
                            font.bold: true
                            color: !ProcessVM.multipleMonitors ? "#16A34A" : "#DC2626"
                        }
                    }
                }
            }

            // Red warning block when issues exist
            Rectangle {
                Layout.fillWidth: true
                visible: !ProcessVM.scanning && !ProcessVM.isEnvironmentSafe
                color: "#FEF2F2"
                radius: 10
                border.color: "#FECACA"
                Layout.preferredHeight: errorsCol.implicitHeight + 24

                ColumnLayout {
                    id: errorsCol
                    anchors.fill: parent
                    anchors.margins: 16
                    spacing: 8

                    Label {
                        text: "Resolve these issues before continuing"
                        font.bold: true
                        font.pixelSize: 14
                        color: "#B91C1C"
                    }

                    // List of prohibited programs
                    Repeater {
                        model: ProcessVM.suspiciousApps
                        delegate: Label {
                            text: "• Prohibited program running: " + modelData
                            color: "#991B1B"
                            font.pixelSize: 13
                        }
                    }

                    // Warning about VM
                    Label {
                        visible: ProcessVM.isVmDetected
                        text: "• Use a physical computer for this exam."
                        color: "#991B1B"
                        font.pixelSize: 13
                        wrapMode: Text.Wrap
                        Layout.fillWidth: true
                    }

                    Label {
                        visible: ProcessVM.activeRuntime
                        text: qsTr("Stop the running virtual machine and check again.")
                        color: "#991b1b"
                    }
                    Label {
                        visible: ProcessVM.remoteSession
                        text: qsTr("Sign in locally instead of using Remote Desktop.")
                        color: "#991b1b"
                    }
                    Label {
                        visible: ProcessVM.incomplete
                        text: qsTr("The system check did not complete. Retry or contact support.")
                        color: "#991b1b"
                    }
                    // Virtual camera warning
                    Repeater {
                        model: ProcessVM.virtualCameras
                        delegate: Label {
                            text: "• Virtual video capture device detected: " + modelData
                            color: "#991B1B"
                            font.pixelSize: 13
                        }
                    }

                    // Dual-monitor warning
                    Label {
                        visible: ProcessVM.multipleMonitors
                        text: "• More than one monitor is connected. Please disconnect additional screens."
                        color: "#991B1B"
                        font.pixelSize: 13
                    }

                    Label {
                        text: "Check again after resolving the issues. Keep Windows security features enabled."
                        font.pixelSize: 12
                        font.bold: true
                        color: "#B91C1C"
                    }
                }
            }

            // Amber non-blocking notice for unverified system programs
            Rectangle {
                Layout.fillWidth: true
                visible: !ProcessVM.scanning && ProcessVM.teacherOverrides.length > 0
                color: "#EFF6FF"
                radius: 10
                border.color: "#BFDBFE"
                Layout.preferredHeight: overrideCol.implicitHeight + 24

                ColumnLayout {
                    id: overrideCol
                    anchors.fill: parent
                    anchors.margins: 16
                    spacing: 4

                    Label {
                        text: qsTr("Teacher admission override active (%1).").arg(ProcessVM.teacherOverrides.join(", "))
                        font.bold: true
                        font.pixelSize: 13
                        color: "#1E40AF"
                        wrapMode: Text.Wrap
                        Layout.fillWidth: true
                    }
                    Label {
                        text: qsTr("Detected findings are still logged for teacher review.")
                        font.pixelSize: 12
                        color: "#1D4ED8"
                        wrapMode: Text.Wrap
                        Layout.fillWidth: true
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                visible: !ProcessVM.scanning && ProcessVM.spoofedProcesses.length > 0
                color: "#FFFBEB"
                radius: 10
                border.color: "#FDE68A"
                Layout.preferredHeight: noticeCol.implicitHeight + 24

                ColumnLayout {
                    id: noticeCol
                    anchors.fill: parent
                    anchors.margins: 16
                    spacing: 6

                    Label {
                        text: qsTr("System program notice (does not block start)")
                        font.bold: true
                        font.pixelSize: 14
                        color: "#92400E"
                    }

                    Repeater {
                        model: ProcessVM.spoofedProcesses
                        delegate: Label {
                            text: "• " + modelData
                            color: "#92400E"
                            font.pixelSize: 13
                        }
                    }

                    Label {
                        text: qsTr("You may continue. This note may be reviewed by your teacher.")
                        font.pixelSize: 12
                        color: "#B45309"
                        wrapMode: Text.Wrap
                        Layout.fillWidth: true
                    }
                }
            }

            // Successful check block
            Rectangle {
                Layout.fillWidth: true
                visible: !ProcessVM.scanning && ProcessVM.isEnvironmentSafe
                color: "#ECFDF5"
                radius: 10
                border.color: "#A7F3D0"
                height: 52

                RowLayout {
                    anchors.centerIn: parent
                    spacing: 8
                    AppIcon { symbol: "check" }
                    Label {
                        text: (typeof DevVM !== "undefined" && DevVM.active.length) ? "DEV — blocking overridden. Review the detected findings above." : "Environment checks passed. Continue to the exam rules."
                        color: "#047857"
                        font.bold: true
                        font.pixelSize: 14
                    }
                }
            }

            // Refresh list button
            AppButton {
                symbol: "refresh"
                text: qsTr("Check again")
                Layout.fillWidth: true
                Layout.preferredHeight: 44
                enabled: !ProcessVM.scanning
                onClicked: {
                    ExamVM.loadAvailableExams()
                    ProcessVM.runFullScan()
                }
            }

            BusyIndicator {
                id: loadingIndicator
                running: ProcessVM.scanning
                visible: running
                Layout.alignment: Qt.AlignHCenter
            }

            // Start button: STRICTLY DISABLED if the environment is unsafe!
            AppButton {
                id: startBtn
                Layout.fillWidth: true
                Layout.preferredHeight: 48
                visible: !loadingIndicator.running
                enabled: ProcessVM.isEnvironmentSafe
                highlighted: true
                symbol: enabled ? "next" : "lock"
                text: enabled ? qsTr("Review exam rules") : qsTr("Resolve the issues to continue")

                onClicked: {
                    checkPage.continuing = true
                    ProcessVM.runFullScan()
                }
            }

            Item { height: 20 }
        }
    }
}
