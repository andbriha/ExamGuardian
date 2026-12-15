import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Controls.Basic as Basic

Page {
    id: loginPage
    signal loginSuccess()

    background: Rectangle { color: "white" }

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

    ColumnLayout {
        anchors.centerIn: parent
        width: 350
        spacing: 15

        Label {
            text: qsTr("Sign in to ExamGuardian")
            font.pixelSize: 24
            font.bold: true
            Layout.alignment: Qt.AlignHCenter
            color: "#333"
        }

        TextField {
            id: serverAddress
            objectName: "serverAddress"
            text: ExamVM.serverUrl
            placeholderText: "Адреса сервера ExamGuardian"
            Layout.fillWidth: true
        }
        TextField {
            id: username
            objectName: "username"
            placeholderText: "Login"
            Layout.fillWidth: true
            font.pixelSize: 16
        }

        TextField {
            id: password
            objectName: "password"
            placeholderText: "Password"
            echoMode: TextInput.Password
            Layout.fillWidth: true
            font.pixelSize: 16
        }

        // Повідомлення про помилку
        Label {
            visible: loginPage.errorText.length > 0
            text: "⚠ " + loginPage.errorText
            color: "#D32F2F"
            font.pixelSize: 13
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 5
            CheckBox { id: agreeCheck; objectName: "agreeCheck"; Accessible.name: qsTr("I agree to the rules") }
            Text {
                text: "I agree to the <font color='#007bff'><u>rules</u></font>"
                color: "#555"
                font.pixelSize: 14
                textFormat: Text.RichText
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: rulesDialog.open()
                }
            }
        }

        Basic.Button {
            id: loginBtn
            objectName: "loginBtn"
            text: loginPage.signingIn ? qsTr("Signing in…") : qsTr("Sign in")
            Layout.fillWidth: true
            Layout.preferredHeight: 50
            highlighted: true
            enabled: !loginPage.signingIn && username.text.length > 0 &&
                     password.text.length > 0 &&
                     agreeCheck.checked

            background: Rectangle {
                color: parent.enabled ? (parent.down ? "#1565C0" : "#1976D2") : "#E0E0E0"
                radius: 9
                border.width: loginBtn.visualFocus ? 3 : 0
                border.color: "#0f365d"
            }
            contentItem: Text {
                text: parent.text
                font.bold: true
                font.pixelSize: 16
                color: parent.enabled ? "white" : "#526275"
                horizontalAlignment: Text.AlignHCenter
                verticalAlignment: Text.AlignVCenter
            }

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

    Dialog {
        id: rulesDialog
        anchors.centerIn: parent
        width: parent.width * 0.9
        title: "Terms and Conditions"
        standardButtons: Dialog.Ok
        modal: true
        contentItem: ScrollView {
            contentWidth: availableWidth
            Label {
                width: availableWidth
                wrapMode: Text.Wrap
                text: "<b>1. Process Analysis:</b> SHA-256 hashes of all running programs will be collected.<br>" +
                      "<b>2. Blocking:</b> System keys Alt+Tab and Win will be disabled.<br>" +
                      "<b>3. Monitoring:</b> Camera, microphone and screen recording will be active throughout the exam. Video may remain on this PC until delivery is confirmed."
            }
        }
    }
}
