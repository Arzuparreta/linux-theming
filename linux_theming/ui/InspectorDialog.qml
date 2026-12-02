import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Sheet {
    id: inspector
    objectName: "inspector"
    property var inspected: ({})
    property string subtitleText: ""
    property real windowWidth: 1120
    property real windowHeight: 780

    width: Math.min(windowWidth - 40, 720)
    height: Math.min(windowHeight - 40, 640)
    title: (inspected.name || "Application") + " details"
    subtitle: subtitleText

    contentItem: ColumnLayout {
        spacing: 14
        ScrollView {
            id: inspectorScroll
            Layout.fillWidth: true
            Layout.fillHeight: true
            contentWidth: availableWidth
            clip: true
            ColumnLayout {
                width: inspectorScroll.availableWidth
                spacing: 12
                Body {
                    Layout.fillWidth: true
                    color: Theme.text
                    text: inspector.inspected.id === "swaybg" ? "Turn on the switch in Applications to configure Sway's background for your next manual reload. No running process is replaced."
                        : inspector.inspected.category === "Wallpaper" ? "Wallpaper changes are chosen on the Theme page. The compatible method is detected during review; an installed tool alone does not establish support."
                        : inspector.inspected.supported ? "Use the switch in Applications to connect it. These details are read-only." : "Detected only. Theme changes for this application are not supported yet."
                }
                Body { Layout.fillWidth: true; visible: !!text; text: inspector.inspected.capability || "" }
                Text { text: "Configuration files"; color: Theme.text; font.pixelSize: Theme.body; font.weight: Font.DemiBold; visible: (inspector.inspected.configs || []).length > 0 }
                Repeater {
                    model: inspector.inspected.configs || []
                    Body { required property var modelData; Layout.fillWidth: true; text: modelData.path + (modelData.symlink ? " → " + modelData.target : "") + (modelData.exists ? "" : " (missing)"); font.family: Theme.mono; font.pixelSize: Theme.caption }
                }
                Repeater {
                    model: (inspector.inspected.configuration || ({})).issues || []
                    Body { required property string modelData; Layout.fillWidth: true; text: modelData; color: Theme.danger }
                }
                Text { visible: !!inspector.inspected.supported; text: "Existing color settings"; color: Theme.text; font.pixelSize: Theme.body; font.weight: Font.DemiBold }
                Body { visible: !!inspector.inspected.supported && !((inspector.inspected.configuration || ({})).sources || []).length; text: "None found in the usual configuration files." }
                Repeater {
                    model: (inspector.inspected.configuration || ({})).sources || []
                    Body { required property var modelData; Layout.fillWidth: true; text: modelData.path + ":" + modelData.line + "\n" + modelData.directive + " " + modelData.value + (modelData.target ? "\n→ " + modelData.target : ""); font.family: Theme.mono; font.pixelSize: Theme.caption }
                }
                Body { Layout.fillWidth: true; text: (inspector.inspected.configuration || ({})).scope || "Checked usual paths and your own processes only."; font.pixelSize: Theme.caption; color: Theme.textFaint }
            }
        }
        Command { text: "Done"; Layout.alignment: Qt.AlignRight; onClicked: inspector.close() }
    }
}
