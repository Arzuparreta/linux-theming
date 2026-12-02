import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Sheet {
    id: activationDialog
    required property QtObject controller
    property var s: controller.viewState
    property real windowWidth: 1120
    property real windowHeight: 780

    width: Math.min(680, windowWidth - 40)
    height: Math.min(560, windowHeight - 40)
    title: "How to see the new colors"
    subtitle: "Configuration was saved. Native watchers and confirmed i3 reloads are listed separately; other running appearances are unverified."

    contentItem: ColumnLayout {
        spacing: 12
        ScrollView {
            id: activationScroll
            Layout.fillWidth: true
            Layout.fillHeight: true
            contentWidth: availableWidth
            clip: true
            ColumnLayout {
                width: activationScroll.availableWidth
                spacing: 8
                Repeater {
                    model: activationDialog.s.activation
                    Rectangle {
                        required property var modelData
                        Layout.fillWidth: true
                        implicitHeight: activationRow.implicitHeight + 22
                        radius: Theme.radius
                        color: Theme.raised
                        ColumnLayout {
                            id: activationRow
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            anchors.margins: 14
                            spacing: 4
                            RowLayout {
                                Text { text: modelData.name; color: Theme.text; font.pixelSize: Theme.body; font.weight: Font.DemiBold }
                                Chip {
                                    text: modelData.runtime === "activated" ? "Updated" : modelData.runtime === "failed" ? "Needs reload" : "Saved"
                                    tone: modelData.runtime === "failed" ? "warning" : "accent"
                                    iconName: modelData.runtime === "failed" ? "alert" : "check"
                                }
                            }
                            Body { Layout.fillWidth: true; text: modelData.message; font.pixelSize: Theme.caption + 1 }
                        }
                    }
                }
            }
        }
        Command { text: "Close"; Layout.alignment: Qt.AlignRight; onClicked: activationDialog.close() }
    }
}
