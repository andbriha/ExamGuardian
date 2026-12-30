import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Controls.Basic as Basic

Page {
    id: loginPage
    signal loginSuccess()

    background: Rectangle { color: "#eff4fa" }
    readonly property bool wide: width >= 860 && height >= 580

    property bool signingIn: false
    property string errorText: ""

    Connections {
        target: ExamVM

        function onLoginSucceeded(token) {
            loginPage.loginSuccess()
        }

        function onLoginFailed(error) {
            errorText = error
            loginPage.signingIn = false
        }
    }

    component LoginField: Basic.TextField {
        id: field
        required property string symbol
        Layout.fillWidth: true
        Layout.preferredHeight: 48
        leftPadding: 46
        rightPadding: 12
        color: "#14304b"
        placeholderTextColor: "#63798e"
        font.pixelSize: 15
        selectByMouse: true
        Accessible.name: placeholderText
        background: Rectangle {
            radius: 9
            color: "#f8fafd"
            border.width: field.activeFocus ? 2 : 1
            border.color: field.activeFocus ? "#08766d" : "#d3deea"
            AppIcon {
                x: 15
                anchors.verticalCenter: parent.verticalCenter
                symbol: field.symbol
                tint: field.activeFocus ? "#08766d" : "#506980"
            }
        }
    }

    Basic.ScrollView {
        id: viewport
        anchors.fill: parent
        contentWidth: width
        contentHeight: card.height + 40
        clip: true

        Rectangle {
            id: card
            x: (viewport.width - width) / 2
            y: Math.max(20, (viewport.height - height) / 2)
            width: Math.min(viewport.width - 36, loginPage.wide ? 960 : 490)
            height: Math.max(loginPage.wide ? 560 : 0, form.implicitHeight + 72)
            radius: 22
            color: "white"
            border.color: "#dce5ef"

            Rectangle {
                id: intro
                visible: loginPage.wide
                width: visible ? parent.width * 0.425 : 0
                height: parent.height
                topLeftRadius: 22
                bottomLeftRadius: 22
                gradient: Gradient {
                    GradientStop { position: 0; color: "#102945" }
                    GradientStop { position: 1; color: "#134c57" }
                }
                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 36
                    spacing: 16
                    RowLayout {
                        spacing: 11
                        Image { source: "qrc:/brand/logo-dark.png"; Layout.preferredWidth: 32; Layout.preferredHeight: 32; mipmap: true }
                        Text { text: "ExamGuardian"; color: "white"; font.bold: true; font.pixelSize: 22 }
                    }
                    Item { Layout.fillHeight: true }
                    Text {
                        text: qsTr("Before you begin")
                        color: "white"
                        font.bold: true
                        font.pixelSize: 28
                    }
                    Repeater {
                        model: [
                            { symbol: "server", label: qsTr("Use the server address and credentials from your school.") },
                            { symbol: "camera", label: qsTr("Check your camera and microphone. Paper exams need a second camera.") },
                            { symbol: "clock", label: qsTr("Allow time for the checks before your exam starts.") }
                        ]
                        RowLayout {
                            required property var modelData
                            spacing: 14
                            AppIcon { symbol: modelData.symbol; tint: "#77e3cb"; size: 22 }
                            Text {
                                Layout.fillWidth: true
                                wrapMode: Text.Wrap
                                text: modelData.label
                                color: "#e0edf8"
                                font.pixelSize: 15
                                lineHeight: 1.18
                            }
                        }
                    }
                    Item { Layout.fillHeight: true }
                    Text {
                        text: qsTr("STUDENT DESKTOP APP")
                        font.pixelSize: 11
                        font.letterSpacing: 1.6
                        font.bold: true
                        color: "#96cfc9"
                    }
                }
            }

            ColumnLayout {
                id: form
                anchors.left: intro.right
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                anchors.margins: loginPage.wide ? 50 : 24
                spacing: 12

                RowLayout {
                    spacing: 9
                    Image {
                        visible: !loginPage.wide
                        source: "qrc:/brand/favicon.png"
                        Layout.preferredWidth: 28
                        Layout.preferredHeight: 28
                        mipmap: true
                    }
                    Text {
                        text: loginPage.wide ? qsTr("STUDENT ACCESS") : "ExamGuardian"
                        font.letterSpacing: loginPage.wide ? 1.2 : 0
                        color: loginPage.wide ? "#08766d" : "#102c44"
                        font.bold: true
                        font.pixelSize: loginPage.wide ? 12 : 18
                    }
                }
                Text {
                    text: qsTr("Sign in")
                    font.bold: true
                    font.pixelSize: 32
                    color: "#122f4d"
                    Layout.bottomMargin: 8
                }
                Text { text: qsTr("Server address"); font.bold: true; color: "#304b66" }
                LoginField {
                    id: serverAddress
                    objectName: "serverAddress"
                    symbol: "server"
                    text: ExamVM.serverUrl
                    placeholderText: qsTr("ExamGuardian server address")
                }
                Text { text: qsTr("Student login"); font.bold: true; color: "#304b66" }
                LoginField {
                    id: username
                    objectName: "username"
                    symbol: "user"
                    placeholderText: qsTr("Enter your login")
                }
                Text { text: qsTr("Password"); font.bold: true; color: "#304b66" }
                LoginField {
                    id: password
                    objectName: "password"
                    symbol: "lock"
                    placeholderText: qsTr("Enter your password")
                    echoMode: TextInput.Password
                }
                Label {
                    visible: loginPage.errorText.length > 0
                    text: loginPage.errorText
                    textFormat: Text.PlainText
                    color: "#b42336"
                    font.pixelSize: 14
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                }
                RowLayout {
                    CheckBox {
                        id: agreeCheck
                        objectName: "agreeCheck"
                        text: qsTr("I agree to the rules")
                        palette.windowText: "#183550"
                        Layout.fillWidth: true
                    }
                    Basic.Button {
                        flat: true
                        text: qsTr("Read rules")
                        palette.windowText: "#08766d"
                        onClicked: rulesDialog.open()
                    }
                }
                AppButton {
                    id: loginBtn
                    symbol: "next"
                    objectName: "loginBtn"
                    text: loginPage.signingIn ? qsTr("Signing in…") : qsTr("Sign in")
                    Layout.fillWidth: true
                    Layout.preferredHeight: 50
                    highlighted: true
                    enabled: !loginPage.signingIn && username.text.length > 0 &&
                             password.text.length > 0 &&
                             agreeCheck.checked

                    onClicked: {
                        loginPage.errorText = ""
                        if (!ExamVM.configureServer(serverAddress.text)) {
                            loginPage.errorText = qsTr("Enter an HTTPS server address. HTTP is available only for local development.")
                            return
                        }
                        loginPage.signingIn = true
                        ExamVM.login(username.text, password.text)
                    }
                }
            }
        }
    }

    Dialog {
        id: rulesDialog
        anchors.centerIn: parent
        width: Math.min(540, parent.width - 32)
        height: Math.min(330, parent.height - 32)
        title: "Terms and Conditions"
        footer: AppButton {
            text: qsTr("Close")
            highlighted: true
            onClicked: rulesDialog.close()
        }
        modal: true
        contentItem: ScrollView {
            contentWidth: width
            Label {
                width: availableWidth
                wrapMode: Text.Wrap
                text: "<b>1. Environment Checks:</b> Running apps, virtual machines, displays and cameras are checked locally against exam rules. No full software list is uploaded.<br>" +
                      "<b>2. Blocking:</b> System keys Alt+Tab and Win will be disabled.<br>" +
                      "<b>3. Monitoring:</b> Camera and microphone monitoring will be active. Screen recording depends on the exam settings. Video may remain on this PC until delivery is confirmed."
            }
        }
    }
}
