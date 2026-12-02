import QtQuick
import QtQuick.Layouts

Sheet {
    id: shortcutsDialog
    objectName: "shortcutsDialog"
    property real windowWidth: 1120
    property real windowHeight: 780

    width: Math.min(560, windowWidth - 40)
    height: Math.min(windowHeight - 40, implicitHeight)
    title: "Keyboard shortcuts"
    subtitle: "Navigating and previewing never applies anything."

    contentItem: ColumnLayout {
        spacing: 14
        GridLayout {
            Layout.fillWidth: true
            columns: 2
            columnSpacing: 20
            rowSpacing: 8
            Repeater {
                model: [["Ctrl+F", "Search images"], ["↑ ↓", "Browse and preview images"], ["Enter", "Preview the first match or the highlighted image"],
                        ["Ctrl+Shift+R", "Preview a random image"], ["Alt+D", "Switch dark / light"], ["Alt+M", "Switch image / default colors"],
                        ["Ctrl+Enter", "Review changes"], ["Alt+Enter", "Apply the open review"], ["Ctrl+Z", "Review undo of the last change"],
                        ["Ctrl+1 / 2 / 3", "Theme, Applications, History"], ["Ctrl+R", "Check the desktop again"],
                        ["Escape", "Clear search, cancel a dialog, or close a quick theme change"]]
                delegate: Item {
                    required property var modelData
                    required property int index
                    Layout.columnSpan: 2
                    Layout.fillWidth: true
                    implicitHeight: 26
                    Rectangle {
                        id: keyCap
                        width: Math.max(110, keyText.implicitWidth + 16)
                        height: 24
                        radius: 5
                        color: Theme.raised
                        border.color: Theme.borderStrong
                        Text { id: keyText; anchors.centerIn: parent; text: modelData[0]; color: Theme.text; font.pixelSize: Theme.caption; font.family: Theme.mono }
                    }
                    Text { anchors.left: keyCap.right; anchors.leftMargin: 14; anchors.right: parent.right; anchors.verticalCenter: keyCap.verticalCenter; text: modelData[1]; color: Theme.textMuted; font.pixelSize: Theme.body; elide: Text.ElideRight }
                }
            }
        }
        Command { text: "Close"; Layout.alignment: Qt.AlignRight; onClicked: shortcutsDialog.close() }
    }
}
